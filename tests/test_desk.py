"""Ops console backend: human takeover, desk messages, metrics, customer chat API, sign-in."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import metrics
from app.api import chat, conversations, eval_hooks
from app.api.deps import set_service
from tests.test_service import say, start


def full_app(svc):
    set_service(svc)
    app = FastAPI()
    for r in (eval_hooks.router, conversations.router, conversations.webhook_router, chat.router):
        app.include_router(r)
    return TestClient(app)


def test_takeover_silences_the_bot_and_handback_resumes(env):
    c = env["client"]
    cid = start(c)["conversation_id"]
    c.post(f"/api/conversations/{cid}/takeover", json={"agent": "Fatima"})
    assert say(c, cid, "tomorrow morning") == []  # the bot stays quiet; the desk sees the message
    c.post(f"/api/conversations/{cid}/handback", json={"agent": "Fatima"})
    assert say(c, cid, "tomorrow morning")[0].startswith("Just to confirm")


def test_desk_message_takes_over_and_shows_in_customer_chat(env):
    c = env["client"]
    cid = start(c)["conversation_id"]
    r = c.post(f"/api/conversations/{cid}/desk-message", json={"text": "Hi, Fatima from Dellivery here", "agent": "Fatima"})
    assert r.status_code == 200 and r.json()["human"] is True
    client = full_app(env["svc"])
    view = client.get(f"/api/chat/{cid}").json()
    assert view["messages"][-1] == {**view["messages"][-1], "role": "agent", "text": "Hi, Fatima from Dellivery here"}
    assert "events" not in view and "ndr" not in view  # the customer sees only messages


def test_desk_cannot_message_an_opted_out_customer(env):
    c = env["client"]
    cid = start(c)["conversation_id"]
    say(c, cid, "STOP")
    r = c.post(f"/api/conversations/{cid}/desk-message", json={"text": "hello?"})
    assert r.status_code == 409 and "opted out" in r.json()["detail"]


def test_customer_chat_round_trip(env):
    client = full_app(env["svc"])
    cid = start(env["client"])["conversation_id"]
    r = client.post(f"/api/chat/{cid}/messages", json={"text": "kal subah aa jao"}).json()
    assert r["messages"][-2]["role"] == "customer" and r["messages"][-1]["text"].startswith("Confirm")
    assert client.get("/api/chat/c_nope").status_code == 404


def test_close_by_desk(env):
    c = env["client"]
    cid = start(c)["conversation_id"]
    r = c.post(f"/api/conversations/{cid}/close", json={"text": "Sorted on a phone call"}).json()
    assert r["status"] == "closed" and any("phone call" in e["detail"] for e in r["events"])


def test_metrics(env):
    c = env["client"]
    a = start(c, "AWB1")["conversation_id"]
    for text in ("tomorrow morning", "yes"):  # rescued
        say(c, a, text)
    b = start(c, "AWB2")["conversation_id"]
    for text in ("I never ordered this", "yes"):  # returned
        say(c, b, text)
    m = c.get("/api/metrics").json()
    assert (m["contacted"], m["replied"], m["resolved"], m["rescued"], m["rto_confirmed"]) == (2, 2, 2, 1, 1)
    assert m["rescued_pct"] == 50.0
    assert m["outcomes"]["reattempt"] == 1 and m["outcomes"]["rto"] == 1
    assert m["cost"]["per_rescued_inr"] == round(2 * metrics.MSG_COST_INR, 2)  # no LLM used here
    assert m["by_reason"]["CUSTOMER_NOT_REACHABLE"]["contacted"] == 1


def test_metrics_time_to_resolve_counts_from_the_failed_attempt():
    conv = {"ndr": {"attempted_at": "2026-12-23T03:00:00+00:00"}, "created_at": "2026-12-23T03:10:00+00:00",
            "resolved_at": "2026-12-23T04:30:00+00:00", "status": "resolved", "outcome": {"action": "reattempt"},
            "messages": [{"role": "bot"}, {"role": "customer"}]}
    m = metrics.compute([conv])
    assert m["first_contact_minutes"]["median"] == 10 and m["time_to_resolve_minutes"]["median"] == 90


def test_ops_routes_need_sign_in_when_password_set(env, monkeypatch):
    monkeypatch.setenv("OPS_PASSWORD", "s3cret")
    client = full_app(env["svc"])
    assert client.get("/api/conversations").status_code == 401
    assert client.get("/api/conversations", auth=("fatima", "wrong")).status_code == 401
    assert client.get("/api/conversations", auth=("fatima", "s3cret")).status_code == 200
    # The graders' hooks and the customer chat do not need the ops password.
    cid = client.post("/api/eval/conversations", json={"awb": "AWB1", "tms_api_key": "k"}).json()["conversation_id"]
    assert client.get(f"/api/chat/{cid}").status_code == 200


def test_desk_name_comes_from_sign_in(env, monkeypatch):
    monkeypatch.setenv("OPS_PASSWORD", "s3cret")
    client = full_app(env["svc"])
    cid = start(env["client"])["conversation_id"]
    r = client.post(f"/api/conversations/{cid}/takeover", json={}, auth=("Fatima", "s3cret")).json()
    assert any("Fatima took over" in e["detail"] for e in r["events"])


def test_chat_says_what_the_bot_is_waiting_for(env):
    """The customer page picks its quick replies from this."""
    c = env["client"]
    cid = c.post("/api/eval/conversations", json={"awb": "AWB1", "tms_api_key": "k"}).json()["conversation_id"]
    assert c.get(f"/api/chat/{cid}").json()["asking"] == "reattempt"

    def after(text):
        return c.post(f"/api/chat/{cid}/messages", json={"text": text}).json()["asking"]

    assert after("tomorrow evening") == "confirm"
    assert after("yes") is None
