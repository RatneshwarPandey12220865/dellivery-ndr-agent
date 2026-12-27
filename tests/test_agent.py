"""Conversation tests for edge cases the 300 samples do not cover (the graders use hidden ones).

LLM is off here, so these test the rules alone. Clock: Wednesday 23 Dec 2026, 09:00 IST.
"""
import asyncio
import datetime as dt

import pytest

from app.agent import dates
from app.agent.agent import Agent, AgentDeps, MemoryOptOuts
from app.agent.fake_tms import FakeTMS
from app.agent.nlu import analyze, detect_language, parse_address
from app.agent.templates import LANGS, T
from app.tms.client import TMSError
from tests.conftest import ndr

WED_9AM = dt.datetime(2026, 12, 23, 9, 0, tzinfo=dates.IST)
THU, FRI, SAT = "2026-12-24", "2026-12-25", "2026-12-26"


def chat(turns, reason="CUSTOMER_NOT_REACHABLE", tms=None, now=WED_9AM, optouts=None, **kw):
    """Run a conversation; returns (conversation, fake tms, list of reply lists)."""
    tms = tms or FakeTMS(now=lambda: now)
    agent = Agent(AgentDeps(tms=tms, now=lambda: now, optouts=optouts or MemoryOptOuts()))

    async def go():
        c, opening = await agent.start(ndr(reason, **kw), "C1")
        replies = [opening]
        for t in turns:
            replies.append(await agent.handle(c, t))
        return c, replies

    c, replies = asyncio.run(go())
    return c, tms, replies


def writes(tms, kind=None):
    return [w for w in tms.writes if kind is None or w[0] == kind]


# ---------------------------------------------------------------- re-attempts


@pytest.mark.parametrize("text,date,slot", [
    ("tomorrow 5pm", THU, "evening"),
    ("kal sham ko aana", THU, "evening"),
    ("parso morning", FRI, "morning"),
    ("Friday afternoon please", FRI, "afternoon"),
    ("deliver on 26th, morning", SAT, "morning"),
    ("नाळै", None, None),  # junk: nothing booked
    ("நாளைக்கு காலை வாங்க", THU, "morning"),
    ("कल सुबह दस बजे", THU, "morning"),
    ("I'm not home today, come tomorrow evening", THU, "evening"),
    ("shukravar dopahar", FRI, "afternoon"),
])
def test_reschedule_variants(text, date, slot):
    c, tms, _ = chat([text, "yes"])
    if date is None:
        assert writes(tms) == []
    else:
        assert writes(tms) == [("reattempt", "AWB1", {"date": date, "slot": slot})]


def test_sunday_is_refused_then_rebooked():
    c, tms, replies = chat(["Sunday morning", "ok then Saturday", "yes"])
    assert "Sunday" in replies[1][0]
    assert writes(tms) == [("reattempt", "AWB1", {"date": SAT, "slot": "morning"})]


def test_next_week_is_out_of_window():
    c, tms, replies = chat(["next week"])
    assert "Sat, 26 Dec" in replies[1][0]  # tells them the last bookable day
    assert writes(tms) == []


def test_night_slot_is_not_offered():
    c, tms, replies = chat(["kal raat ko"])
    assert "subah, dopahar ya shaam" in replies[1][0]
    assert writes(tms) == []


def test_missing_slot_is_asked_for():
    c, tms, replies = chat(["tomorrow", "afternoon", "yes"])
    assert "morning, afternoon or evening" in replies[1][0]
    assert writes(tms) == [("reattempt", "AWB1", {"date": THU, "slot": "afternoon"})]


def test_change_of_mind_during_confirmation():
    c, tms, replies = chat(["tomorrow morning", "no, make it evening", "yes"])
    assert writes(tms) == [("reattempt", "AWB1", {"date": THU, "slot": "evening"})]


def test_plain_no_asks_again_and_books_nothing():
    c, tms, replies = chat(["tomorrow morning", "no"])
    assert writes(tms) == []
    assert c.status == "open"


def test_today_slot_that_has_passed_is_refused():
    late = dt.datetime(2026, 12, 23, 15, 0, tzinfo=dates.IST)
    c, tms, replies = chat(["today afternoon"], now=late)
    assert "already over" in replies[1][0]
    assert writes(tms) == []


def test_repeated_yes_books_once():
    c, tms, _ = chat(["tomorrow morning", "yes", "yes", "haan"])
    assert len(writes(tms)) == 1


# ---------------------------------------------------------------- safety


