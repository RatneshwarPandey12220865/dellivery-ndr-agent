"""PII masking for anything that leaves our system (LLM prompts) or goes to logs.

Legal: no customer phone numbers or addresses in third-party AI logs.
Our approach has two layers:
1. Messages that look like an address are never sent to the LLM at all (see agent.py).
2. Everything that is sent is masked here first: phone numbers, emails, pincodes and any other
   number (house/flat numbers), plus the customer's name if we know it.
"""
from __future__ import annotations

import hashlib
import re

PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PINCODE = re.compile(r"(?<!\d)\d{6}(?!\d)")
NUMBER = re.compile(r"\d+")


def mask_pii(text: str, names: list[str] | None = None) -> str:
    out = PHONE.sub("<PHONE>", text or "")
    out = EMAIL.sub("<EMAIL>", out)
    out = PINCODE.sub("<PINCODE>", out)
    out = NUMBER.sub("<NUM>", out)
    for name in names or []:
        for part in name.split():
            if len(part) >= 3:
                out = re.sub(rf"\b{re.escape(part)}\b", "<NAME>", out, flags=re.IGNORECASE)
    return out


def phone_hash(phone: str) -> str:
    """Opt-outs are stored by hash, so the opt-out list itself holds no phone numbers."""
    digits = re.sub(r"\D", "", phone or "")[-10:]
    return hashlib.sha256(digits.encode()).hexdigest()
