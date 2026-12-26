"""An in-memory TMS with the same methods as TMSClient, for the eval harness and tests.

It applies the same rules as the sandbox (date window, no Sunday, 6-digit pincode) and records
every write, deduping on the same (action, fields, scope) the real client derives its key from.
"""
from __future__ import annotations

import datetime as dt
import re

from app.agent import dates
from app.tms.client import TMSError, idempotency_key


class FakeTMS:
    def __init__(self, now=lambda: dt.datetime.now(dt.timezone.utc), unserviceable=(), fail_writes=0, ndrs=(),
                 lose_responses=0, fail_reads=0):
        self.now = now
        self.unserviceable = set(unserviceable)
        self.writes: list[tuple[str, str, dict]] = []  # (action, awb, body) actually applied
        self.opted_out: set[str] = set()
        self._keys: set[str] = set()
        self.fail_writes = fail_writes  # next N writes fail as "TMS down" (nothing applied)
        self.lose_responses = lose_responses  # next N writes ARE applied, but the caller sees "TMS down"
        self.fail_reads = fail_reads  # next N shipment reads fail as "TMS down"
        self.ndrs: list[dict] = list(ndrs)  # the NDR feed
        self.reads = 0

    # Used as `async with factory(key) as tms`, like TMSClient.
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def list_ndrs(self, status="open", page=1, per_page=50):
        self.reads += 1
        chunk = self.ndrs[(page - 1) * per_page: page * per_page]
        return {"data": chunk, "page": page, "total": len(self.ndrs),
                "next_page": page + 1 if page * per_page < len(self.ndrs) else None}

    async def get_ndr_by_awb(self, awb):
        return next((n for n in self.ndrs if n["awb"] == awb), None)

    async def get_shipment(self, awb, *, budget=None):
        if self.fail_reads > 0:
            self.fail_reads -= 1
            raise TMSError(None, "UNAVAILABLE", "gave up after retries", retryable=True)
        # Same shape as the sandbox: current state follows the writes applied so far.
        ship = {"awb": awb, "status": "NDR", "payment_mode": "COD", "payment_link": None, "next_attempt": None,
                "address": {}, "opted_out": awb in self.opted_out,
                "timeline": [{"at": "2026-12-23T03:00:00+00:00", "event": "DELIVERY_FAILED", "detail": ""}]}
        for action, a, body in self.writes:
            if a != awb:
                continue
            if action == "reattempt":
                ship.update(status="REATTEMPT_SCHEDULED", next_attempt=dict(body))
            elif action == "address":
                ship["address"] = dict(body)
            elif action == "prepaid":
                ship.update(payment_mode="PREPAID_PENDING", payment_link=f"https://pay.example/{awb}")
            elif action == "rto":
                ship["status"] = "RTO_CONFIRMED"
        return ship

    async def check_pincode(self, pincode):
        valid = bool(re.fullmatch(r"\d{6}", pincode))
        return {"pincode": pincode, "valid": valid, "serviceable": valid and pincode not in self.unserviceable}

    def _write(self, action, awb, body, key):
        if self.fail_writes > 0:
            self.fail_writes -= 1
            raise TMSError(None, "UNAVAILABLE", "gave up after retries", retryable=True)
        if key not in self._keys:
            self._keys.add(key)
            self.writes.append((action, awb, body))
        if self.lose_responses > 0:
            self.lose_responses -= 1
            raise TMSError(None, "UNAVAILABLE", "response lost after retries", retryable=True)

    async def schedule_reattempt(self, awb, date, slot, *, note=None, scope=None):
        day = dt.date.fromisoformat(date)
        if dates.check_day(day, self.now()):
            raise TMSError(422, "BAD_DATE", "date out of range or Sunday", retryable=False)
        if slot not in dates.SLOTS:
            raise TMSError(422, "BAD_SLOT", "bad slot", retryable=False)
        self._write("reattempt", awb, {"date": date, "slot": slot},
                    idempotency_key(awb, "reattempt", {"date": date, "slot": slot}, scope))
        return {"status": "REATTEMPT_SCHEDULED"}

    async def update_address(self, awb, *, line1, landmark, city, pincode, scope=None):
        if not re.fullmatch(r"\d{6}", pincode):
            raise TMSError(422, "BAD_PINCODE", "pincode must be 6 digits", retryable=False)
        if pincode in self.unserviceable:
            raise TMSError(422, "NOT_SERVICEABLE", "We do not deliver to this pincode", retryable=False)
        body = {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode}
        self._write("address", awb, body, idempotency_key(awb, "address", body, scope))
        return {"status": "ADDRESS_UPDATED"}

    async def switch_to_prepaid(self, awb, *, scope=None):
        self._write("prepaid", awb, {"mode": "prepaid"}, idempotency_key(awb, "payment-mode", {"mode": "prepaid"}, scope))
        return {"status": "NDR", "payment_mode": "PREPAID", "payment_link": None}

    async def confirm_rto(self, awb, reason, *, scope=None):
        self._write("rto", awb, {"reason": reason}, idempotency_key(awb, "rto", {}, scope))
        return {"status": "RTO"}

    async def opt_out(self, awb):
        if not self.fail_writes:
            self.opted_out.add(awb)
        self._write("opt_out", awb, {}, idempotency_key(awb, "opt-out", {}))
        return {"opted_out": True}