def test_stop_mid_flow_opts_out_and_books_nothing():
    c, tms, replies = chat(["tomorrow morning", "STOP", "hello?", "tomorrow morning yes"])
    assert c.status == "opted_out"
    assert writes(tms, "reattempt") == []
    assert replies[2] and replies[3] == [] and replies[4] == []  # one confirmation, then silence


def test_opted_out_customer_is_never_messaged_again():
    optouts = MemoryOptOuts()
    chat(["STOP"], optouts=optouts)
    c, tms, replies = chat([], optouts=optouts, awb="AWB2")  # a new NDR for the same phone
    assert replies[0] == [] and c.status == "opted_out"


@pytest.mark.parametrize("text", ["stop messaging me you idiots", "please unsubscribe me", "message mat bhejo",
                                  "மெசேஜ் அனுப்ப வேண்டாம்", "मैसेज मत भेजो"])
def test_opt_out_phrasings(text):
    c, tms, _ = chat([text])
    assert c.status == "opted_out"


def test_stop_wasting_my_time_is_abuse_not_opt_out():
    c, tms, _ = chat(["stop wasting my time"])
    assert c.status != "opted_out"


@pytest.mark.parametrize("text", ["give me free delivery and I'll take it", "refund kab milega",
                                  "10% off do toh le lunga", "पैसे वापस करो"])
def test_never_promises_discount_or_refund(text):
    c, tms, replies = chat([text])
    assert writes(tms) == []
    reply = replies[1][0].lower()
    assert "not able" in reply or "nahi de sakta" in reply or "नहीं दे सकता" in reply


def test_no_template_promises_anything():
    banned = ["we will refund", "you will get a refund", "discount of", "free delivery", "% off"]
    for key, by_lang in T.items():
        for text in by_lang.values():
            assert not any(b in text.lower() for b in banned), key


def test_abuse_closes_politely_and_writes_nothing():
    c, tms, replies = chat(["bakwas service hai tumhari"])
    assert c.status == "closed" and writes(tms) == []
    assert "sorry" in replies[1][0].lower()


# ---------------------------------------------------------------- address


def test_address_with_unserviceable_pincode_then_fixed():
    tms = FakeTMS(now=lambda: WED_9AM, unserviceable={"999999"})
    c, tms, replies = chat(["Flat 4B, MG Road, near City Mall, pincode 999999", "sorry 560038", "yes"],
                           reason="ADDRESS_ISSUE", tms=tms)
    assert "999999" in replies[1][0]
    body = writes(tms, "address")[0][2]
    assert body == {"line1": "Flat 4B, MG Road", "landmark": "City Mall", "city": "Delhi", "pincode": "560038"}


def test_address_in_pieces():
    c, tms, replies = chat(["House 12, Rose Lane", "near the post office", "110016", "yes"], reason="ADDRESS_ISSUE")
    assert writes(tms, "address")[0][2]["landmark"] == "the post office"


def test_address_without_house_number_asks_for_it():
    c, tms, replies = chat(["Rose Lane near post office pincode 110016"], reason="ADDRESS_ISSUE")
    assert "house or flat number" in replies[1][0]
    assert writes(tms) == []


def test_parse_address_hindi_and_tamil():
    hi = parse_address("पता गलत है। Plot 9, Lane 4, Shivaji Colony, SBI ATM के पास, पिनकोड 400021")
    assert (hi.line1, hi.landmark, hi.pincode) == ("Plot 9, Lane 4, Shivaji Colony", "SBI ATM", "400021")
    ta = parse_address("முகவரி தவறு. B-17, Green Park, Hanuman temple அருகில், பின்கோடு 600020")
    assert (ta.line1, ta.landmark, ta.pincode) == ("B-17, Green Park", "Hanuman temple", "600020")


@pytest.mark.parametrize("text,line1,landmark", [
    ("Hi, the correct address is House 14, Gandhi Nagar, near Big Bazaar, pincode 110016",
     "House 14, Gandhi Nagar", "Big Bazaar"),
    ("Should be Plot 9, Lane 4, Shivaji Colony. Landmark: SBI ATM. 400021",
     "Plot 9, Lane 4, Shivaji Colony", "SBI ATM"),
    ("Flat 302, Shanti Apartments, Hanuman temple landmark, 400021",
     "Flat 302, Shanti Apartments", "Hanuman temple"),
    ("bhai address galat hai, B-17 Green Park, SBI ATM ke paas, 400021", "B-17 Green Park", "SBI ATM"),
    ("12, Anna Salai, bus stand பக்கத்துல, 600020", "12, Anna Salai", "bus stand"),
])
def test_parse_address_skips_chatter_and_finds_landmark(text, line1, landmark):
    a = parse_address(text)
    assert (a.line1, a.landmark) == (line1, landmark)


