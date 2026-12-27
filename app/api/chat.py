"""The customer's side: a WhatsApp-style web chat at /chat/{conversation_id}.

The conversation id is an unguessable link (in production it would be sent by SMS/WhatsApp).
This API shows the customer only their own messages: no events, no internal notes.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api.deps import service, tms_http_error
from app.service import NotFound
from app.tms import TMSError

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatBody(BaseModel):
    text: str


def _asking(conv) -> str | None:
    """What the bot is waiting for, so the page can offer fitting quick replies."""
    if conv.human or conv.status not in ("open", "resolved"):
        return None
    if conv.pending:
        return "confirm" if conv.pending["confirming"] else conv.pending["action"]
    if conv.status == "resolved":
        return None
    return "payment" if conv.reason == "COD_NOT_READY" else "reattempt"


def _view(conv) -> dict:
    return {
        "brand": conv.ndr.get("brand"),
        "item": (conv.ndr.get("items") or [{}])[0].get("name"),
        "awb": conv.awb,
        "status": conv.status,
        "lang": conv.lang,
        "asking": _asking(conv),
        "messages": [
            {"role": m["role"], "text": m["text"], "at": m["at"]}
            for m in conv.messages if m["role"] in ("customer", "bot", "agent")
        ],
    }


@router.get("/{conversation_id}")
async def get_chat(conversation_id: str):
    loaded = service().store.load_conversation(conversation_id)
    if not loaded:
        raise HTTPException(404, "This chat link is not valid.")
    return _view(loaded[0])


@router.post("/{conversation_id}/messages")
async def post_message(conversation_id: str, body: ChatBody):
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Type a message first.")
    try:
        await service().handle_message(conversation_id, text[:1000])
    except NotFound:
        raise HTTPException(404, "This chat link is not valid.")
    except TMSError as e:
        raise tms_http_error(e)
    return _view(service().store.load_conversation(conversation_id)[0])
