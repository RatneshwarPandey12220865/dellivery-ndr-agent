"""End-to-end check against the real TMS sandbox: creates fresh test NDRs, chats with the agent
(real TMSClient, real LLM if a key is set), then reads each shipment's timeline from the TMS.

Run: python -m scripts.live_agent_check
"""
import asyncio
import datetime as dt
import sys

from app.agent.agent import Agent, AgentDeps
from app.agent.llm import DeepSeekClassifier
from app.tms import TMSClient

CASES = [
    ("CUSTOMER_NOT_REACHABLE", "hinglish", ["Sorry phone band tha. kal shaam ko bhej do", "Haan sahi hai", "haan"]),
    ("ADDRESS_ISSUE", "hi", ["पता गलत है। Plot 9, Lane 4, Shivaji Colony, SBI ATM के पास, पिनकोड 40002",
                             "माफ़ कीजिए, 400021 है", "हाँ, सही है"]),
    ("COD_NOT_READY", "ta", ["பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?", "ஆம், சரி"]),
    ("CUSTOMER_REFUSED", "en", ["I never ordered this. Cancel it.", "Yes, correct"]),
    ("CUSTOMER_NOT_REACHABLE", "en", ["STOP", "hello?"]),
]


async def main():
    llm = DeepSeekClassifier()
    async with TMSClient() as tms:
        agent = Agent(AgentDeps(tms=tms, llm=llm))
        for reason, lang, turns in CASES:
            ndr = await tms._request("POST", "/v1/sandbox/ndr", idem_key=f"live-{dt.datetime.now().timestamp()}",
                                     json_body={"reason_code": reason, "language": lang, "customer_name": "Live Check"})
            conv, opening = await agent.start(ndr, ndr["ndr_id"])
            print(f"\n=== {reason} [{lang}] {ndr['awb']}")
            print(f"  BOT  {opening[0][:110]}...")
            for t in turns:
                print(f"  USER {t}")
                for reply in await agent.handle(conv, t):
                    print(f"  BOT  {reply[:110]}")
            ship = await tms.get_shipment(ndr["awb"])
            print(f"  -> status={conv.status} outcome={conv.outcome}")
            print(f"  -> TMS status={ship['status']} next_attempt={ship.get('next_attempt')} "
                  f"payment={ship.get('payment_mode')} opted_out={ship.get('opted_out')}")
            print(f"  -> TMS timeline: {[e['event'] for e in ship['timeline']]}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