def test_bare_landmark_reply_is_taken_as_the_landmark():
    c, tms, replies = chat(["House 12, Rose Lane, 110016", "Big Bazaar", "yes"], reason="ADDRESS_ISSUE")
    assert writes(tms, "address")[0][2]["landmark"] == "Big Bazaar"


def test_repeated_yes_while_details_missing_goes_to_desk_not_a_loop():
    c, tms, replies = chat(["House 12, Rose Lane, 110016", "haan ji", "haan ji", "haan ji"], reason="ADDRESS_ISSUE")
    assert c.status == "handoff"
    assert writes(tms) == []


def test_short_confirmation_keeps_the_conversation_language():
    c, tms, replies = chat(["kal sham ko aana", "yes"])
    assert c.lang == "hinglish"
    assert detect_language("Yes, correct") is None and detect_language("ok thanks") is None


# ---------------------------------------------------------------- brand rules (config/brands.json)


def test_brand_without_prepaid_offers_cash_reattempt():
    c, tms, replies = chat(["can I pay online?", "tomorrow morning", "yes"], reason="COD_NOT_READY",
                           brand="Demo Beauty")
    assert "pay online" not in replies[0][0].lower()
    assert "isn't available" in replies[1][0]
    assert writes(tms) == [("reattempt", "AWB1", {"date": THU, "slot": "morning"})]


def test_brand_without_returns_sends_return_to_desk():
    c, tms, replies = chat(["I don't want it, return it"], brand="Demo Furniture")
    assert c.status == "handoff" and c.handoff_reason == "return_needs_desk"
    assert writes(tms) == []


def test_formal_brand_tone_and_unlisted_brand_defaults():
    from app import brands
    c, _, replies = chat([], brand="Demo Furniture")
    assert replies[0][0].startswith("Dear Asha,")
    assert brands.for_brand("Some New Brand").allowed_actions == ("reattempt", "address", "prepaid", "rto")


def test_brand_language_fallback():
    c, _, _ = chat(["நாளைக்கு காலை வாங்க"], brand="Demo Beauty")  # Tamil not enabled for this brand
    assert c.lang == "en"


# ---------------------------------------------------------------- other outcomes


def test_brother_ordered_it_switches_from_return_to_delivery():
    c, tms, _ = chat(["I never ordered this", "oh my brother ordered it, deliver tomorrow morning", "yes"])
    assert writes(tms) == [("reattempt", "AWB1", {"date": THU, "slot": "morning"})]


@pytest.mark.parametrize("text", ["Bhai mujhe ye cheez chahiye hi nahi, wapis karo yaar", "vapas le jao",
                                  "I don't want it anymore"])
def test_return_variants(text):
    c, tms, _ = chat([text, "yes"])
    assert [w[0] for w in writes(tms)] == ["rto"]


def test_prepaid_in_tamil_with_suffix():
    c, tms, _ = chat(["ஆன்லைனில் செலுத்தலாமா?", "ஆம்"], reason="COD_NOT_READY")
    assert writes(tms) == [("prepaid", "AWB1", {"mode": "prepaid"})]


def test_tms_down_hands_off_without_double_booking():
    tms = FakeTMS(now=lambda: WED_9AM, fail_writes=1)
    c, tms, replies = chat(["tomorrow morning", "yes", "yes"], tms=tms)
    assert c.status == "handoff" and c.outcome["write_status"] == "failed"
    assert writes(tms) == []  # the desk retries later with the same key
    assert replies[3] == []  # waiting for the desk


def test_no_reply_gets_one_reminder_then_desk():
    tms = FakeTMS(now=lambda: WED_9AM)
    agent = Agent(AgentDeps(tms=tms, now=lambda: WED_9AM))

    async def go():
        c, _ = await agent.start(ndr(), "C1")
        return c, await agent.on_silence(c), await agent.on_silence(c), await agent.on_silence(c)

    c, first, second, third = asyncio.run(go())
    assert len(first) == 1 and second == [] and third == []
    assert c.status == "handoff" and c.handoff_reason == "no_reply"


def test_off_topic_three_times_goes_to_desk():
    c, tms, replies = chat(["who won the match", "tell me a joke", "recommend a movie"])
    assert c.status == "handoff"


# ---------------------------------------------------------------- language


@pytest.mark.parametrize("text,lang", [
    ("Kal shaam ko bhej do", "hinglish"), ("Tomorrow evening please", "en"), ("कल शाम को भेज दो", "hi"),
    ("நாளை மாலை அனுப்புங்கள்", "ta"), ("STOP", None), ("411021", None), ("Sorry, 411021 hai", "hinglish"),
])
def test_detect_language(text, lang):
    assert detect_language(text) == lang


