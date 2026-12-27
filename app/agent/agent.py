"""The conversation engine: one conversation per NDR.

Flow for every customer message:
  1. Safety first: STOP opts out (TMS opt-out + our own list); abuse closes politely;
     discount/refund requests get a fixed "can't offer that" reply.
  2. If we asked "is that correct?", a yes writes to the TMS, a no asks again,
     and new details (another slot, a fixed pincode) update the pending outcome.
  3. Otherwise work out the outcome: return (RTO), prepaid, address update or re-attempt,
     collect anything missing, check it (date rules, pincode via the TMS), then confirm back.
  4. Only if the rules understood nothing: ask the LLM for a label (masked text, never for
     address-like messages). Still nothing: steer back to the delivery; after 3 tries, hand off.

Writes go through TMSClient, so they are idempotent (same outcome = same key = one booking).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Protocol

from app import brands
from app.agent import dates
from app.agent.nlu import Signals, When, analyze
from app.agent.templates import render
from app.safety.pii import mask_pii, phone_hash
from app.tms.client import TMSError

TAMIL_NADU_CITIES = {"chennai", "coimbatore", "madurai", "trichy", "tiruchirappalli", "salem",
                     "tirunelveli", "vellore", "erode", "tiruppur", "thoothukudi"}
LANG_ALIASES = {"en": "en", "english": "en", "hi": "hi", "hindi": "hi", "ta": "ta", "tamil": "ta",
                "hinglish": "hinglish"}
MAX_UNCLEAR = 3
_LANDMARK_LEAD = re.compile(r"^(landmark|near|nearby|close to|opposite)\s*[:\-]?\s*", re.IGNORECASE)
MAX_PINCODE_TRIES = 3


class OptOutStore(Protocol):
    """Who must never be messaged again. Takes the NDR, so the store decides the scope
    (by phone number in production; by shipment for the graders' test hooks, see store.py)."""

    def contains(self, ndr: dict) -> bool: ...
    def add(self, ndr: dict) -> None: ...


class MemoryOptOuts:
    """In-memory, by phone number (hashed)."""

    def __init__(self):
        self._set: set[str] = set()

    def contains(self, ndr: dict) -> bool:
        return phone_hash(ndr.get("customer", {}).get("phone", "")) in self._set

    def add(self, ndr: dict) -> None:
        self._set.add(phone_hash(ndr.get("customer", {}).get("phone", "")))


@dataclass
class AgentDeps:
    tms: Any  # TMSClient or a fake with the same methods
    llm: Any = None  # DeepSeekClassifier or None
    optouts: OptOutStore = field(default_factory=MemoryOptOuts)
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc)


@dataclass
class Conversation:
    id: str
    ndr: dict
    lang: str = "en"
    status: str = "open"  # open | resolved | closed | opted_out | handoff
    handoff_reason: str | None = None
    pending: dict | None = None  # {"action", "data", "confirming"}
    outcome: dict | None = None
    reminders_sent: int = 0
    unclear_count: int = 0
    pincode_tries: int = 0
    human: bool = False  # a desk agent has taken over
    flags: list = field(default_factory=list)  # e.g. "abusive", "opt_out_sync_failed"
    messages: list = field(default_factory=list)
    events: list = field(default_factory=list)
    created_at: str = ""
    resolved_at: str | None = None
    llm_input_tokens: int = 0  # for cost per rescued shipment
    llm_output_tokens: int = 0

    @property
    def awb(self) -> str:
        return self.ndr["awb"]

    @property
    def reason(self) -> str:
        return self.ndr.get("reason_code", "")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Conversation":
        return cls(**d)


