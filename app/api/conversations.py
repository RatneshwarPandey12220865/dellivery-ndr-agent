"""APIs for the ops console: conversations, per-shipment timeline, desk actions, metrics,
a demo NDR creator, plus the TMS webhook.

Phone numbers are masked in everything these routes return. All routes except the webhook
require ops sign-in when OPS_PASSWORD is set.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app import metrics
from app.api.auth import require_ops
from app.api.deps import service, tms_http_error
from app.config import settings
from app.service import NotFound
from app.tms import TMSClient, TMSError

log = logging.getLogger("api")
router = APIRouter(prefix="/api", tags=["ops"], dependencies=[Depends(require_ops)])
webhook_router = APIRouter(prefix="/api", tags=["webhook"])


class DeskBody(BaseModel):
    text: str = ""
    agent: str | None = None


class DemoBody(BaseModel):
    reason_code: str = "CUSTOMER_NOT_REACHABLE"
    language: str = "en"
    customer_name: str = "Demo Customer"


def _mask_phone(phone: str) -> str:
    return ("X" * max(0, len(phone) - 4)) + phone[-4:] if phone else ""


def _public(conv: dict, full: bool = False) -> dict:
    ndr = conv["ndr"]
    customer = ndr.get("customer", {})
    out = {
        "id": conv["id"],
        "awb": ndr.get("awb"),
        "ndr_id": ndr.get("ndr_id"),
        "brand": ndr.get("brand"),
        "reason": ndr.get("reason_code"),
        "city": ndr.get("address", {}).get("city"),
        "customer": customer.get("name"),
        "phone": _mask_phone(customer.get("phone", "")),
        "lang": conv.get("lang"),
        "status": conv.get("status"),
        "handoff_reason": conv.get("handoff_reason"),
        "human": conv.get("human"),
        "flags": conv.get("flags", []),
        "outcome": conv.get("outcome"),
        "reminders_sent": conv.get("reminders_sent"),
        "created_at": conv.get("created_at"),
        "resolved_at": conv.get("resolved_at"),
        "source": conv.get("source"),
        "needs_desk": metrics.needs_desk(conv),
        "attempted_at": ndr.get("attempted_at"),
        "updated_at": (conv.get("messages") or [{}])[-1].get("at") or conv.get("created_at"),
        "last_message": (conv.get("messages") or [{}])[-1].get("text", "")[:120],
        "last_role": (conv.get("messages") or [{}])[-1].get("role"),
    }
    if full:
        out["messages"] = conv.get("messages", [])
        out["events"] = conv.get("events", [])
        out["ndr"] = {**ndr, "customer": {**customer, "phone": out["phone"]}}
    return out


@router.get("/conversations")
async def list_conversations(status: str | None = None, limit: int = 500):
    return [_public(c) for c in service().store.list_conversations(status=status, limit=limit)]


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str):
    loaded = service().store.load_conversation(conversation_id)
    if not loaded:
        raise HTTPException(404, "no such conversation")
    conv, _, source = loaded
    return _public({**conv.to_dict(), "source": source}, full=True)


@router.post("/conversations/{conversation_id}/retry-write")
async def retry_write(conversation_id: str):
    """Desk action: retry a TMS write that failed after all automatic retries."""
    try:
        replies = await service().retry_write(conversation_id)
    except NotFound:
        raise HTTPException(404, "no such conversation")
    return {"messages": [{"text": t} for t in replies]}


@router.get("/shipments/{awb}/timeline")
async def shipment_timeline(awb: str):
    """Every event for one shipment: ours (messages, intents, writes, opt-outs, hand-offs)
    merged with the TMS's own timeline, oldest first."""
    convs = service().store.conversations_for_awb(awb)
    events = [
        {**e, "source": "agent", "conversation_id": c["id"]}
        for c in convs for e in c.get("events", [])
    ]
    tms_key = None
    if convs:
        loaded = service().store.load_conversation(convs[-1]["id"])
        tms_key = loaded[1] if loaded else None
    tms_key = tms_key or settings.tms_api_key
    tms_status = None
    if tms_key:
        try:
            async with TMSClient(api_key=tms_key) as tms:
                shipment = await tms.get_shipment(awb)
            tms_status = {k: shipment.get(k) for k in ("status", "next_attempt", "payment_mode", "opted_out")}
            events += [{"at": e["at"], "type": e["event"], "detail": e.get("detail", ""), "source": "tms"}
                       for e in shipment.get("timeline", [])]
        except TMSError as e:
            if not convs:
                raise tms_http_error(e)
            tms_status = {"error": e.code}
    if not events:
        raise HTTPException(404, "no events for this shipment")
    events.sort(key=lambda e: e["at"])
    return {"awb": awb, "tms": tms_status, "events": events}