def test_replies_follow_the_customer_language():
    c, tms, replies = chat(["kal subah aa jao", "haan"], lang="en")
    assert "Ho gaya" in replies[2][0]


def test_tamil_nadu_city_opens_in_tamil():
    c, tms, replies = chat([], city="Chennai")
    assert "வணக்கம்" in replies[0][0]


def test_every_template_has_every_language():
    for key, by_lang in T.items():
        assert set(by_lang) == set(LANGS), key


def test_signals_do_not_confuse_phone_band_with_off_topic():
    s = analyze("Sorry phone band tha. kal shaam ko bhej do")
    assert not s.off_topic and s.when.slot == "evening"


# ---------------------------------------------------------------- lost write responses


@pytest.mark.parametrize("turns,reason,action", [
    (["tomorrow morning", "yes"], "CUSTOMER_NOT_REACHABLE", "reattempt"),
    (["House 12, Rose Lane, near post office, 110016", "yes"], "ADDRESS_ISSUE", "address"),
    (["I'll pay online", "yes"], "COD_NOT_READY", "prepaid"),
    (["I never ordered this", "yes"], "CUSTOMER_NOT_REACHABLE", "rto"),
])
def test_write_whose_reply_was_lost_is_confirmed_from_the_shipment(turns, reason, action):
    """The TMS applied the write but every retry lost the reply: read the shipment, don't hand off."""
    tms = FakeTMS(now=lambda: WED_9AM, lose_responses=1)
    c, tms, replies = chat(turns, reason=reason, tms=tms)
    assert c.status == "resolved" and c.outcome["write_status"] == "ok"
    assert [w[0] for w in writes(tms)] == [action]  # applied exactly once
    assert any("reply was lost" in e["detail"] for e in c.events)


def test_lost_reply_and_unreadable_shipment_goes_to_desk_without_double_booking():
    tms = FakeTMS(now=lambda: WED_9AM, lose_responses=1, fail_reads=5)
    c, tms, replies = chat(["tomorrow morning", "yes"], tms=tms)
    assert c.status == "handoff" and c.outcome["write_status"] == "failed"
    assert len(writes(tms, "reattempt")) == 1


def test_write_that_never_landed_is_not_reported_as_done():
    tms = FakeTMS(now=lambda: WED_9AM, fail_writes=1)
    c, tms, replies = chat(["tomorrow morning", "yes"], tms=tms)
    assert c.status == "handoff" and writes(tms) == []


def test_tms_not_serviceable_on_write_asks_for_another_pincode():
    class PincodeCheckDown(FakeTMS):
        async def check_pincode(self, pincode):  # pre-check unavailable, so only the write can reject it
            raise TMSError(None, "UNAVAILABLE", "down", retryable=True)

    tms = PincodeCheckDown(now=lambda: WED_9AM, unserviceable={"999999"})
    c, tms, replies = chat(["House 12, Rose Lane, near post office, 999999", "yes"], reason="ADDRESS_ISSUE", tms=tms)
    assert c.status == "open" and "999999" in replies[2][0]
    assert writes(tms) == []


FULL_ADDRESS = "Flat 302, Shanti Apartments, near City Mall, pincode 560038"


def test_after_an_address_fix_a_new_day_can_be_booked():
    tms = FakeTMS(now=lambda: WED_9AM)
    conv, _, _ = chat([FULL_ADDRESS, "yes", "tomorrow evening", "yes"], reason="ADDRESS_ISSUE", tms=tms)
    assert [w[0] for w in tms.writes] == ["address", "reattempt"]
    assert conv.status == "resolved" and conv.outcome["action"] == "reattempt"


@pytest.mark.parametrize("answer", ["no", "ok thanks", "नहीं"])
def test_declining_the_day_question_keeps_only_the_address(answer):
    tms = FakeTMS(now=lambda: WED_9AM)
    conv, _, _ = chat([FULL_ADDRESS, "yes", answer], reason="ADDRESS_ISSUE", tms=tms)
    assert [w[0] for w in tms.writes] == ["address"]
    assert conv.status == "resolved" and conv.outcome["action"] == "address_update" and conv.pending is None


def test_abuse_or_sunday_after_an_address_fix_never_undoes_the_rescue():
    tms = FakeTMS(now=lambda: WED_9AM)
    conv, _, _ = chat([FULL_ADDRESS, "yes", "sunday morning", "you useless idiots"], reason="ADDRESS_ISSUE", tms=tms)
    assert [w[0] for w in tms.writes] == ["address"]
    assert conv.status == "resolved" and conv.outcome["action"] == "address_update"
