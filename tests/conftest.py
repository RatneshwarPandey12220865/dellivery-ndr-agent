"""Shared test setup: a fixed clock, NDR builders, and the `env` fixture (temp SQLite + FakeTMS + API)."""
import datetime as dt

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agent import dates
from app.agent.fake_tms import FakeTMS
from app.api import chat, conversations, eval_hooks
from app.api.deps import set_service
from app.service import ConversationService
from app.store import Store

NOW = dt.datetime(2026, 12, 23, 9, 0, tzinfo=dates.IST)  # a Wednesday


def ndr(reason="CUSTOMER_NOT_REACHABLE", city="Delhi", lang=None, phone="9876543210", awb="AWB1", brand="Plum"):
    return {"ndr_id": "NDR1", "awb": awb, "brand": brand, "reason_code": reason, "attempt_no": 1,
            "payment_mode": "COD", "cod_amount": 499,
            "customer": {"name": "Asha Verma", "phone": phone, "preferred_language": lang},
            "address": {"line1": "1, Old St", "city": city, "pincode": "110016"},
            "items": [{"name": "Kurta", "qty": 1}]}


def fresh_ndr(i, minutes_ago=5, **kw):
    n = ndr(awb=f"AWB{i}", phone=f"90000000{i:02d}", **kw)
    n["ndr_id"] = f"NDR{i}"
    n["attempted_at"] = (NOW - dt.timedelta(minutes=minutes_ago)).isoformat()
    return n


@pytest.fixture(autouse=True)
def ignore_local_env(monkeypatch):
    """A developer's .env (console password, webhook token) must not change how the tests behave."""
    for name in ("OPS_PASSWORD", "WEBHOOK_SECRET", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def env(tmp_path):
    clock = {"now": NOW}
    tms = FakeTMS(now=lambda: clock["now"], ndrs=[fresh_ndr(1), fresh_ndr(2, reason="ADDRESS_ISSUE")])
    store = Store(str(tmp_path / "test.db"))
    svc = ConversationService(store, llm=None, tms_factory=lambda key: tms, now=lambda: clock["now"])
    set_service(svc)
    app = FastAPI()
    for r in (eval_hooks.router, conversations.router, conversations.webhook_router, chat.router):
        app.include_router(r)
    return {"tms": tms, "store": store, "svc": svc, "client": TestClient(app), "clock": clock}