async def _desk(conversation_id: str, action: str, body: DeskBody, user: str) -> dict:
    try:
        conv = await service().desk_action(conversation_id, action, body.agent or user, body.text)
    except NotFound:
        raise HTTPException(404, "no such conversation")
    except ValueError as e:
        raise HTTPException(409, str(e))
    return _public({**conv.to_dict(), "source": None}, full=True)


@router.post("/conversations/{conversation_id}/takeover")
async def take_over(conversation_id: str, body: DeskBody = DeskBody(), user: str = Depends(require_ops)):
    """The bot stops replying; the desk agent owns the conversation."""
    return await _desk(conversation_id, "take_over", body, user)


@router.post("/conversations/{conversation_id}/handback")
async def hand_back(conversation_id: str, body: DeskBody = DeskBody(), user: str = Depends(require_ops)):
    return await _desk(conversation_id, "hand_back", body, user)


@router.post("/conversations/{conversation_id}/desk-message")
async def desk_message(conversation_id: str, body: DeskBody, user: str = Depends(require_ops)):
    return await _desk(conversation_id, "message", body, user)


@router.post("/conversations/{conversation_id}/close")
async def close(conversation_id: str, body: DeskBody = DeskBody(), user: str = Depends(require_ops)):
    return await _desk(conversation_id, "close", body, user)


@router.get("/metrics")
async def get_metrics(source: str | None = None, since_hours: float | None = None):
    """Pilot metrics. source=live|eval to split real traffic from test traffic."""
    convs = service().store.list_conversations(limit=100000)
    if source:
        convs = [c for c in convs if c.get("source") == source]
    if since_hours:
        cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=since_hours)
        convs = [c for c in convs if c.get("created_at") and dt.datetime.fromisoformat(c["created_at"]) >= cutoff]
    return metrics.compute(convs)


@router.post("/demo/ndr")
async def demo_ndr(body: DemoBody):
    """Creates a fresh test NDR in the TMS sandbox and starts its chat (for demos)."""
    if not settings.tms_api_key:
        raise HTTPException(503, "no TMS key configured")
    try:
        async with TMSClient() as tms:
            ndr = await tms._request(
                "POST", "/v1/sandbox/ndr", idem_key=f"demo-{dt.datetime.now().timestamp()}",
                json_body={"reason_code": body.reason_code, "language": body.language,
                           "customer_name": body.customer_name[:60]},
            )
        conv, _ = await service().start_for_ndr(ndr, settings.tms_api_key, "live")
    except TMSError as e:
        raise tms_http_error(e)
    return {"conversation_id": conv.id, "awb": ndr["awb"], "chat_url": f"/chat/{conv.id}"}


@webhook_router.post("/webhooks/tms")
async def tms_webhook(request: Request):
    """Receives ndr.created. Acks at once and handles it in the background (the TMS may retry
    slow webhooks). The poller still runs, because the TMS webhook drops events."""
    if not settings.tms_api_key:
        raise HTTPException(503, "no TMS key configured")
    secret = os.getenv("WEBHOOK_SECRET", "")
    if secret and not secrets.compare_digest(request.query_params.get("token", ""), secret):
        raise HTTPException(403, "bad webhook token")
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "body must be JSON")
    if not isinstance(payload, dict):
        raise HTTPException(400, "body must be a JSON object")

    async def work():
        try:
            await service().handle_webhook(payload, settings.tms_api_key)
        except Exception as e:  # never let a bad webhook crash anything
            log.warning("webhook handling failed: %s", type(e).__name__)

    task = asyncio.create_task(work())
    _background.add(task)  # keep a reference, or the task can be garbage-collected mid-run
    task.add_done_callback(_background.discard)
    return {"ok": True}


_background: set[asyncio.Task] = set()
