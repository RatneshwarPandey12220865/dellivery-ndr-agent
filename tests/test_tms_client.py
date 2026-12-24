"""Tests for the TMS client against a fake TMS that misbehaves on purpose.

No network and no real waiting: sleeps are replaced with a recorder.
"""
import asyncio
import json

import httpx
import pytest

from app.tms.client import TMSClient, TMSError, idempotency_key
from app.tms.ratelimit import RateLimiter


class FakeTMS:
    """Behaves like the sandbox: dedupes writes on Idempotency-Key, keeps a timeline."""

    def __init__(self, total_ndrs=0, fail_plan=None):
        self.ndrs = [{"ndr_id": f"N{i}", "awb": f"A{i}"} for i in range(total_ndrs)]
        self.timeline = []  # every write the TMS actually applied
        self.seen_keys = {}  # idempotency key -> stored response
        self.requests = []
        # fail_plan: list of actions for successive requests: "500", "429", "lose" (apply, then drop the response)
        self.fail_plan = list(fail_plan or [])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        action = self.fail_plan.pop(0) if self.fail_plan else None
        if action == "500":
            return httpx.Response(500, text="Internal Server Error")
        if action == "429":
            return httpx.Response(429, headers={"Retry-After": "2"}, json={"error": {"code": "RATE_LIMITED"}})

        if request.method == "GET" and request.url.path == "/v1/ndr":
            page = int(request.url.params.get("page", 1))
            per_page = int(request.url.params.get("per_page", 50))
            chunk = self.ndrs[(page - 1) * per_page : page * per_page]
            has_next = page * per_page < len(self.ndrs)
            body = {"data": chunk, "page": page, "total": len(self.ndrs), "next_page": page + 1 if has_next else None}
            return httpx.Response(200, json=body)

        if request.method == "POST":
            if request.url.path.endswith("/reattempt") and json.loads(request.content)["date"] == "2026-12-27":
                return httpx.Response(422, json={"error": {"code": "BAD_DATE", "message": "Sunday"}})
            key = request.headers.get("Idempotency-Key")
            if key and key in self.seen_keys:
                response = self.seen_keys[key]
            else:
                self.timeline.append((request.url.path, json.loads(request.content)))
                response = {"status": "OK", "n": len(self.timeline)}
                if key:
                    self.seen_keys[key] = response
            if action == "lose":
                # The write succeeded on the server, but the client never hears back.
                raise httpx.ReadTimeout("response lost", request=request)
            return httpx.Response(200, json=response)

        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "nope"}})


class SleepRecorder:
    def __init__(self):
        self.calls = []

    async def __call__(self, seconds):
        self.calls.append(seconds)


def make_client(fake, sleep=None, max_attempts=6):
    sleep = sleep or SleepRecorder()
    limiter = RateLimiter(limit=1000, sleep=sleep)  # effectively unlimited in these tests
    return TMSClient(
        api_key="test-key",
        base_url="http://tms.test",
        transport=httpx.MockTransport(fake),
        limiter=limiter,
        sleep=sleep,
        max_attempts=max_attempts,
    )


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- retries


def test_retries_500_then_succeeds():
    fake = FakeTMS(total_ndrs=3, fail_plan=["500", "500"])
    sleep = SleepRecorder()

    async def go():
        async with make_client(fake, sleep) as tms:
            return await tms.list_ndrs()

    body = run(go())
    assert body["total"] == 3
    assert len(fake.requests) == 3
    assert len(sleep.calls) == 2  # backed off twice


def test_gives_up_after_max_attempts_and_says_retryable():
    fake = FakeTMS(fail_plan=["500"] * 10)

    async def go():
        async with make_client(fake, max_attempts=4) as tms:
            await tms.list_ndrs()

    with pytest.raises(TMSError) as e:
        run(go())
    assert e.value.retryable is True
    assert len(fake.requests) == 4


def test_429_honours_retry_after():
    fake = FakeTMS(total_ndrs=1, fail_plan=["429"])
    sleep = SleepRecorder()

    async def go():
        async with make_client(fake, sleep) as tms:
            return await tms.list_ndrs()

    run(go())
    assert 2.0 in sleep.calls


