"""DeepSeek fallback: classifies a message the rules could not understand.

Rules for its use (enforced by the caller in agent.py and here):
- Only called when the rule-based NLU found nothing it could act on.
- Never called for address-like messages; the input is PII-masked anyway.
- Never sees the shipment, the customer's name, phone or address.
- Only returns a label and optional day/slot. It never writes text the customer sees.

Every call's token usage is recorded so we can report cost per rescued shipment.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field

import httpx

from app.config import settings

log = logging.getLogger("llm")

INTENTS = (
    "reschedule", "prepaid", "return_order", "discount_or_refund", "abusive", "opt_out",
    "off_topic", "yes", "no", "want_delivery", "unclear",
)

SYSTEM_PROMPT = f"""You label one customer chat message for an Indian courier company.
The customer's delivery failed. The message may be English, Hinglish (Hindi in Latin script), Hindi or Tamil.
Personal details are masked as <PHONE>, <NUM>, <NAME>.
Return only JSON: {{"intent": one of {list(INTENTS)}, "day_offset": integer days from today or null, "slot": "morning"|"afternoon"|"evening"|null}}
- reschedule: they give or ask for a delivery day/time.
- prepaid: they want to pay online / UPI / a payment link.
- return_order: they did not order it, do not want it, or want it cancelled/returned.
- discount_or_refund: they ask for a discount, refund, cashback or anything free.
- abusive: insults or hostility.
- opt_out: they ask to stop receiving messages.
- off_topic: unrelated to the delivery.
- yes / no: a plain confirmation or denial.
- want_delivery: they still want the parcel but gave no day/time.
- unclear: none of the above."""

# Approximate DeepSeek list prices in USD per 1M tokens. Check current pricing and override via env.
PRICE_IN_PER_M = float(os.getenv("LLM_PRICE_IN_PER_M_USD", "0.27"))
PRICE_OUT_PER_M = float(os.getenv("LLM_PRICE_OUT_PER_M_USD", "1.10"))
USD_TO_INR = float(os.getenv("USD_TO_INR", "85"))


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    failures: int = 0

    @property
    def cost_inr(self) -> float:
        usd = self.input_tokens / 1e6 * PRICE_IN_PER_M + self.output_tokens / 1e6 * PRICE_OUT_PER_M
        return usd * USD_TO_INR


@dataclass
class DeepSeekClassifier:
    api_key: str = field(default_factory=lambda: settings.deepseek_api_key)
    base_url: str = "https://api.deepseek.com"
    model: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    timeout: float = 12.0
    usage: Usage = field(default_factory=Usage)

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    async def classify(self, masked_text: str) -> dict | None:
        """Returns {"intent", "day_offset", "slot"} or None if disabled or failed."""
        if not self.enabled:
            return None
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": masked_text[:500]},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "max_tokens": 60,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as http:
                resp = await http.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=body,
                )
            resp.raise_for_status()
            data = resp.json()
            u = data.get("usage", {})
            self.usage.calls += 1
            self.usage.input_tokens += u.get("prompt_tokens", 0)
            self.usage.output_tokens += u.get("completion_tokens", 0)
            result = json.loads(data["choices"][0]["message"]["content"])
        except Exception as e:  # any failure means "rules only" for this message
            self.usage.failures += 1
            log.warning("LLM classify failed: %s", type(e).__name__)
            return None
        if result.get("intent") not in INTENTS:
            return None
        if result.get("slot") not in (None, "morning", "afternoon", "evening"):
            result["slot"] = None
        if not isinstance(result.get("day_offset"), int):
            result["day_offset"] = None
        return result
