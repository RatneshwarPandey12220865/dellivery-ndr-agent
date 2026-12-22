"""Live check against the TMS sandbox. Run: python -m scripts.smoke_tms

1. Pages through every open NDR (tests pagination, rate limiting and 5xx retries).
2. Checks a good and a bad pincode.
3. Creates a fresh test NDR, books the same re-attempt twice, and confirms the
   shipment timeline shows exactly one booking (idempotency).
"""
import asyncio
import collections
import datetime as dt
import logging
import time

from app.config import settings
from app.tms import TMSClient

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")


def next_valid_day() -> str:
    """Tomorrow in IST, skipping Sunday."""
    ist = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    day = ist + dt.timedelta(days=1)
    if day.weekday() == 6:
        day += dt.timedelta(days=1)
    return day.isoformat()


async def main():
    async with TMSClient() as tms:
        t0 = time.monotonic()
        reasons = collections.Counter()
        ids = set()
        async for ev in tms.iter_ndrs(status="open"):
            ids.add(ev["ndr_id"])
            reasons[ev["reason_code"]] += 1
        print(f"1. paged {len(ids)} unique open NDRs in {time.monotonic() - t0:.0f}s: {dict(reasons)}")

        good = await tms.check_pincode("400013")
        bad = await tms.check_pincode("41102")
        print(f"2. pincode 400013 -> {good}, 41102 -> {bad}")

        # The test-NDR endpoint is sandbox-only, so call it directly (with the client's retry loop).
        ndr = await tms._request(
            "POST",
            "/v1/sandbox/ndr",
            json_body={"reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en", "customer_name": "Smoke Test"},
            idem_key=f"smoke-{time.time_ns()}",
        )
        awb, scope, day = ndr["awb"], ndr["ndr_id"], next_valid_day()
        await tms.schedule_reattempt(awb, day, "afternoon", note="smoke 1", scope=scope)
        await tms.schedule_reattempt(awb, day, "afternoon", note="smoke 2 (retry)", scope=scope)
        ship = await tms.get_shipment(awb)
        bookings = [e for e in ship["timeline"] if e["event"] == "REATTEMPT_SCHEDULED"]
        verdict = "OK" if len(bookings) == 1 else "DOUBLE BOOKED"
        print(f"3. {awb}: booked {day} afternoon twice -> {len(bookings)} booking(s) in timeline: {verdict}")


if __name__ == "__main__":
    assert settings.tms_api_key, "set TMS_API_KEY in .env"
    asyncio.run(main())
