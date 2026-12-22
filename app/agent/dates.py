"""Re-attempt date rules: today to 3 days ahead (IST), never Sunday, three slots.

Assumption (documented in docs/discovery.md): a slot *today* is only offered if it has not
nearly passed (morning before 10:00, afternoon before 14:00, evening before 18:00 IST),
so we never book a courier for a slot that is already over.
"""
from __future__ import annotations

import datetime as dt

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
SLOTS = ("morning", "afternoon", "evening")
MAX_DAYS_AHEAD = 3
SUNDAY = 6
# Latest IST hour at which each slot can still be booked for today.
SLOT_CUTOFF_HOUR = {"morning": 10, "afternoon": 14, "evening": 18}

WEEKDAYS = {
    "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hinglish": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}
MONTHS = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hinglish": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    "ta": ["ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்", "நவம்பர்", "டிசம்பர்"],
}
SLOT_NAMES = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}


def today_ist(now: dt.datetime) -> dt.date:
    return now.astimezone(IST).date()


def window(now: dt.datetime) -> list[dt.date]:
    """Every day a re-attempt may be booked on (today included), Sundays removed."""
    today = today_ist(now)
    days = [today + dt.timedelta(days=i) for i in range(MAX_DAYS_AHEAD + 1)]
    return [d for d in days if d.weekday() != SUNDAY]


def check_day(day: dt.date, now: dt.datetime) -> str | None:
    """None if the day is bookable, else 'sunday' or 'out_of_window'."""
    if day.weekday() == SUNDAY:
        return "sunday"
    today = today_ist(now)
    if not (today <= day <= today + dt.timedelta(days=MAX_DAYS_AHEAD)):
        return "out_of_window"
    return None


def slot_still_open(day: dt.date, slot: str, now: dt.datetime) -> bool:
    if day != today_ist(now):
        return True
    return now.astimezone(IST).hour < SLOT_CUTOFF_HOUR[slot]


def resolve_weekday(weekday: int, now: dt.datetime) -> dt.date:
    """Next date (today or later) with that weekday."""
    today = today_ist(now)
    return today + dt.timedelta(days=(weekday - today.weekday()) % 7)


def resolve_day_of_month(day: int, now: dt.datetime) -> dt.date | None:
    today = today_ist(now)
    for i in range(0, 32):
        d = today + dt.timedelta(days=i)
        if d.day == day:
            return d
    return None


def fmt_date(day: dt.date, lang: str) -> str:
    lang = lang if lang in WEEKDAYS else "en"
    return f"{WEEKDAYS[lang][day.weekday()]}, {day.day} {MONTHS[lang][day.month - 1]}"


def fmt_slot(slot: str, lang: str) -> str:
    return SLOT_NAMES.get(lang, SLOT_NAMES["en"])[slot]
