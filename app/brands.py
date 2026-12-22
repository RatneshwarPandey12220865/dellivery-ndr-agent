"""Per-brand settings (G2): allowed actions, languages and tone.

Loaded from config/brands.json (path in BRANDS_CONFIG). A brand's entry only lists what differs
from "default". A broken or missing file falls back to the built-in default, so a bad edit can
never stop the agent.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("brands")

ACTIONS = ("reattempt", "address", "prepaid", "rto")
LANGS = ("en", "hinglish", "hi", "ta")
_DEFAULT = {"allowed_actions": list(ACTIONS), "languages": list(LANGS), "tone": "friendly"}


@dataclass(frozen=True)
class BrandConfig:
    name: str
    allowed_actions: tuple[str, ...]
    languages: tuple[str, ...]
    tone: str

    def allows(self, action: str) -> bool:
        return action in self.allowed_actions

    def language(self, lang: str) -> str:
        """The customer's language if the brand supports it, else the brand's first language."""
        return lang if lang in self.languages else self.languages[0]


def _path() -> Path:
    return Path(os.getenv("BRANDS_CONFIG", Path(__file__).resolve().parent.parent / "config" / "brands.json"))


@lru_cache(maxsize=1)
def _raw() -> dict:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.warning("brand config not loaded (%s); using defaults", type(e).__name__)
        return {}


def reload() -> None:
    _raw.cache_clear()


def for_brand(brand: str | None) -> BrandConfig:
    raw = _raw()
    merged = {**_DEFAULT, **raw.get("default", {}), **raw.get(brand or "", {})}
    actions = tuple(a for a in merged.get("allowed_actions", ()) if a in ACTIONS) or ("reattempt",)
    langs = tuple(lang for lang in merged.get("languages", ()) if lang in LANGS) or ("en",)
    tone = merged.get("tone") if merged.get("tone") in ("friendly", "formal") else "friendly"
    return BrandConfig(name=brand or "default", allowed_actions=actions, languages=langs, tone=tone)
