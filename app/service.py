"""Glue between the agent, the store and the TMS: start conversations, handle messages,
poll the NDR feed, send reminders, retry failed writes.

Every operation on one conversation runs under that conversation's lock, so two messages
arriving together can never both confirm and write.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import uuid
from collections import defaultdict
from typing import Callable

from app.agent.agent import Agent, AgentDeps, Conversation
from app.config import settings
from app.store import Store, StoreOptOuts, tenant_of
from app.tms import TMSClient, TMSError

log = logging.getLogger("service")


class NotFound(Exception):
    pass


def _parse_ts(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class ConversationService:
    def __init__(
        self,
        store: Store,
        llm=None,
        *,
        tms_factory: Callable[[str], object] = lambda key: TMSClient(api_key=key),
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc),
    ):
        self.store = store
        self.llm = llm
        self.tms_factory = tms_factory
        self.now = now
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def _agent(self, tms, tms_key: str, source: str) -> Agent:
        scope = "shipment" if source == "eval" else "phone"
        optouts = StoreOptOuts(self.store, tenant_of(tms_key), scope)
        return Agent(AgentDeps(tms=tms, llm=self.llm, optouts=optouts, now=self.now))

    # ---------------------------------------------------------------- start

    async def start_for_awb(self, awb: str, tms_key: str, source: str) -> tuple[Conversation, list[str]]:
        async with self.tms_factory(tms_key) as tms:
            ndr = await tms.get_ndr_by_awb(awb)
            if not ndr:
                raise NotFound(f"no NDR for AWB {awb}")
            return await self._start(tms, ndr, tms_key, source)

    async def start_for_ndr(self, ndr: dict, tms_key: str, source: str = "live") -> tuple[Conversation, list[str]]:
        async with self.tms_factory(tms_key) as tms:
            return await self._start(tms, ndr, tms_key, source)

    async def _start(self, tms, ndr: dict, tms_key: str, source: str):
        conv_id = "c_" + uuid.uuid4().hex[:12]
        async with self._locks[conv_id]:
            conv, messages = await self._agent(tms, tms_key, source).start(ndr, conv_id)
            self.store.save_conversation(conv, tms_key=tms_key, source=source)
        # Mark the NDR as handled so the poller/webhook never opens a second chat for it.
        # (The poller and webhook mark it before calling here; for them this is a no-op.)
        if ndr.get("ndr_id"):
            self.store.mark_seen(tenant_of(tms_key), ndr["ndr_id"], conv.id)
        return conv, messages

    # ---------------------------------------------------------------- messages

    async def handle_message(self, conv_id: str, text: str) -> list[str]:
        async with self._locks[conv_id]:
            loaded = self.store.load_conversation(conv_id)
            if not loaded:
                raise NotFound(conv_id)
            conv, tms_key, source = loaded
            async with self.tms_factory(tms_key) as tms:
                replies = await self._agent(tms, tms_key, source).handle(conv, text)
            self.store.save_conversation(conv, tms_key=tms_key, source=source)
            return replies

    async def retry_write(self, conv_id: str) -> list[str]:
        async with self._locks[conv_id]:
            loaded = self.store.load_conversation(conv_id)
            if not loaded:
                raise NotFound(conv_id)
            conv, tms_key, source = loaded
            async with self.tms_factory(tms_key) as tms:
                replies = await self._agent(tms, tms_key, source).retry_failed_write(conv)
            self.store.save_conversation(conv, tms_key=tms_key, source=source)
            return replies

    # ---------------------------------------------------------------- desk actions

    async def desk_action(self, conv_id: str, action: str, agent_name: str, text: str = "") -> Conversation:
        """take_over | hand_back | message | close. Raises ValueError if not allowed."""
        async with self._locks[conv_id]:
            loaded = self.store.load_conversation(conv_id)
            if not loaded:
                raise NotFound(conv_id)
            conv, tms_key, source = loaded
            agent = self._agent(None, tms_key, source)  # desk actions never call the TMS
            if action == "take_over":
                agent.take_over(conv, agent_name)
            elif action == "hand_back":
                agent.hand_back(conv, agent_name)
            elif action == "message":
                if not text.strip():
                    raise ValueError("message is empty")
                if not conv.human:
                    agent.take_over(conv, agent_name)  # writing to the customer means you own it now
                if not agent.desk_message(conv, text.strip(), agent_name):
                    raise ValueError("customer opted out: messaging is not allowed")
            elif action == "close":
                agent.desk_close(conv, agent_name, text.strip())
            else:
                raise ValueError(f"unknown action {action}")
            self.store.save_conversation(conv, tms_key=tms_key, source=source)
            return conv

    # ---------------------------------------------------------------- no reply: one reminder, then desk

    async def silence_tick(self) -> int:
        """Send due reminders and hand-offs. Returns how many conversations changed."""
        changed = 0
        now = self.now()
        for conv_id in self.store.open_conversation_ids():
            async with self._locks[conv_id]:
                loaded = self.store.load_conversation(conv_id)
                if not loaded:
                    continue
                conv, tms_key, source = loaded
                if conv.human or not conv.messages or conv.messages[-1]["role"] != "bot":
                    continue
                last = _parse_ts(conv.messages[-1]["at"])
                minutes = (now - last).total_seconds() / 60 if last else 0
                due = (conv.reminders_sent == 0 and minutes >= settings.reminder_after_minutes) or (
                    conv.reminders_sent >= 1 and minutes >= settings.handoff_after_minutes
                )
                if not due:
                    continue
                async with self.tms_factory(tms_key) as tms:
                    await self._agent(tms, tms_key, source).on_silence(conv)
                self.store.save_conversation(conv, tms_key=tms_key, source=source)
                changed += 1
        return changed

    # ---------------------------------------------------------------- STOP that the TMS missed

    async def opt_out_sync_tick(self) -> int:
        """Re-send opt-outs that failed while the TMS was down. Returns how many reached the TMS."""
        synced = 0
        for conv_id in self.store.unsynced_opt_out_ids():
            async with self._locks[conv_id]:
                conv, tms_key, source = self.store.load_conversation(conv_id)
                async with self.tms_factory(tms_key) as tms:
                    answered = await self._agent(tms, tms_key, source).retry_opt_out(conv)
                # Saving also moves a failed one to the back of the queue for the next round.
                self.store.save_conversation(conv, tms_key=tms_key, source=source)
            if not answered:
                break  # the TMS is still down: don't spend the rate limit on the rest
            synced += "opt_out_sync_failed" not in conv.flags
        return synced

    # ---------------------------------------------------------------- poll the NDR feed

    async def poll_once(self, tms_key: str) -> int:
        """Read new NDRs from the feed and start a conversation for each fresh one.

        The feed is append-only (new NDRs land on the last page), so we keep a page cursor and
        normally read only 1-2 pages per cycle, well inside 30 requests/minute. A full rescan
        runs every hour in case anything was missed. Returns how many conversations started.
        """
        tenant = tenant_of(tms_key)
        cursor_key, rescan_key = f"poll_page:{tenant}", f"poll_full_scan_at:{tenant}"
        now = self.now()
        last_full = _parse_ts(self.store.get_kv(rescan_key))
        full_scan = not last_full or (now - last_full).total_seconds() > settings.poll_full_rescan_seconds
        page: int | None = 1 if full_scan else int(self.store.get_kv(cursor_key, "1"))
        max_age = dt.timedelta(minutes=settings.poll_max_age_minutes)

        started, last_page, first_leftover = 0, page, None
        async with self.tms_factory(tms_key) as tms:
            while page:
                body = await tms.list_ndrs(status="open", page=page, per_page=50)
                for ndr in body.get("data", []):
                    attempted = _parse_ts(ndr.get("attempted_at"))
                    if not attempted or now - attempted > max_age:
                        self.store.mark_seen(tenant, ndr["ndr_id"])  # too old for a chat; the desk has it
                        continue
                    if started >= settings.poll_max_new_per_cycle:
                        first_leftover = first_leftover or page  # pick up next cycle
                        continue
                    if not self.store.mark_seen(tenant, ndr["ndr_id"]):
                        continue  # already handled (maybe by the webhook)
                    try:
                        conv, _ = await self._start(tms, ndr, tms_key, "live")
                        self.store.set_seen_conversation(tenant, ndr["ndr_id"], conv.id)
                        started += 1
                    except TMSError as e:
                        log.warning("could not start conversation for %s: %s", ndr["ndr_id"], e.code)
                last_page, page = page, body.get("next_page")

        self.store.set_kv(cursor_key, str(first_leftover or last_page or 1))
        if full_scan:
            self.store.set_kv(rescan_key, now.isoformat())
        if started:
            log.info("poller started %d conversations", started)
        return started

    async def handle_webhook(self, payload: dict, tms_key: str) -> str | None:
        """ndr.created from the TMS. We don't trust the payload: re-read the NDR from the TMS by AWB."""
        data = payload.get("data") or payload.get("ndr") or payload
        awb = data.get("awb") if isinstance(data, dict) else None
        if not awb:
            return None
        tenant = tenant_of(tms_key)
        async with self.tms_factory(tms_key) as tms:
            ndr = await tms.get_ndr_by_awb(awb)
            if not ndr or ndr.get("status", "open") != "open":
                return None  # unknown, or already closed: nothing to rescue
            attempted = _parse_ts(ndr.get("attempted_at"))
            max_age = dt.timedelta(minutes=settings.poll_max_age_minutes)
            if not attempted or self.now() - attempted > max_age:
                self.store.mark_seen(tenant, ndr["ndr_id"])  # a late or replayed event: the desk has it
                return None
            if not self.store.mark_seen(tenant, ndr["ndr_id"]):
                return None
            conv, _ = await self._start(tms, ndr, tms_key, "live")
            self.store.set_seen_conversation(tenant, ndr["ndr_id"], conv.id)
            return conv.id
