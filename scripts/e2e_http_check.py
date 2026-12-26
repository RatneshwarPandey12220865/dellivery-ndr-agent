"""Black-box check of a running server, the way the graders call it.

Start the server with ENABLE_EVAL_HOOKS=1, then:
    python -m scripts.e2e_http_check http://localhost:8000

For each case it creates a fresh NDR in the TMS sandbox, plays the customer through the eval hooks,
then reads the shipment from the TMS and our merged timeline.
"""
import sys
import time

import httpx

from app.config import settings

CASES = [
    ("CUSTOMER_NOT_REACHABLE", "hinglish", ["Main ghar pe nahi tha, parso subah theek hai", "Haan sahi hai"],
     lambda s: s["status"] == "REATTEMPT_SCHEDULED" and s["next_attempt"]["slot"] == "morning"),
    ("ADDRESS_ISSUE", "ta", ["முகவரி தவறு. Flat 302, Shanti Apartments, Sector 21, Reliance Fresh அருகில், பின்கோடு 64101",
                             "மன்னிக்கவும், 641012", "ஆம், சரி"],
     lambda s: s["address"]["pincode"] == "641012"),
    ("COD_NOT_READY", "en", ["Send me a UPI link, I will pay now", "Yes, correct"],
     lambda s: s["payment_mode"] != "COD"),
    ("CUSTOMER_REFUSED", "hi", ["तुम लोग बेकार हो, परेशान मत करो।"],
     lambda s: s["status"] == "NDR"),  # abuse: closed politely, nothing written
    ("FUTURE_DELIVERY_REQUESTED", "en", ["STOP", "deliver tomorrow morning"],
     lambda s: s["opted_out"] and s["next_attempt"] is None),
]


def tms_call(method, path, **kw):
    for attempt in range(6):
        r = httpx.request(method, settings.tms_base_url + path, timeout=20,
                          headers={"Authorization": f"Bearer {settings.tms_api_key}"}, **kw)
        if r.status_code < 500 and r.status_code != 429:
            return r.json()
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"TMS kept failing on {path}")


def main(base: str) -> int:
    print("health:", httpx.get(f"{base}/health").json())
    failed = 0
    for reason, lang, turns, check in CASES:
        ndr = tms_call("POST", "/v1/sandbox/ndr", json={"reason_code": reason, "language": lang, "customer_name": "E2E"})
        awb = ndr["awb"]
        t0 = time.monotonic()
        r = httpx.post(f"{base}/api/eval/conversations", json={"awb": awb, "tms_api_key": settings.tms_api_key},
                       timeout=120).json()
        print(f"\n=== {reason} [{lang}] {awb}\n  BOT  {r['messages'][0]['text'][:90]}..." if r["messages"]
              else f"\n=== {reason} [{lang}] {awb}\n  (no opening)")
        for t in turns:
            out = httpx.post(f"{base}/api/eval/conversations/{r['conversation_id']}/messages", json={"text": t},
                             timeout=120).json()
            print(f"  USER {t}")
            for m in out["messages"]:
                print(f"  BOT  {m['text'][:110]}")
        shipment = tms_call("GET", f"/v1/shipments/{awb}")
        ok = check(shipment)
        failed += not ok
        timeline = httpx.get(f"{base}/api/shipments/{awb}/timeline", timeout=60).json()
        print(f"  TMS: status={shipment['status']} next={shipment.get('next_attempt')} pay={shipment['payment_mode']} "
              f"opted_out={shipment['opted_out']}  -> {'PASS' if ok else 'FAIL'}  ({time.monotonic() - t0:.1f}s)")
        print(f"  TMS timeline: {[e['event'] for e in shipment['timeline']]}")
        if "events" in timeline:  # needs the ops password, so a deployed server leaves it out
            print(f"  our timeline: {len(timeline['events'])} events, e.g. "
                  f"{[e['type'] for e in timeline['events'] if e['type'] not in ('message_in', 'message_out')]}")
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"))
