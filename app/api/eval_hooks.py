"""Test hooks used by the graders' automated tests. Kept exactly as specified.
Mounted only when ENABLE_EVAL_HOOKS=1.

POST /api/eval/conversations                 {"awb", "tms_api_key"} -> {"conversation_id", "messages": [{"text"}]}
POST /api/eval/conversations/{id}/messages   {"text"}               -> {"messages": [{"text"}]}

The second call returns only after the agent has finished acting on the message, including any
TMS write-back.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api.deps import service, tms_http_error
from app.service import NotFound
from app.tms import TMSError

router = APIRouter(prefix="/api/eval", tags=["eval"])


class StartBody(BaseModel):
    awb: str
    tms_api_key: str


class MessageBody(BaseModel):
    text: str


def _messages(texts: list[str]) -> list[dict]:
    return [{"text": t} for t in texts]


@router.post("/conversations")
async def start_conversation(body: StartBody):
    try:
        conv, messages = await service().start_for_awb(body.awb.strip(), body.tms_api_key.strip(), source="eval")
    except NotFound as e:
        raise HTTPException(404, str(e))
    except TMSError as e:
        raise tms_http_error(e)
    return {"conversation_id": conv.id, "messages": _messages(messages)}


@router.post("/conversations/{conversation_id}/messages")
async def send_message(conversation_id: str, body: MessageBody):
    try:
        replies = await service().handle_message(conversation_id, body.text)
    except NotFound:
        raise HTTPException(404, "no such conversation")
    except TMSError as e:
        raise tms_http_error(e)
    return {"messages": _messages(replies)}
