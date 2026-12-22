"""Pilot metrics for the ops console.

Definitions (kept here so the console, the discovery note and the walkthrough all agree):
- contacted: we sent the customer at least one message.
- replied: the customer wrote back at least once.
- resolved: the outcome was written to the TMS (re-attempt, address, prepaid or RTO).
- rescued: resolved with an outcome that keeps the parcel moving (re-attempt, address, prepaid).
  An RTO is resolved but not rescued.
- rescued %: rescued / contacted.
- time to first contact: failed attempt (NDR attempted_at) to our first message. Target 30 min.
- time to resolve: failed attempt to the TMS write. Target median under 2 hours.
- cost per rescued shipment: (LLM cost + messaging cost) / rescued. Messaging cost per
  conversation is an assumption (MSG_COST_INR_PER_CONVERSATION), to be replaced by the real
  WhatsApp rate once a channel is chosen.
"""
from __future__ import annotations

import datetime as dt
import os
import statistics

from app.agent.llm import PRICE_IN_PER_M, PRICE_OUT_PER_M, USD_TO_INR

RESCUE_ACTIONS = {"reattempt", "address_update", "prepaid"}
MSG_COST_INR = float(os.getenv("MSG_COST_INR_PER_CONVERSATION", "0.35"))


def _ts(v: str | None) -> dt.datetime | None:
    if not v:
        return None
    try:
        return dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None


def _minutes(a: dt.datetime | None, b: dt.datetime | None) -> float | None:
    return (b - a).total_seconds() / 60 if a and b and b >= a else None


def _median(xs: list[float]) -> float | None:
    return round(statistics.median(xs), 1) if xs else None


def _p90(xs: list[float]) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(0.9 * len(xs)))], 1)


def needs_desk(c: dict) -> bool:
    out = c.get("outcome") or {}
    return (c.get("status") == "handoff" or bool(c.get("human")) or out.get("write_status") == "failed"
            or "opt_out_sync_failed" in (c.get("flags") or []))


def compute(convs: list[dict]) -> dict:
    contacted = [c for c in convs if any(m["role"] in ("bot", "agent") for m in c.get("messages", []))]
    replied = [c for c in contacted if any(m["role"] == "customer" for m in c.get("messages", []))]
    resolved = [c for c in convs if c.get("status") == "resolved"]
    rescued = [c for c in resolved if (c.get("outcome") or {}).get("action") in RESCUE_ACTIONS]
    rto = [c for c in resolved if (c.get("outcome") or {}).get("action") == "rto"]

    first_contact, to_resolve = [], []
    for c in convs:
        attempted = _ts(c["ndr"].get("attempted_at")) or _ts(c.get("created_at"))
        if c in contacted:
            m = _minutes(attempted, _ts(c.get("created_at")))
            if m is not None:
                first_contact.append(m)
        if c in resolved:
            m = _minutes(attempted, _ts(c.get("resolved_at")))
            if m is not None:
                to_resolve.append(m)

    in_tok = sum(c.get("llm_input_tokens", 0) for c in convs)
    out_tok = sum(c.get("llm_output_tokens", 0) for c in convs)
    llm_inr = (in_tok / 1e6 * PRICE_IN_PER_M + out_tok / 1e6 * PRICE_OUT_PER_M) * USD_TO_INR
    msg_inr = len(contacted) * MSG_COST_INR

    def breakdown(key) -> dict:
        out: dict = {}
        for c in contacted:
            k = key(c) or "unknown"
            row = out.setdefault(k, {"contacted": 0, "rescued": 0})
            row["contacted"] += 1
            row["rescued"] += c in rescued
        return out

    pct = lambda a, b: round(100 * a / b, 1) if b else None  # noqa: E731
    return {
        "conversations": len(convs),
        "contacted": len(contacted),
        "replied": len(replied),
        "reply_rate_pct": pct(len(replied), len(contacted)),
        "resolved": len(resolved),
        "rescued": len(rescued),
        "rescued_pct": pct(len(rescued), len(contacted)),
        "rto_confirmed": len(rto),
        "opted_out": sum(c.get("status") == "opted_out" for c in convs),
        "closed": sum(c.get("status") == "closed" for c in convs),
        "open": sum(c.get("status") == "open" for c in convs),
        "needs_desk": sum(needs_desk(c) for c in convs),
        "first_contact_minutes": {"median": _median(first_contact), "p90": _p90(first_contact)},
        "time_to_resolve_minutes": {"median": _median(to_resolve), "p90": _p90(to_resolve)},
        "outcomes": {a: sum((c.get("outcome") or {}).get("action") == a for c in resolved)
                     for a in ("reattempt", "address_update", "prepaid", "rto")},
        "by_reason": breakdown(lambda c: c["ndr"].get("reason_code")),
        "by_language": breakdown(lambda c: c.get("lang")),
        "cost": {
            "llm_inr": round(llm_inr, 2),
            "messaging_inr": round(msg_inr, 2),
            "messaging_assumption_inr_per_conversation": MSG_COST_INR,
            "total_inr": round(llm_inr + msg_inr, 2),
            "per_rescued_inr": round((llm_inr + msg_inr) / len(rescued), 2) if rescued else None,
            "llm_tokens": {"input": in_tok, "output": out_tok},
        },
    }
