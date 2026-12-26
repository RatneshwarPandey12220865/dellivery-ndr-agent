"""Service + API tests: eval hooks, timeline, poller, reminders, opt-out scope, concurrency.
Uses a temporary SQLite file and FakeTMS; no network."""
import asyncio
import datetime as dt

import pytest

from app.api import conversations
from app.config import settings
from app.service import ConversationService
from app.store import Store
from app.tms import TMSError
from tests.conftest import NOW, fresh_ndr


def start(client, awb="AWB1"):
    r = client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": "k1"})
    assert r.status_code == 200, r.text
    return r.json()


def say(client, cid, text):
    r = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return [m["text"] for m in r.json()["messages"]]


# ---------------------------------------------------------------- eval hooks (exact contract)


def test_eval_hooks_contract_and_write_back(env):
    body = start(env["client"])
    assert set(body) == {"conversation_id", "messages"} and body["messages"][0]["text"]
    cid = body["conversation_id"]
    assert say(env["client"], cid, "kal shaam ko bhej do")[0].startswith("Confirm")
    assert say(env["client"], cid, "haan sahi hai")[0].startswith("Ho gaya")
    assert env["tms"].writes == [("reattempt", "AWB1", {"date": "2026-12-24", "slot": "evening"})]


def test_eval_unknown_awb_is_404(env):
    r = env["client"].post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": "k1"})
    assert r.status_code == 404


def test_eval_unknown_conversation_is_404(env):
    r = env["client"].post("/api/eval/conversations/c_nope/messages", json={"text": "hi"})
    assert r.status_code == 404


def test_conversation_survives_restart(env, tmp_path):
    cid = start(env["client"])["conversation_id"]
    say(env["client"], cid, "tomorrow morning")
    # A new service on the same database file (as after a server restart) continues the chat.
    svc2 = ConversationService(Store(str(tmp_path / "test.db")), tms_factory=lambda k: env["tms"],
                               now=lambda: NOW)
    assert asyncio.run(svc2.handle_message(cid, "yes"))[0].startswith("Done")


def test_two_yes_at_once_book_once(env):
    cid = start(env["client"])["conversation_id"]
    say(env["client"], cid, "tomorrow morning")

    async def both():
        return await asyncio.gather(env["svc"].handle_message(cid, "yes"), env["svc"].handle_message(cid, "yes"))

    asyncio.run(both())
    assert len(env["tms"].writes) == 1


def test_eval_stop_is_scoped_to_the_shipment(env):
    """Sandbox test NDRs share one phone number, so a STOP in one test must not silence the next."""
    cid = start(env["client"], "AWB1")["conversation_id"]
    say(env["client"], cid, "STOP")
    assert start(env["client"], "AWB1")["messages"] == []  # same shipment: silent
    assert start(env["client"], "AWB2")["messages"] != []  # other shipment: still messaged


def test_live_stop_is_scoped_to_the_phone(env):
    svc, tms = env["svc"], env["tms"]
    same_phone = fresh_ndr(3)
    same_phone["customer"]["phone"] = tms.ndrs[0]["customer"]["phone"]

    async def go():
        c, _ = await svc.start_for_ndr(tms.ndrs[0], "k1", "live")
        await svc.handle_message(c.id, "STOP")
        _, msgs = await svc.start_for_ndr(same_phone, "k1", "live")
        return msgs

    assert asyncio.run(go()) == []


# ---------------------------------------------------------------- timeline + ops reads


def test_shipment_timeline_merges_agent_and_tms_events(env, monkeypatch):
    monkeypatch.setattr(conversations, "TMSClient", lambda api_key: env["tms"])
    cid = start(env["client"])["conversation_id"]
    say(env["client"], cid, "tomorrow morning")
    say(env["client"], cid, "yes")
    r = env["client"].get("/api/shipments/AWB1/timeline").json()
    types = [e["type"] for e in r["events"]]
    assert "DELIVERY_FAILED" in types and "ndr_received" in types and "tms_write" in types
    assert [e["at"] for e in r["events"]] == sorted(e["at"] for e in r["events"])


