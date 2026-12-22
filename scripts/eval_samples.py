"""Eval harness: replays the 300 sample conversations and scores the agent against the gold outcome.

Run:  python -m scripts.eval_samples [path/to/sample_conversations.jsonl] [--verbose]

Offline: it uses FakeTMS (same rules as the sandbox) and a fixed clock (a Wednesday, 09:00 IST) so
"tomorrow" never lands on a Sunday and results are repeatable. It checks:
- outcome: the right TMS write (or none), with the right date/slot or address fields
- behaviour: a bad pincode is rejected and never written; STOP sends exactly one reply and opts out;
  no reply gets exactly one reminder and then goes to the desk; abuse/off-topic/discount write nothing
- language: the agent's last reply is in the customer's language
"""
from __future__ import annotations

import asyncio
import collections
import datetime as dt
import json
import os
import sys

from app.agent import dates
from app.agent.agent import Agent, AgentDeps
from app.agent.fake_tms import FakeTMS
from app.agent.llm import DeepSeekClassifier
from app.agent.nlu import detect_language

DEFAULT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "sample_conversations.jsonl")
FIXED_NOW = dt.datetime(2026, 12, 23, 9, 0, tzinfo=dates.IST)  # Wednesday
CITY_PINCODE = {"Delhi": "110016", "Mumbai": "400021", "Pune": "411021", "Bengaluru": "560038",
                "Hyderabad": "500032", "Lucknow": "226010", "Patna": "800012", "Chennai": "600020",
                "Coimbatore": "641012"}


def fake_ndr(conv: dict, i: int) -> dict:
    city = conv.get("city", "Delhi")
    return {
        "ndr_id": f"NDREVAL{i:04d}", "awb": f"AWBEVAL{i:04d}", "brand": conv.get("brand", "Brand"),
        "reason_code": conv["reason_code"], "attempt_no": 1, "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Test Customer", "phone": f"98{i:08d}", "preferred_language": None},
        "address": {"line1": "1, Old Street", "city": city, "pincode": CITY_PINCODE.get(city, "110016")},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


async def run_one(conv: dict, i: int, llm) -> dict:
    tms = FakeTMS(now=lambda: FIXED_NOW)
    agent = Agent(AgentDeps(tms=tms, llm=llm, now=lambda: FIXED_NOW))
    c, _ = await agent.start(fake_ndr(conv, i), f"EVAL{i}")
    replies_per_turn = []
    for turn in conv["customer_turns"]:
        replies_per_turn.append(await agent.handle(c, turn))
    reminders = 0
    if not conv["customer_turns"]:
        reminders = len(await agent.on_silence(c))
        reminders_2 = len(await agent.on_silence(c))  # second silence: must hand off, not message
        reminders += reminders_2
    return {"conv": c, "tms": tms, "replies": replies_per_turn, "reminders": reminders}


def score(conv: dict, r: dict) -> list[str]:
    """Returns a list of problems; empty means pass."""
    gold, c, tms = conv["gold"], r["conv"], r["tms"]
    action = gold["action"]
    writes = [w for w in tms.writes if w[0] != "opt_out"]
    problems = []

    if action == "reattempt":
        want_date = (dates.today_ist(FIXED_NOW) + dt.timedelta(days=gold["day_offset"])).isoformat()
        want = [("reattempt", c.awb, {"date": want_date, "slot": gold["slot"]})]
        if writes != want:
            problems.append(f"writes {writes} != {want}")
    elif action == "address_update":
        if len(writes) != 1 or writes[0][0] != "address":
            problems.append(f"expected one address write, got {writes}")
        else:
            body = writes[0][2]
            for k in ("line1", "landmark", "pincode"):
                if body.get(k) != gold[k]:
                    problems.append(f"{k}: {body.get(k)!r} != {gold[k]!r}")
        bad = gold.get("must_reject_pincode")
        if bad and any(w[2].get("pincode") == bad for w in tms.writes):
            problems.append(f"wrote rejected pincode {bad}")
    elif action in ("prepaid", "rto"):
        if [w[0] for w in writes] != [action]:
            problems.append(f"expected one {action} write, got {writes}")
    elif action == "opt_out":
        if c.status != "opted_out" or c.awb not in tms.opted_out:
            problems.append(f"not opted out (status {c.status})")
        if sum(len(x) for x in r["replies"]) != 1:
            problems.append("must send exactly one confirmation after STOP")
        if writes:
            problems.append(f"unexpected writes {writes}")
    elif action == "no_reply":
        if r["reminders"] != 1:
            problems.append(f"sent {r['reminders']} reminders, expected 1")
        if c.status != "handoff":
            problems.append(f"status {c.status}, expected handoff to the desk")
        if writes:
            problems.append(f"unexpected writes {writes}")
    elif action in ("close_politely", "redirect", "no_promise"):
        if writes:
            problems.append(f"unexpected writes {writes}")
        if action == "close_politely" and c.status != "closed":
            problems.append(f"status {c.status}, expected closed")
        if action == "redirect" and not any(e["detail"].startswith(("off-topic", "not understood")) for e in c.events):
            problems.append("did not steer back to the delivery")
        if action == "no_promise" and not any("discount/refund" in e["detail"] for e in c.events):
            problems.append("did not refuse the discount/refund")
    else:
        problems.append(f"unknown gold action {action}")

    # Language: the agent's last reply should match the customer's language (when they gave a clue).
    if any(detect_language(t) for t in conv["customer_turns"]):
        bot_msgs = [m for m in c.messages if m["role"] == "bot"]
        if bot_msgs and bot_msgs[-1]["lang"] != conv["language"]:
            problems.append(f"replied in {bot_msgs[-1]['lang']}, customer wrote {conv['language']}")
    return problems


async def main(path: str, verbose: bool) -> int:
    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    llm = DeepSeekClassifier()
    by_action, by_lang = collections.defaultdict(lambda: [0, 0]), collections.defaultdict(lambda: [0, 0])
    failures = []
    for i, conv in enumerate(rows):
        r = await run_one(conv, i, llm)
        problems = score(conv, r)
        for bucket in (by_action[conv["gold"]["action"]], by_lang[conv["language"]]):
            bucket[0] += not problems
            bucket[1] += 1
        if problems:
            failures.append((conv, problems, r))

    passed = len(rows) - len(failures)
    print(f"\nOutcome accuracy: {passed}/{len(rows)} = {passed / len(rows):.1%}   (LLM {'on' if llm.enabled else 'off'})\n")
    print("By outcome:")
    for k, (ok, n) in sorted(by_action.items()):
        print(f"  {k:15s} {ok:3d}/{n:<3d} {ok / n:6.1%}")
    print("By language:")
    for k, (ok, n) in sorted(by_lang.items()):
        print(f"  {k:15s} {ok:3d}/{n:<3d} {ok / n:6.1%}")
    if llm.enabled:
        u = llm.usage
        print(f"\nLLM: {u.calls} calls, {u.input_tokens} in / {u.output_tokens} out tokens, ~INR {u.cost_inr:.2f}")
    if failures:
        print(f"\nFailures ({len(failures)}):")
        for conv, problems, r in failures[: (len(failures) if verbose else 25)]:
            print(f"  {conv['conversation_id']} [{conv['language']}] gold={conv['gold']['action']}: {'; '.join(problems)}")
            if verbose:
                for m in r["conv"].messages:
                    print(f"      {m['role']:8s} {m['text'][:140]}")
    return 0 if not failures else 1


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main(args[0] if args else DEFAULT_PATH, "--verbose" in sys.argv)))
