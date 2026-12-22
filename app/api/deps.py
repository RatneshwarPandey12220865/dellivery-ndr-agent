"""Shared objects for the API routes (created once in main.py)."""
from __future__ import annotations

from fastapi import HTTPException

from app.service import ConversationService
from app.tms import TMSError

_service: ConversationService | None = None


def set_service(service: ConversationService) -> None:
    global _service
    _service = service


def service() -> ConversationService:
    assert _service is not None, "service not initialised"
    return _service


def tms_http_error(e: TMSError) -> HTTPException:
    """Turn a TMS failure into a clear HTTP error for our callers."""
    if e.status == 401:
        return HTTPException(401, "TMS rejected the API key")
    if e.status == 404:
        return HTTPException(404, "Not found in the TMS")
    if e.retryable:
        return HTTPException(503, "TMS is unavailable right now, please retry")
    return HTTPException(502, f"TMS error: {e.code}")