def test_ops_list_masks_phone_and_hides_key(env):
    start(env["client"])
    rows = env["client"].get("/api/conversations").json()
    assert rows[0]["phone"].startswith("XXXXXX") and "tms_key" not in rows[0]
    full = env["client"].get(f"/api/conversations/{rows[0]['id']}").json()
    assert full["ndr"]["customer"]["phone"].startswith("XXXXXX")


# ---------------------------------------------------------------- reminders


def test_one_reminder_then_desk(env, monkeypatch):
    monkeypatch.setattr(settings, "reminder_after_minutes", 30)
    monkeypatch.setattr(settings, "handoff_after_minutes", 60)
    cid = start(env["client"])["conversation_id"]
    svc, clock = env["svc"], env["clock"]

    clock["now"] = NOW + dt.timedelta(minutes=10)
    assert asyncio.run(svc.silence_tick()) == 0  # too early
    clock["now"] = NOW + dt.timedelta(minutes=31)
    assert asyncio.run(svc.silence_tick()) == 1  # reminder
    clock["now"] = NOW + dt.timedelta(minutes=60)
    assert asyncio.run(svc.silence_tick()) == 0  # reminder was only 29 min ago
    clock["now"] = NOW + dt.timedelta(minutes=95)
    assert asyncio.run(svc.silence_tick()) == 1  # hand-off
    conv, _, _ = env["store"].load_conversation(cid)
    assert conv.status == "handoff" and conv.reminders_sent == 1
    assert sum(1 for m in conv.messages if m["role"] == "bot") == 2  # opening + one reminder


# ---------------------------------------------------------------- poller


def test_poller_starts_fresh_ndrs_once_and_skips_old_ones(env):
    tms, svc = env["tms"], env["svc"]
    tms.ndrs.append(fresh_ndr(3, minutes_ago=600))  # too old: the desk has it
    assert asyncio.run(svc.poll_once("k1")) == 2
    assert asyncio.run(svc.poll_once("k1")) == 0  # nothing new
    tms.ndrs.append(fresh_ndr(4))
    assert asyncio.run(svc.poll_once("k1")) == 1  # only the new one
    awbs = sorted(c["ndr"]["awb"] for c in env["store"].list_conversations())
    assert awbs == ["AWB1", "AWB2", "AWB4"]


def test_poller_respects_the_per_cycle_cap(env, monkeypatch):
    monkeypatch.setattr(settings, "poll_max_new_per_cycle", 2)
    env["tms"].ndrs.extend(fresh_ndr(i) for i in range(3, 8))  # 7 fresh in total
    assert [asyncio.run(env["svc"].poll_once("k1")) for _ in range(5)] == [2, 2, 2, 1, 0]


def test_poller_reads_only_the_tail_after_the_first_scan(env):
    env["tms"].ndrs[:] = [fresh_ndr(i, minutes_ago=600) for i in range(1, 121)]  # 3 pages, all old
    asyncio.run(env["svc"].poll_once("k1"))
    env["tms"].reads = 0
    env["tms"].ndrs.append(fresh_ndr(200))
    assert asyncio.run(env["svc"].poll_once("k1")) == 1
    assert env["tms"].reads == 1  # only the last page, not all three


def test_poller_skips_ndr_already_started_by_eval_hook(env):
    start(env["client"], "AWB1")
    assert asyncio.run(env["svc"].poll_once("k1")) == 1  # only AWB2
    awbs = [c["ndr"]["awb"] for c in env["store"].list_conversations()]
    assert awbs.count("AWB1") == 1


def test_webhook_and_poller_do_not_double_start(env):
    svc = env["svc"]
    asyncio.run(svc.handle_webhook({"event": "ndr.created", "data": {"awb": "AWB1"}}, "k1"))
    asyncio.run(svc.poll_once("k1"))
    awbs = [c["ndr"]["awb"] for c in env["store"].list_conversations()]
    assert awbs.count("AWB1") == 1


def test_webhook_ignores_stale_ndr(env):
    env["tms"].ndrs.append(fresh_ndr(3, minutes_ago=600))  # a replayed event for a 10-hour-old NDR
    cid = asyncio.run(env["svc"].handle_webhook({"event": "ndr.created", "data": {"awb": "AWB3"}}, "k1"))
    assert cid is None
    assert env["store"].list_conversations() == []