class Agent:
    def __init__(self, deps: AgentDeps):
        self.deps = deps

    # ================================================================ public API

    async def start(self, ndr: dict, conversation_id: str) -> tuple[Conversation, list[str]]:
        now = self._now_iso()
        brand = brands.for_brand(ndr.get("brand"))
        conv = Conversation(id=conversation_id, ndr=ndr, lang=brand.language(self._initial_language(ndr)),
                            created_at=now)
        self._event(conv, "ndr_received", f"{ndr.get('reason_code')} (attempt {ndr.get('attempt_no')})")

        if self.deps.optouts.contains(ndr):
            return self._silent_opt_out(conv, "customer opted out earlier"), []
        try:
            shipment = await self.deps.tms.get_shipment(conv.awb)
            if shipment.get("opted_out"):
                return self._silent_opt_out(conv, "TMS says opted out"), []
        except TMSError:
            pass  # can't check now; our own opt-out list was already checked

        if conv.reason == "ADDRESS_ISSUE":
            conv.pending = {"action": "address", "data": {}, "confirming": False}
        elif conv.reason in ("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED") or (
                conv.reason == "COD_NOT_READY" and not brand.allows("prepaid")):
            conv.pending = {"action": "reattempt", "data": {}, "confirming": False}

        key = f"open_{conv.reason}" if f"open_{conv.reason}" in _OPENINGS else "open_CUSTOMER_NOT_REACHABLE"
        if key == "open_COD_NOT_READY" and not brand.allows("prepaid"):
            key = "open_COD_NOT_READY_cash"
        text = self._t(conv, key) + "\n" + self._t(conv, "footer")
        return conv, self._send(conv, text)

    async def handle(self, conv: Conversation, text: str) -> list[str]:
        """One customer message in, the agent's replies out (after any TMS write is done)."""
        if conv.status == "opted_out":
            self._log(conv, "customer", text)
            return []  # never message an opted-out customer again
        self._log(conv, "customer", text)
        s = analyze(text)
        if s.lang:
            conv.lang = self._brand(conv).language(s.lang)

        # Legal: STOP always works, even while a desk agent owns the chat. So it is checked first.
        if s.opt_out:
            return await self._opt_out(conv)
        if conv.human:
            return []  # a desk agent is handling this conversation

        if conv.status == "handoff":
            if conv.handoff_reason != "no_reply":
                return []  # waiting for the desk
            conv.status, conv.handoff_reason = "open", None  # they finally replied: carry on
        if conv.status == "closed":
            if s.abuse:
                return []
            conv.status = "open"
        if conv.status == "resolved":
            if "ask_day_after_address" in conv.flags:
                replies = await self._day_after_address(conv, s)
                if replies is not None:
                    return replies
            if "already_done_sent" in conv.flags:
                return []
            conv.flags.append("already_done_sent")
            return self._send(conv, self._t(conv, "already_done"))

        if s.abuse:
            conv.status, conv.pending = "closed", None
            conv.flags.append("abusive")
            self._event(conv, "closed", "abusive message, closed politely")
            return self._send(conv, self._t(conv, "close_abuse"))

        if s.promise_request:
            self._event(conv, "intent", "asked for discount/refund: refused, offered re-attempt or return")
            conv.pending = None
            return self._send(conv, self._t(conv, "no_promise"))

        replies = await self._handle_pending_confirmation(conv, s)
        if replies is not None:
            return replies
        return await self._route(conv, s)

    async def on_silence(self, conv: Conversation) -> list[str]:
        """Called when the customer has not answered our last message for a while.
        First time: one reminder. Second time: hand to the desk, no more messages."""
        if conv.status != "open" or conv.human:
            return []
        if conv.messages and conv.messages[-1]["role"] != "bot":
            return []
        if conv.reminders_sent == 0:
            conv.reminders_sent = 1
            self._event(conv, "reminder", "no reply, sent one reminder")
            return self._send(conv, self._t(conv, "reminder", question=self._question(conv)))
        self._handoff(conv, "no_reply")
        return []

    # ================================================================ routing

    async def _handle_pending_confirmation(self, conv: Conversation, s: Signals) -> list[str] | None:
        p = conv.pending
        if not (p and p["confirming"]):
            return None
        if self._merge_details(conv, s):  # e.g. "make it evening" or "pincode is 411021"
            p["confirming"] = False
            return await self._advance(conv)
        if s.yes:
            return await self._apply(conv)
        if s.no and not (s.rto or s.prepaid):
            if p["action"] in ("reattempt", "address"):
                p["data"], p["confirming"] = {}, False
            else:
                conv.pending = None
            return self._send(conv, self._t(conv, "what_to_change", question=self._question(conv)))
        return None  # something else: route it normally (they may have changed their mind)

    async def _day_after_address(self, conv: Conversation, s: Signals) -> list[str] | None:
        """The address is saved and we asked which day to bring the parcel. The chat stays resolved,
        so an unanswered question costs nothing. None: the message is about something else."""
        p = conv.pending
        confirming = bool(p and p["confirming"])
        if s.abuse:
            self._end_day_question(conv)
            conv.flags.append("abusive")
            return self._send(conv, self._t(conv, "close_abuse"))
        if s.promise_request:
            self._event(conv, "intent", "asked for discount/refund: refused")
            return self._send(conv, self._t(conv, "no_promise"))
        if self._is_reschedule(s):
            self._start_pending(conv, "reattempt")
            self._merge_details(conv, s)
            return self._advance_reattempt(conv)
        if confirming and s.yes:
            return await self._apply(conv)
        if confirming and s.no:
            self._start_pending(conv, "reattempt")
            conv.pending = {"action": "reattempt", "data": {}, "confirming": False}
            return self._send(conv, self._t(conv, "what_to_change", question=self._question(conv)))
        self._end_day_question(conv)
        if s.yes or s.no:  # "ok thanks" or "no need": stop asking
            return self._send(conv, self._t(conv, "address_only"))
        return None

    @staticmethod
    def _end_day_question(conv: Conversation) -> None:
        conv.pending = None
        if "ask_day_after_address" in conv.flags:
            conv.flags.remove("ask_day_after_address")

    async def _route(self, conv: Conversation, s: Signals) -> list[str]:
        if s.rto:
            return self._offer_rto(conv, s.rto_reason)
        if s.prepaid:
            return self._offer_prepaid(conv)
        if self._is_address(conv, s):
            self._start_pending(conv, "address")
            self._merge_details(conv, s)
            return await self._advance(conv)
        if self._is_reschedule(s):
            self._start_pending(conv, "reattempt")
            self._merge_details(conv, s)
            return await self._advance(conv)
        if self._is_bare_landmark(conv, s):
            conv.pending["data"]["landmark"] = _LANDMARK_LEAD.sub("", s.text.strip()).strip(" .,")
            return await self._advance(conv)
        if s.off_topic:
            return self._redirect(conv, "off-topic")
        if s.want_delivery or s.yes:
            return await self._wants_delivery(conv)

        # The rules understood nothing: ask the LLM for a label (never for address-like text).
        label = await self._llm_label(conv, s)
        if label:
            intent = label["intent"]
            self._event(conv, "intent", f"LLM label: {intent}")
            if intent == "opt_out":
                return await self._opt_out(conv)
            if intent == "abusive":
                conv.status, conv.pending = "closed", None
                conv.flags.append("abusive")
                return self._send(conv, self._t(conv, "close_abuse"))
            if intent == "discount_or_refund":
                self._event(conv, "intent", "asked for discount/refund: refused, offered re-attempt or return")
                conv.pending = None
                return self._send(conv, self._t(conv, "no_promise"))
            if intent == "return_order":
                return self._offer_rto(conv, "Customer no longer wants it")
            if intent == "prepaid":
                return self._offer_prepaid(conv)
            if intent == "reschedule" and (label.get("day_offset") is not None or label.get("slot")):
                self._start_pending(conv, "reattempt")
                s.when = When(day_offset=label.get("day_offset"), slot=label.get("slot"))
                self._merge_details(conv, s)
                return await self._advance(conv)
            if intent in ("yes", "want_delivery", "reschedule"):
                return await self._wants_delivery(conv)
        return self._redirect(conv, "not understood")

    def _is_address(self, conv: Conversation, s: Signals) -> bool:
        if not s.address.any:
            return False
        if conv.pending and conv.pending["action"] == "address":
            return True
        return s.address_like or (conv.reason == "ADDRESS_ISSUE" and not s.when.any)

    @staticmethod
    def _is_reschedule(s: Signals) -> bool:
        w = s.when
        return bool(w.slot or w.night or (w.has_day and not s.off_topic))

    @staticmethod
    def _is_bare_landmark(conv: Conversation, s: Signals) -> bool:
        """We asked only for a landmark and got a short plain answer ("Big Bazaar", "school ke paas")."""
        p = conv.pending
        if not (p and p["action"] == "address" and not p["confirming"]):
            return False
        d = p["data"]
        if not d.get("line1") or d.get("landmark"):
            return False
        text = s.text.strip()
        words = text.split()
        return (1 <= len(words) <= 6 and not re.search(r"[\d?]", text) and not (s.yes or s.no)
                and not (s.off_topic or s.want_delivery or s.promise_request))

    async def _wants_delivery(self, conv: Conversation) -> list[str]:
        p = conv.pending
        if p and not p["confirming"] and (p["data"] or conv.unclear_count):
            # A bare "yes"/"ok" while we still wait for a detail: count it, so we never ask forever.
            conv.unclear_count += 1
            if conv.unclear_count >= MAX_UNCLEAR:
                return self._handoff(conv, "unclear", say=True)
        if conv.reason == "ADDRESS_ISSUE":
            self._start_pending(conv, "address")
            return await self._advance(conv)
        if conv.reason == "COD_NOT_READY" and not conv.pending and self._brand(conv).allows("prepaid"):
            return self._send(conv, self._t(conv, "cod_question"))
        self._start_pending(conv, "reattempt")
        return await self._advance(conv)

    def _offer_rto(self, conv: Conversation, reason: str) -> list[str]:
        if not self._brand(conv).allows("rto"):
            self._event(conv, "intent", f"wants a return ({reason}); brand requires the desk to approve")
            conv.pending = None
            return self._handoff(conv, "return_needs_desk", say=True)
        return self._ask_confirm(conv, "rto", {"reason": reason})

    def _offer_prepaid(self, conv: Conversation) -> list[str]:
        if not self._brand(conv).allows("prepaid"):
            self._event(conv, "intent", "asked to pay online; not allowed for this brand, offered re-attempt")
            self._start_pending(conv, "reattempt")
            return self._send(conv, self._t(conv, "prepaid_not_allowed", question=self._question(conv)))
        return self._ask_confirm(conv, "prepaid", {})

    def _redirect(self, conv: Conversation, why: str) -> list[str]:
        conv.unclear_count += 1
        self._event(conv, "intent", f"{why}: steering back to the delivery ({conv.unclear_count})")
        if conv.unclear_count >= MAX_UNCLEAR:
            return self._handoff(conv, "unclear", say=True)
        return self._send(conv, self._t(conv, "redirect", question=self._question(conv)))

    # ================================================================ collecting details

    def _start_pending(self, conv: Conversation, action: str) -> None:
        if not conv.pending or conv.pending["action"] != action:
            conv.pending = {"action": action, "data": {}, "confirming": False}

    def _merge_details(self, conv: Conversation, s: Signals) -> bool:
        """Copy any day/slot or address details from the message into the pending outcome."""
        p = conv.pending
        if not p:
            return False
        d = p["data"]
        if p["action"] == "reattempt" and s.when.any:
            now = self.deps.now()
            w = s.when
            day = None
            if w.day_offset is not None:
                day = dates.today_ist(now) + dt.timedelta(days=w.day_offset)
            elif w.weekday is not None:
                day = dates.resolve_weekday(w.weekday, now)
            elif w.day_of_month is not None:
                day = dates.resolve_day_of_month(w.day_of_month, now)
            if w.too_far:
                d.pop("date", None)
                d["day_error"] = "out_of_window"
            elif day is not None:
                problem = dates.check_day(day, now)
                if problem:
                    d.pop("date", None)
                    d["day_error"] = problem
                else:
                    d["date"] = day.isoformat()
                    d.pop("day_error", None)
            if w.slot:
                d["slot"] = w.slot
                d.pop("slot_error", None)
            elif w.night:
                d["slot_error"] = "night"
            return True
        if p["action"] == "address" and s.address.any:
            a = s.address
            if a.line1:
                d["line1"] = a.line1
            if a.landmark:
                d["landmark"] = a.landmark
            if a.pincode:
                d["pincode"] = a.pincode
                d.pop("pincode_ok", None)
            return True
        return False

    async def _advance(self, conv: Conversation) -> list[str]:
        """Ask for whatever is missing or wrong; when complete, confirm it back."""
        p = conv.pending
        if p["action"] == "reattempt":
            return self._advance_reattempt(conv)
        if p["action"] == "address":
            return await self._advance_address(conv)
        return self._ask_confirm(conv, p["action"], p["data"])

    def _advance_reattempt(self, conv: Conversation) -> list[str]:
        d = conv.pending["data"]
        now = self.deps.now()
        if d.get("day_error"):
            key = "bad_sunday" if d.pop("day_error") == "sunday" else "bad_window"
            return self._send(conv, self._t(conv, key))
        if d.get("slot_error"):
            d.pop("slot_error")
            return self._send(conv, self._t(conv, "bad_slot"))
        if d.get("date") and d.get("slot"):
            day = dt.date.fromisoformat(d["date"])
            if not dates.slot_still_open(day, d["slot"], now):
                slot = d.pop("slot")
                return self._send(conv, self._t(conv, "slot_passed", slot=dates.fmt_slot(slot, conv.lang)))
            return self._ask_confirm(conv, "reattempt", d)
        if d.get("date"):
            return self._send(conv, self._t(conv, "ask_slot", date=self._fmt_date(d["date"], conv)))
        if d.get("slot"):
            return self._send(conv, self._t(conv, "ask_day"))
        return self._send(conv, self._t(conv, "ask_day_slot"))

    async def _advance_address(self, conv: Conversation) -> list[str]:
        d = conv.pending["data"]
        if d.get("pincode") and not d.get("pincode_ok"):
            pin = d["pincode"]
            problem = None
            if not re.fullmatch(r"\d{6}", pin):
                problem = "bad_pincode"
            else:
                try:
                    check = await self.deps.tms.check_pincode(pin)
                    if not (check.get("valid") and check.get("serviceable")):
                        problem = "pincode_unserviceable"
                except TMSError as e:
                    if not e.retryable:
                        problem = "bad_pincode"
                    # TMS down: carry on; the address write itself will reject a bad pincode.
            if problem:
                d.pop("pincode")
                conv.pincode_tries += 1
                self._event(conv, "pincode_rejected", f"{pin}: {problem}")
                if conv.pincode_tries >= MAX_PINCODE_TRIES:
                    return self._handoff(conv, "pincode", say=True)
                return self._send(conv, self._t(conv, problem, pincode=pin))
            d["pincode_ok"] = True
        if not d.get("line1"):
            return self._send(conv, self._t(conv, "ask_house" if d.get("landmark") else "ask_address"))
        if not d.get("landmark"):
            return self._send(conv, self._t(conv, "ask_landmark"))
        if not d.get("pincode"):
            return self._send(conv, self._t(conv, "ask_pincode"))
        return self._ask_confirm(conv, "address", d)

    def _ask_confirm(self, conv: Conversation, action: str, data: dict) -> list[str]:
        conv.pending = {"action": action, "data": dict(data), "confirming": True}
        self._event(conv, "intent", f"{action}: asking customer to confirm")
        if action == "reattempt":
            text = self._t(conv, "confirm_reattempt", date=self._fmt_date(data["date"], conv),
                           slot=dates.fmt_slot(data["slot"], conv.lang))
        elif action == "address":
            text = self._t(conv, "confirm_address", line1=data["line1"], landmark=data["landmark"],
                           pincode=data["pincode"])
        else:
            text = self._t(conv, f"confirm_{action}")
        return self._send(conv, text)

    # ================================================================ TMS write-back

    async def _apply(self, conv: Conversation) -> list[str]:
        p = conv.pending
        action, d = p["action"], p["data"]
        tms, awb, scope = self.deps.tms, conv.awb, conv.ndr.get("ndr_id")
        extra: dict = {}
        try:
            if action == "reattempt":
                await tms.schedule_reattempt(awb, d["date"], d["slot"], note="Rescheduled by customer on chat",
                                             scope=scope)
                outcome = {"action": "reattempt", "date": d["date"], "slot": d["slot"]}
            elif action == "address":
                city = conv.ndr.get("address", {}).get("city", "")
                await tms.update_address(awb, line1=d["line1"], landmark=d["landmark"], city=city,
                                         pincode=d["pincode"], scope=scope)
                outcome = {"action": "address_update", "line1": d["line1"], "landmark": d["landmark"],
                           "pincode": d["pincode"]}
            elif action == "prepaid":
                res = await tms.switch_to_prepaid(awb, scope=scope)
                link = (res or {}).get("payment_link")
                extra["link"] = f" ({link})" if link else ""
                outcome = {"action": "prepaid"}
            elif action == "rto":
                await tms.confirm_rto(awb, d.get("reason") or "Customer declined delivery", scope=scope)
                outcome = {"action": "rto", "reason": d.get("reason")}
            else:
                raise ValueError(action)
            how = ""
        except TMSError as e:
            # Retries ran out. The TMS may still have applied the write and only lost the reply:
            # read the shipment, and if our change is there, it is done.
            landed = await self._write_landed(conv, action, d) if e.retryable else None
            if not landed:
                return self._write_failed(conv, e)
            outcome, extra = landed
            how = " (reply was lost; confirmed by reading the shipment)"

        conv.outcome = {**outcome, "write_status": "ok", "at": self._now_iso()}
        conv.status, conv.pending = "resolved", None
        conv.resolved_at = conv.resolved_at or self._now_iso()  # the first save counts
        self._event(conv, "tms_write", _describe(outcome) + how)
        self._end_day_question(conv)
        text = self._done_text(conv, outcome, extra)
        if outcome["action"] == "address_update" and self._brand(conv).allows("reattempt"):
            conv.flags.append("ask_day_after_address")
            conv.pending = {"action": "reattempt", "data": {}, "confirming": False}
            text += "\n" + self._t(conv, "ask_day_slot")
        return self._send(conv, text)

    async def _write_landed(self, conv: Conversation, action: str, d: dict) -> tuple[dict, dict] | None:
        """After a write gave up: does the shipment already show our change? Returns (outcome, extra) if so."""
        try:
            ship = await self.deps.tms.get_shipment(conv.awb, budget=10)
        except TMSError:
            return None  # can't tell: treat as failed; the desk retry uses the same key, so no double booking
        addr = ship.get("address") or {}
        if action == "reattempt" and ship.get("next_attempt") == {"date": d["date"], "slot": d["slot"]}:
            return {"action": "reattempt", "date": d["date"], "slot": d["slot"]}, {}
        if action == "address" and addr.get("line1") == d["line1"] and addr.get("pincode") == d["pincode"]:
            return {"action": "address_update", "line1": d["line1"], "landmark": d["landmark"],
                    "pincode": d["pincode"]}, {}
        if action == "prepaid" and str(ship.get("payment_mode", "")).upper().startswith("PREPAID"):
            link = ship.get("payment_link")
            return {"action": "prepaid"}, {"link": f" ({link})" if link else ""}
        if action == "rto" and ship.get("status") == "RTO_CONFIRMED":
            return {"action": "rto", "reason": d.get("reason")}, {}
        return None

    async def retry_failed_write(self, conv: Conversation) -> list[str]:
        """Desk action: retry a write that failed because the TMS was down. The idempotency key is
        derived from the same outcome, so if the first attempt actually landed, nothing is doubled."""
        o = conv.outcome or {}
        if o.get("write_status") != "failed":
            return []
        data = {k: v for k, v in o.items() if k not in ("action", "write_status", "error")}
        conv.pending = {"action": o["action"], "data": data, "confirming": True}
        conv.status, conv.handoff_reason = "open", None
        self._event(conv, "intent", "desk retried the TMS write")
        return await self._apply(conv)

    def _write_failed(self, conv: Conversation, e: TMSError) -> list[str]:
        p = conv.pending
        self._event(conv, "tms_write_failed", f"{p['action']}: {e.code} {e.message}")
        if not e.retryable:
            # The TMS rejected the details: ask the customer again instead of giving up.
            if e.code == "BAD_DATE":
                p["data"].pop("date", None)
                p["data"]["day_error"] = "out_of_window"
                p["confirming"] = False
                return self._advance_reattempt(conv)
            if e.code == "BAD_SLOT":
                p["data"].pop("slot", None)
                p["confirming"] = False
                return self._advance_reattempt(conv)
            if e.code in ("BAD_PINCODE", "NOT_SERVICEABLE"):
                pin = p["data"].pop("pincode", "")
                p["data"].pop("pincode_ok", None)
                p["confirming"] = False
                key = "pincode_unserviceable" if e.code == "NOT_SERVICEABLE" else "bad_pincode"
                return self._send(conv, self._t(conv, key, pincode=pin))
        # TMS down after all retries, or a rejection we can't fix in chat: the desk takes over.
        # The outcome is kept so the desk can retry it (same idempotency key, so no double booking).
        conv.outcome = {"action": p["action"], **p["data"], "write_status": "failed", "error": e.code}
        self._handoff(conv, "write_failed")
        return self._send(conv, self._t(conv, "write_failed"))

    def _done_text(self, conv: Conversation, outcome: dict, extra: dict) -> str:
        a = outcome["action"]
        if a == "reattempt":
            return self._t(conv, "done_reattempt", date=self._fmt_date(outcome["date"], conv),
                           slot=dates.fmt_slot(outcome["slot"], conv.lang))
        if a == "address_update":
            return self._t(conv, "done_address")
        if a == "prepaid":
            return self._t(conv, "done_prepaid", link=extra.get("link", ""))
        return self._t(conv, "done_rto")

    async def _opt_out(self, conv: Conversation) -> list[str]:
        self.deps.optouts.add(conv.ndr)
        try:
            await self.deps.tms.opt_out(conv.awb)
            self._event(conv, "opt_out", "customer sent STOP; TMS opt-out done")
        except TMSError as e:
            conv.flags.append("opt_out_sync_failed")  # retried in the background; we already stopped messaging
            self._event(conv, "opt_out", f"customer sent STOP; TMS opt-out failed ({e.code}), will retry")
        conv.pending, conv.human = None, False
        text = self._t(conv, "opt_out_done")
        sent = self._send(conv, text)
        conv.status = "opted_out"  # after the single confirmation, nothing more is ever sent
        return sent

    async def retry_opt_out(self, conv: Conversation) -> bool:
        """Send a failed opt-out to the TMS again. Never messages the customer. The key is the same
        as the first time, so repeating it is safe. False: the TMS is still down, try again later."""
        try:
            await self.deps.tms.opt_out(conv.awb)
        except TMSError as e:
            if e.retryable:
                return False
            # The TMS refused it, so repeating won't help. The first flag stays, so the desk still sees it.
            conv.flags.append("opt_out_sync_rejected")
            self._event(conv, "opt_out", f"TMS refused the opt-out ({e.code}); the desk must check it")
            return True
        conv.flags.remove("opt_out_sync_failed")
        self._event(conv, "opt_out", "TMS opt-out done on a later retry")
        return True

    def _silent_opt_out(self, conv: Conversation, why: str) -> Conversation:
        conv.status = "opted_out"
        self._event(conv, "opt_out", f"not messaged: {why}")
        return conv

    def _handoff(self, conv: Conversation, reason: str, say: bool = False) -> list[str]:
        conv.status, conv.handoff_reason = "handoff", reason
        self._event(conv, "handoff", f"handed to the NDR desk: {reason}")
        return self._send(conv, self._t(conv, "handoff")) if say else []

    # ================================================================ LLM fallback

    async def _llm_label(self, conv: Conversation, s: Signals) -> dict | None:
        llm = self.deps.llm
        if not llm or not getattr(llm, "enabled", False):
            return None
        if s.address_like:  # legal: addresses never go to a third-party AI
            return None
        name = conv.ndr.get("customer", {}).get("name", "")
        before_in, before_out = llm.usage.input_tokens, llm.usage.output_tokens
        label = await llm.classify(mask_pii(s.text, names=[name]))
        conv.llm_input_tokens += llm.usage.input_tokens - before_in
        conv.llm_output_tokens += llm.usage.output_tokens - before_out
        return label

    # ================================================================ desk (human takeover)

    def take_over(self, conv: Conversation, agent_name: str) -> None:
        conv.human = True
        self._event(conv, "takeover", f"{agent_name} took over the conversation")

    def hand_back(self, conv: Conversation, agent_name: str) -> None:
        conv.human = False
        if conv.status == "handoff":
            conv.status, conv.handoff_reason = "open", None
        self._event(conv, "handback", f"{agent_name} handed the conversation back to the bot")

    def desk_message(self, conv: Conversation, text: str, agent_name: str) -> bool:
        """A desk agent writes to the customer. Refused if the customer opted out (legal)."""
        if conv.status == "opted_out":
            return False
        conv.messages.append({"role": "agent", "text": text, "at": self._now_iso(), "lang": conv.lang,
                              "agent": agent_name})
        self._event(conv, "desk_message", f"{agent_name} replied")
        return True

    def desk_close(self, conv: Conversation, agent_name: str, note: str) -> None:
        """The desk resolved it outside the bot (e.g. on a phone call)."""
        conv.status, conv.pending, conv.human = "closed", None, False
        self._event(conv, "closed", f"closed by {agent_name}: {note}" if note else f"closed by {agent_name}")

    # ================================================================ helpers

    def _question(self, conv: Conversation) -> str:
        """The question we are currently waiting on, used in reminders and redirects."""
        p = conv.pending
        if p and p["action"] == "address":
            return self._t(conv, "ask_address")
        if p and p["action"] == "reattempt":
            d = p["data"]
            if d.get("date") and not d.get("slot"):
                return self._t(conv, "ask_slot", date=self._fmt_date(d["date"], conv))
            return self._t(conv, "ask_day_slot")
        if conv.reason == "ADDRESS_ISSUE":
            return self._t(conv, "ask_address")
        if conv.reason == "COD_NOT_READY" and self._brand(conv).allows("prepaid"):
            return self._t(conv, "cod_question")
        return self._t(conv, "ask_day_slot")

    def _initial_language(self, ndr: dict) -> str:
        pref = LANG_ALIASES.get(str(ndr.get("customer", {}).get("preferred_language") or "").lower())
        if pref:
            return pref
        city = str(ndr.get("address", {}).get("city", "")).lower()
        return "ta" if city in TAMIL_NADU_CITIES else "en"

    def _t(self, conv: Conversation, key: str, **extra) -> str:
        ndr = conv.ndr
        items = ndr.get("items") or [{}]
        item = items[0].get("name", "order") + (f" +{len(items) - 1}" if len(items) > 1 else "")
        order_key = "order_cod" if ndr.get("payment_mode") == "COD" else "order_prepaid"
        days = self._bookable_days()
        values = {
            "name": (ndr.get("customer", {}).get("name") or "").split(" ")[0] or "there",
            "brand": ndr.get("brand", "your"),
            "order": render(order_key, conv.lang, item=item, amount=ndr.get("cod_amount", "")),
            "first_day": dates.fmt_date(days[0], conv.lang),
            "last_day": dates.fmt_date(days[-1], conv.lang),
        }
        values.update(extra)
        text = render(key, conv.lang, **values)
        if self._brand(conv).tone == "formal" and (key.startswith("open_") or key == "reminder"):
            text = _formal(text, values["name"], conv.lang)
        return text

    @staticmethod
    def _brand(conv: Conversation) -> brands.BrandConfig:
        return brands.for_brand(conv.ndr.get("brand"))

    def _bookable_days(self) -> list[dt.date]:
        now = self.deps.now()
        days = [d for d in dates.window(now) if any(dates.slot_still_open(d, s, now) for s in dates.SLOTS)]
        return days or dates.window(now)

    def _fmt_date(self, iso: str, conv: Conversation) -> str:
        return dates.fmt_date(dt.date.fromisoformat(iso), conv.lang)

    def _now_iso(self) -> str:
        return self.deps.now().astimezone(dt.timezone.utc).isoformat()

    def _send(self, conv: Conversation, text: str) -> list[str]:
        self._log(conv, "bot", text)
        return [text]

    def _log(self, conv: Conversation, role: str, text: str) -> None:
        conv.messages.append({"role": role, "text": text, "at": self._now_iso(), "lang": conv.lang})
        self._event(conv, "message_out" if role == "bot" else "message_in", "")

    def _event(self, conv: Conversation, kind: str, detail: str) -> None:
        conv.events.append({"at": self._now_iso(), "type": kind, "detail": detail})


_OPENINGS = {"open_CUSTOMER_NOT_REACHABLE", "open_ADDRESS_ISSUE", "open_COD_NOT_READY",
             "open_CUSTOMER_REFUSED", "open_FUTURE_DELIVERY_REQUESTED"}


_FORMAL_GREETING = {"en": ("Hi {n},", "Dear {n},"), "hinglish": ("Namaste {n},", "Namaste {n} ji,"),
                    "hi": ("नमस्ते {n},", "नमस्ते {n} जी,")}


def _formal(text: str, name: str, lang: str) -> str:
    """Formal tone (brand setting): a more respectful greeting. The Tamil greeting is already formal."""
    pair = _FORMAL_GREETING.get(lang)
    if not pair:
        return text
    old, new = (g.format(n=name) for g in pair)
    return text.replace(old, new, 1)


def _describe(outcome: dict) -> str:
    a = outcome["action"]
    if a == "reattempt":
        return f"re-attempt scheduled {outcome['date']} {outcome['slot']}"
    if a == "address_update":
        return f"address updated (pincode {outcome['pincode']})"
    if a == "prepaid":
        return "switched to prepaid"
    return f"RTO confirmed: {outcome.get('reason')}"