def test_4xx_is_not_retried():
    fake = FakeTMS()

    async def go():
        async with make_client(fake) as tms:
            await tms.schedule_reattempt("A1", "2026-12-27", "morning", scope="N1")

    with pytest.raises(TMSError) as e:
        run(go())
    assert e.value.code == "BAD_DATE"
    assert e.value.retryable is False
    assert len(fake.requests) == 1


# ---------------------------------------------------------------- idempotency


def test_lost_response_does_not_double_book():
    """The grader's TMS sometimes loses the response to a write that succeeded."""
    fake = FakeTMS(fail_plan=["lose", "500"])

    async def go():
        async with make_client(fake) as tms:
            return await tms.schedule_reattempt("A1", "2026-12-24", "morning", scope="N1")

    run(go())
    assert len(fake.requests) == 3  # lost, 500, ok
    assert len(fake.timeline) == 1  # but only one booking
    keys = {r.headers["Idempotency-Key"] for r in fake.requests}
    assert len(keys) == 1  # same key on every retry


def test_repeating_the_same_outcome_later_is_still_one_booking():
    """Even a fresh client (e.g. after a server restart) derives the same key."""
    fake = FakeTMS()

    async def go():
        async with make_client(fake) as tms:
            await tms.schedule_reattempt("A1", "2026-12-24", "morning", note="first", scope="N1")
        async with make_client(fake) as tms:
            await tms.schedule_reattempt("A1", "2026-12-24", "morning", note="different note", scope="N1")

    run(go())
    assert len(fake.timeline) == 1


def test_different_slot_is_a_new_booking():
    fake = FakeTMS()

    async def go():
        async with make_client(fake) as tms:
            await tms.schedule_reattempt("A1", "2026-12-24", "morning", scope="N1")
            await tms.schedule_reattempt("A1", "2026-12-24", "evening", scope="N1")

    run(go())
    assert len(fake.timeline) == 2


def test_key_is_stable_and_field_order_does_not_matter():
    a = idempotency_key("A1", "address", {"line1": "x", "pincode": "411021"}, "N1")
    b = idempotency_key("A1", "address", {"pincode": "411021", "line1": "x"}, "N1")
    assert a == b
    assert a != idempotency_key("A1", "address", {"line1": "x", "pincode": "411021"}, "N2")


def test_write_without_key_is_refused():
    async def go():
        async with make_client(FakeTMS()) as tms:
            await tms._request("POST", "/v1/shipments/A1/rto", json_body={})

    with pytest.raises(ValueError):
        run(go())


# ---------------------------------------------------------------- pagination


def test_iter_ndrs_reads_every_page_even_with_failures():
    fake = FakeTMS(total_ndrs=123, fail_plan=["500", None, "429"])

    async def go():
        async with make_client(fake) as tms:
            return [e async for e in tms.iter_ndrs(per_page=50)]

    events = run(go())
    assert len(events) == 123
    assert len({e["ndr_id"] for e in events}) == 123  # no duplicates, nothing skipped


# ---------------------------------------------------------------- rate limiter


def test_rate_limiter_waits_when_window_is_full():
    now = [0.0]
    waits = []

    async def fake_sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(limit=30, window=60.0, clock=lambda: now[0], sleep=fake_sleep)

    async def go():
        for _ in range(30):
            await limiter.acquire()
            now[0] += 0.1  # 30 calls in 3 seconds
        await limiter.acquire()  # the 31st must wait for the first to leave the window

    run(go())
    assert len(waits) == 1
    assert waits[0] == pytest.approx(57.0)


def test_stops_retrying_when_the_call_budget_is_spent():
    """A customer is waiting: with the TMS failing, one call stops at its time budget, not after 6 tries."""
    fake = FakeTMS(fail_plan=["500"] * 10)
    now = [0.0]

    async def slow_sleep(seconds):  # every back-off "takes" 10 seconds of the budget
        now[0] += 10

    async def go():
        tms = TMSClient(api_key="test-key", base_url="http://tms.test", transport=httpx.MockTransport(fake),
                        limiter=RateLimiter(limit=1000, sleep=slow_sleep), sleep=slow_sleep, max_attempts=6,
                        call_budget=25, clock=lambda: now[0])
        async with tms:
            await tms.list_ndrs()

    with pytest.raises(TMSError) as e:
        run(go())
    assert e.value.retryable is True and "out of time" in e.value.message
    assert len(fake.requests) == 3  # t=0, 10, 20; the next try would start past 25s
