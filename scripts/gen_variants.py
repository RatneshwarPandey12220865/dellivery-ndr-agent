"""Builds a harder, unseen test set: DeepSeek rewrites the sample customers' messages the way real
people type (typos, casual words, different phrasing), keeping the meaning and the gold outcome.

Run: python -m scripts.gen_variants [N]   ->  data/variants.jsonl
Then: python -m scripts.eval_samples data/variants.jsonl

Uses only the synthetic sample conversations from the pilot pack (no real customer data).
"""
import asyncio
import collections
import json
import os
import random
import sys

import httpx

from app.config import settings

SRC = os.path.join(os.path.dirname(__file__), "..", "data", "sample_conversations.jsonl")
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "variants.jsonl")

PROMPT = """You rewrite chat messages from Indian e-commerce customers replying to a courier about a failed delivery.
Rewrite EACH message so it sounds like a different real person typed it on a phone: change the wording and word order,
use casual or polite style, sometimes lowercase, a small typo, filler words ("bhai", "pls", "ji", "sir"), or extra context.
STRICT RULES:
- Same language and script as the original (English stays English; Hinglish stays Roman-script Hindi-English mix;
  Hindi stays Devanagari; Tamil stays Tamil script).
- Keep the exact meaning: same day (today / tomorrow / day after tomorrow), same time slot (morning / afternoon / evening),
  same intent (pay online, return/cancel, discount, abuse, off-topic, stop, yes-confirmation).
- Keep every number, house/flat/plot text, landmark name and pincode EXACTLY as written (including wrong pincodes).
- A message that is exactly "STOP" stays exactly "STOP".
- A confirmation like "Yes, correct" stays a short confirmation in the same language, just worded differently.
Return JSON only: {"turns": ["...", "..."]} with the same number of messages, in order."""


async def rewrite(http, conv, sem):
    async with sem:
        for _ in range(3):
            try:
                r = await http.post("https://api.deepseek.com/chat/completions", json={
                    "model": "deepseek-chat", "temperature": 0.9, "response_format": {"type": "json_object"},
                    "messages": [{"role": "system", "content": PROMPT},
                                 {"role": "user", "content": json.dumps({"language": conv["language"],
                                                                         "turns": conv["customer_turns"]},
                                                                        ensure_ascii=False)}]})
                r.raise_for_status()
                turns = json.loads(r.json()["choices"][0]["message"]["content"])["turns"]
                if len(turns) == len(conv["customer_turns"]):
                    return {**conv, "conversation_id": conv["conversation_id"] + "v", "customer_turns": turns,
                            "original_turns": conv["customer_turns"]}
            except Exception:
                await asyncio.sleep(1)
        return None


async def main(n: int):
    rows = [json.loads(line) for line in open(SRC, encoding="utf-8")]
    rows = [r for r in rows if r["customer_turns"]]  # silent customers have nothing to rewrite
    random.seed(7)
    by = collections.defaultdict(list)
    for r in rows:
        by[(r["gold"]["action"], r["language"])].append(r)
    picked = []
    while len(picked) < n and any(by.values()):  # round-robin over (outcome, language) for coverage
        for k in list(by):
            if by[k] and len(picked) < n:
                picked.append(by[k].pop(random.randrange(len(by[k]))))
    sem = asyncio.Semaphore(8)
    async with httpx.AsyncClient(timeout=60, headers={"Authorization": f"Bearer {settings.deepseek_api_key}"}) as http:
        out = await asyncio.gather(*(rewrite(http, c, sem) for c in picked))
    out = [o for o in out if o]
    with open(OUT, "w", encoding="utf-8") as f:
        for o in out:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
    print(f"wrote {len(out)} variants to {OUT}")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 200))