# ---------------------------------------------------------------- desk retry after TMS outage


def test_desk_retry_after_tms_outage(env):
    env["tms"].fail_writes = 1
    cid = start(env["client"])["conversation_id"]
    say(env["client"], cid, "tomorrow morning")
    say(env["client"], cid, "yes")  # TMS down: handed to the desk
    assert env["tms"].writes == []
    r = env["client"].post(f"/api/conversations/{cid}/retry-write").json()
    assert r["messages"][0]["text"].startswith("Done")
    assert len(env["tms"].writes) == 1
    env["client"].post(f"/api/conversations/{cid}/retry-write")  # a second click does nothing
    assert len(env["tms"].writes) == 1


def test_webhook_requires_token_when_secret_set(env, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "tms_api_key", "k1")
    monkeypatch.setenv("WEBHOOK_SECRET", "s3cret")
    c = env["client"]
    body = {"event": "ndr.created", "data": {"awb": "AWB1"}}
    assert c.post("/api/webhooks/tms", json=body).status_code == 403
    assert c.post("/api/webhooks/tms?token=wrong", json=body).status_code == 403
    assert c.post("/api/webhooks/tms?token=s3cret", json=body).status_code == 200
    assert c.post("/api/webhooks/tms?token=s3cret", content=b"not json").status_code == 400


@pytest.mark.parametrize("text", ["STOP", "message mat bhejo"])
def test_stop_works_while_the_desk_owns_the_chat(env, text):
    c = env["client"]
    cid = start(c)["conversation_id"]
    c.post(f"/api/conversations/{cid}/takeover", json={"agent": "Fatima"})
    assert say(c, cid, "kal shaam ko") == []  # the bot stays silent for normal messages
    assert len(say(c, cid, text)) == 1  # one last confirmation
    conv = c.get(f"/api/conversations/{cid}").json()
    assert conv["status"] == "opted_out" and conv["human"] is False
    assert "AWB1" in env["tms"].opted_out
    r = c.post(f"/api/conversations/{cid}/desk-message", json={"text": "hello", "agent": "Fatima"})
    assert r.status_code == 409  # the desk can no longer message them
    assert say(c, cid, "hello?") == []


def test_stop_reaches_the_tms_after_an_outage(env):
    c, svc, tms = env["client"], env["svc"], env["tms"]
    cid = start(c)["conversation_id"]
    tms.fail_writes = 2  # down for the STOP itself and for the first background retry
    assert len(say(c, cid, "STOP")) == 1
    assert "AWB1" not in tms.opted_out
    assert c.get(f"/api/conversations/{cid}").json()["needs_desk"] is True

    assert asyncio.run(svc.opt_out_sync_tick()) == 0  # still down: stays in the queue
    assert asyncio.run(svc.opt_out_sync_tick()) == 1  # back up: delivered
    assert "AWB1" in tms.opted_out
    assert asyncio.run(svc.opt_out_sync_tick()) == 0  # nothing left to do
    conv = c.get(f"/api/conversations/{cid}").json()
    assert conv["status"] == "opted_out" and conv["needs_desk"] is False
    assert sum(m["role"] == "bot" for m in conv["messages"]) == 2  # opening + one confirmation, no extra message


def test_refused_opt_out_is_not_retried_forever_and_stays_with_the_desk(env, monkeypatch):
    c, svc, tms = env["client"], env["svc"], env["tms"]
    cid = start(c)["conversation_id"]
    tms.fail_writes = 1
    say(c, cid, "STOP")
    calls = []

    async def refuse(awb):
        calls.append(awb)
        raise TMSError(404, "NOT_FOUND", "unknown AWB", retryable=False)

    monkeypatch.setattr(tms, "opt_out", refuse)
    assert asyncio.run(svc.opt_out_sync_tick()) == 0
    assert asyncio.run(svc.opt_out_sync_tick()) == 0
    assert calls == ["AWB1"]
    assert c.get(f"/api/conversations/{cid}").json()["needs_desk"] is True
