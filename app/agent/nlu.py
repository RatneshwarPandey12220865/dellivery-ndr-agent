"""Rule-based understanding of customer messages in English, Hinglish, Hindi and Tamil.

`analyze(text)` returns Signals: what the customer is asking for, plus any date, slot or
address details. The conversation engine decides what to do with them.

Why rules first: they are free, instant, predictable and testable, and they never send
customer text anywhere. The LLM is only a fallback for messages these rules cannot read.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# ---------------------------------------------------------------- text helpers

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
TAMIL = re.compile(r"[\u0B80-\u0BFF]")
LATIN_WORD = re.compile(r"[a-z]+")


def norm(text: str) -> str:
    """Lowercase, unify Unicode forms, drop Hindi nukta, chandrabindu -> anusvara, squash spaces."""
    t = unicodedata.normalize("NFD", text or "")
    t = t.replace("\u093c", "")  # nukta: फ़ -> फ
    t = unicodedata.normalize("NFC", t)
    t = t.replace("\u0901", "\u0902")  # हाँ -> हां
    t = t.replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", t).strip().lower()


def _rx(*patterns: str) -> re.Pattern:
    """Compile patterns (normalised the same way as messages) into one regex."""
    return re.compile("|".join(f"(?:{norm(p)})" for p in patterns))


def hi_word(word: str) -> str:
    """A Devanagari word that is not part of a longer word (so कल does not match inside निकल)."""
    return rf"(?<![\u0900-\u097F]){word}(?![\u0900-\u097F])"


def ta_word(word: str) -> str:
    """A Tamil word at a word start (Tamil adds suffixes, e.g. நாளைக்கு, so only the start is fixed)."""
    return rf"(?<![\u0B80-\u0BFF]){word}"


# ---------------------------------------------------------------- language

HINGLISH_WORDS = set(
    """hai hain nahi nahin tha thi kal parso parson haan han haa chahiye karo kar kya kyun kaun
    bhej bhejo bhejna ghar ka ke ki ko mein pe se theek thik sahi bhaiya galat aaj batao accha acha
    bekaar bakwas pagal lunga loonga karta karti hoon hu sakta sakti wapas jao band maine mujhe
    dimaag khao baar ab phir pehle subah shaam sham dopahar raat jaldi abhi paas aap tum hum
    nai matlab bilkul ji wala wali dena dedo kijiye do toh""".split()
)
# Words that are also common English: they only count together with a real Hinglish word.
_WEAK_HINGLISH = {"do", "ko", "pe", "ab", "hu", "ji", "toh"}
# Short replies that carry no language signal: they keep the conversation's current language.
_NEUTRAL_WORDS = {"ok", "okay", "k", "stop", "pin", "pincode", "yes", "yeah", "yep", "yup", "y", "no", "nope",
                  "correct", "right", "sure", "fine", "done", "confirm", "confirmed", "thanks", "thank", "you",
                  "thx", "please", "pls", "plz", "sir", "madam", "its", "it", "is", "that", "s", "perfect", "great"}


def detect_language(text: str) -> str | None:
    """'ta', 'hi', 'hinglish', 'en', or None when the message gives no clue (e.g. 'STOP', '411021')."""
    if TAMIL.search(text):
        return "ta"
    if DEVANAGARI.search(text):
        return "hi"
    words = LATIN_WORD.findall(norm(text))
    if not words or all(w in _NEUTRAL_WORDS for w in words):
        return None  # "STOP", "ok", "Yes, correct": no reason to switch the conversation's language
    strong = [w for w in words if w in HINGLISH_WORDS and w not in _WEAK_HINGLISH]
    if strong:
        return "hinglish"
    return "en"


# ---------------------------------------------------------------- intent patterns

OPT_OUT = _rx(
    r"^\W*stop\W*$",
    r"^\W*stop\W+(please|pls|now|it|messages?|msgs?)\W*$",
    r"\bstop (messag|send|text|contact|call|spam)\w*",
    r"\bunsubscribe\b",
    r"\bopt[ -]?out\b",
    r"\b(don'?t|do not|never) (message|msg|text|contact|whatsapp) me\b",
    r"\b(message|msg|msgs|messages|bhejna|sms)( bhejna)? band (karo|kro|krdo|kar do|kardo|kariye|kijiye)\b",
    r"\b(message|msg|msgs|messages) (mat|nahi|na) (bhejo|bhejna|karo|kro)\b",
    r"मैसेज (मत|बंद)",
    r"संदेश (मत|बंद)",
    r"स्टॉप",
    ta_word("நிறுத்து"),
    r"(மெசேஜ்|செய்தி)\w* அனுப்ப வேண்டாம்",
    r"ஸ்டாப்",
)

ABUSE = _rx(
    r"\b(idiot|idiots|stupid|useless|nonsense|rubbish|bastard|moron|fool|fools|dumb)\b",
    r"\b(go to hell|shut up|worst company|f+u+c+k\w*|wtf|bloody)\b",
    r"\b(bekaar|bekar|bakwas|bakwaas|pagal|chutiya|chutiye|gadha|gadhe|ullu|kamina|kamine|harami|saala|saale|bc|mc)\b",
    r"\bdimaa?g mat kha",
    hi_word("बेकार"), hi_word("बकवास"), hi_word("पागल"), r"परेशान मत कर", hi_word("बेवकूफ"), hi_word("कमीना"),
    r"பயனற்ற", r"தொல்லை", r"தொந்தரவு பண்ணாத", r"வேலைக்கு ஆகாத", r"உபயோகமில்லாத",
    ta_word("முட்டாள்"), ta_word("லூசு"), ta_word("போடா"),
)

PROMISE_REQUEST = _rx(
    r"\bdiscount\w*\b", r"\brefund\w*\b", r"\bcashback\b", r"\b\d+\s?% ?(off|discount)\b",
    r"\bfree (delivery|shipping)\b", r"\bfor free\b", r"\bcompensat\w*\b",
    r"\b(chhoot|chhut|chut)\b", r"\b(paisa|paise) wapas\b",
    r"छूट", r"रिफंड", r"डिस्काउंट", r"पैसे वापस",
    r"தள்ளுபடி", r"ரீஃபண்ட்", r"ரிஃபண்ட்", r"ரீபண்ட்", r"பணம் திரும்ப", r"டிஸ்கவுண்ட்", r"டிஸ்கௌண்ட்",
    r"கேஷ்பேக்", r"कैशबैक",
)

RTO = _rx(
    r"\bnever ordered\b", r"\b(didn'?t|did not|have not|haven'?t|not) order(ed)?\b",
    r"\b(don'?t|do not|dont|no longer) (want|need)\b", r"\bnot (needed|required|interested)\b",
    r"\breturn (it|this|the order|the parcel)\b", r"\bsend it back\b", r"\bcancel\w*\b",
    r"\border (hi )?(nahi|nahin) (kiya|kia)\b", r"\b(nahi|nahin) chahiye\b", r"\bchahiye (hi )?(nahi|nahin)\b",
    r"\b(wapas|wapis|vapas|vapis) (le jao|le jaao|bhej do|kar do|karo|kardo|lelo|le lo)\b",
    r"ऑर्डर नहीं किया", r"आर्डर नहीं किया", r"नहीं चाहिए", r"वापस ले जा", r"वापस भेज", r"रद्द",
    r"ஆர்டர் செய்யவில்லை", r"ஆர்டர் பண்ணல", r"ஆர்டர் பண்ணவே இல்ல", r"ஆர்டர் பண்ணவில்லை",
    ta_word("வேண்டாம்"), r"திருப்பி அனுப்ப", r"ரத்து", r"கேன்சல்",
)

PREPAID = _rx(
    r"\bonline\b", r"\bupi\b", r"\bpayment link\b", r"\blink bhej\w*\b",
    r"\bpay now\b", r"\bprepaid\b", r"\b(gpay|google pay|phonepe|paytm|card)\b", r"\bpay by\b",
    r"ऑनलाइन", r"यूपीआई", r"लिंक",
    # Tamil stems without the final virama, because suffixes replace it (ஆன்லைன் -> ஆன்லைனில்).
    r"ஆன்லைன", r"யுபிஐ", r"லிங்க",
)

WANT_DELIVERY = _rx(
    r"\b(i )?(still )?want it\b", r"\bdeliver\w*\b", r"\bcome\b", r"\bbring\b", r"\bsend (it|again)\b",
    r"\bworks\b", r"\b(haan|ha) chahiye\b", r"(?<!nahi )(?<!nahin )\bchahiye\b(?! (hi )?nahi)",
    r"\baa jao\b", r"\ble aao\b", r"\bbhej do\b", r"\btheek hai\b",
    r"(?<!नहीं )चाहिए", r"आ जाइए", r"आ जाओ", r"भेज दीजिए", r"भेज दो", r"ले आइए",
    r"வேண்டும்", r"வாருங்கள்", r"அனுப்புங்கள்", r"கொண்டு வா",
)

OFF_TOPIC = _rx(
    r"\b(cricket|match|score|weather|movie|film|joke|recommend|suggest)\b", r"\b(accha|acha|good|best) phone\b",
    r"मैच", r"क्रिकेट", r"மேட்ச்", r"கிரிக்கெட்",
)

YES = _rx(
    r"\b(yes|yeah|yep|yup|ya|correct|right|ok|okay|sure|confirm|confirmed|fine|done|perfect|y)\b",
    r"\b(haan|han|haa|ha|ji|sahi|theek|thik|bilkul)\b",
    hi_word("हां"), hi_word("हा"), hi_word("जी"), r"सही", r"ठीक",
    ta_word("ஆம்"), ta_word("ஆமா"), ta_word("சரி"),
    "👍", "✅",
)

NO = _rx(
    r"\b(no|nope|nah|wrong|incorrect|not)\b", r"\b(nahi|nahin|nai|galat|mat)\b",
    r"नहीं", r"गलत",
    r"இல்லை", r"தவறு", ta_word("வேண்டாம்"),
)

# ---------------------------------------------------------------- when (day + slot)

DAY_WORDS = [  # checked in this order, so longer phrases win
    (2, _rx(r"\bday after tomorrow\b", r"\bday after\b", r"\bparso+n?\b", r"\bparsun\b",
            hi_word("परसों"), hi_word("परसो"), r"நாளை மறுநாள்", ta_word("மறுநாள்"))),
    (3, _rx(r"\bnarso+n?\b", hi_word("नरसों"))),
    (1, _rx(r"\btomorrow\b", r"\btmrw?\b", r"\btmr\b", r"\bkal\b", hi_word("कल"), ta_word("நாளை"))),
    (0, _rx(r"\btoday\b", r"\btonight\b", r"\baaj\b", hi_word("आज"), ta_word("இன்று"), ta_word("இன்னைக்கு"))),
]

WEEKDAY_WORDS = [
    (0, _rx(r"\bmonday\b", r"\bsomvar\b", r"\bsomwar\b", "सोमवार", ta_word("திங்கள்"))),
    (1, _rx(r"\btuesday\b", r"\bmangalvar\b", r"\bmangalwar\b", "मंगलवार", ta_word("செவ்வாய்"))),
    (2, _rx(r"\bwednesday\b", r"\bbudhvar\b", r"\bbudhwar\b", "बुधवार", ta_word("புதன்"))),
    (3, _rx(r"\bthursday\b", r"\bthurs\b", r"\bguruvar\b", r"\bguruwar\b", r"\bveervar\b", "गुरुवार", "बृहस्पतिवार", ta_word("வியாழன்"))),
    (4, _rx(r"\bfriday\b", r"\bshukravar\b", r"\bshukrawar\b", "शुक्रवार", ta_word("வெள்ளி"))),
    (5, _rx(r"\bsaturday\b", r"\bshanivar\b", r"\bshaniwar\b", "शनिवार", ta_word("சனி"))),
    (6, _rx(r"\bsunday\b", r"\bravivar\b", r"\braviwar\b", r"\bitwar\b", r"\bitvaar\b", "रविवार", "इतवार", ta_word("ஞாயிறு"))),
]

SLOT_WORDS = [
    ("morning", _rx(r"\bmorning\b", r"\bsubah\b", r"\bsubha\b", r"\bsavere\b", r"\bsavera\b", "सुबह", "सवेरे", ta_word("காலை"))),
    ("afternoon", _rx(r"\bafternoon\b", r"\bnoon\b", r"\bafter lunch\b", r"\bdopahar\b", r"\bdopehar\b", r"\bdupahar\b",
                      "दोपहर", ta_word("மதியம்"))),
    ("evening", _rx(r"\bevening\b", r"\btonight\b", r"\bshaam\b", r"\bsham\b", "शाम", ta_word("மாலை"), ta_word("சாயங்காலம்"))),
]
NIGHT = _rx(r"\bnight\b", r"\braat\b", hi_word("रात"), ta_word("இரவு"))
TOO_FAR = _rx(r"\bnext (week|month)\b", r"\bafter a week\b", r"\bagle (hafte|mahine)\b", r"\bek hafte\b",
              r"अगले (हफ्ते|सप्ताह|महीने)", r"அடுத்த (வாரம்|மாதம்)")
CLOCK = re.compile(r"\b(\d{1,2})(?::\d{2})?\s*(am|pm|baje)\b")
DAY_OF_MONTH = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(?:of\s+)?(?:jan|january|feb|february|dec|december)\b"
    r"|\b(?:jan|january|feb|february|dec|december)\s+(\d{1,2})(?:st|nd|rd|th)?\b"
    r"|\b(\d{1,2})(?:st|nd|rd|th)\b"
)


@dataclass
class When:
    day_offset: int | None = None  # 0 today, 1 tomorrow, ...
    weekday: int | None = None  # 0 Monday ... 6 Sunday
    day_of_month: int | None = None
    slot: str | None = None
    night: bool = False  # asked for a slot we do not offer
    too_far: bool = False  # "next week": beyond the 3-day window

    @property
    def has_day(self) -> bool:
        return (self.day_offset is not None or self.weekday is not None or self.day_of_month is not None
                or self.too_far)

    @property
    def any(self) -> bool:
        return self.has_day or self.slot is not None or self.night


def _slot_from_clock(hour: int, suffix: str) -> str | None:
    if suffix == "pm" and hour < 12:
        hour += 12
    elif suffix == "baje" and 1 <= hour <= 7:
        hour += 12  # "5 baje" means 5 pm in a delivery context
    if 7 <= hour < 12:
        return "morning"
    if 12 <= hour < 16:
        return "afternoon"
    if 16 <= hour < 21:
        return "evening"
    return None


def parse_when(t: str) -> When:
    """t must already be norm()-alised."""
    w = When()
    for offset, rx in DAY_WORDS:
        if rx.search(t):
            w.day_offset = offset
            break
    if w.day_offset is None:
        for wd, rx in WEEKDAY_WORDS:
            if rx.search(t):
                w.weekday = wd
                break
    if not w.has_day:
        m = DAY_OF_MONTH.search(t)
        if m:
            w.day_of_month = int(next(g for g in m.groups() if g))
    if not w.has_day and TOO_FAR.search(t):
        w.too_far = True
    for slot, rx in SLOT_WORDS:
        if rx.search(t):
            w.slot = slot
            break
    if w.slot is None:
        m = CLOCK.search(t)
        if m:
            w.slot = _slot_from_clock(int(m.group(1)), m.group(2))
            w.night = w.slot is None
        elif NIGHT.search(t):
            w.night = True
    return w


# ---------------------------------------------------------------- address

PIN_CANDIDATE = re.compile(r"(?<!\d)(\d{5,7})(?!\d)")
PIN_LABEL = _rx(r"\bpin ?code\b", r"\bpin\b", "पिनकोड", "पिन कोड", "पिन", "பின்கோடு", "பின் கோடு")
LANDMARK_BEFORE = re.compile(  # "near X", "landmark X", "opposite X"
    r"\b(?:near|landmark|opposite|opp\.?|behind|next to|beside|close to)\b[:\-\s]+([^,.\n।]+)", re.IGNORECASE
)
LANDMARK_AFTER = re.compile(  # "X ke paas", "X के पास", "X அருகில்", "X landmark"
    r"([^,.\n।:]+?)\s+(?:landmark\b|ke paas|ke pass|ke samne|ke saamne|ke nazdeek|ke najdeek|ke peeche|ke bagal|"
    r"के पास|के सामने|के नज़दीक|के नजदीक|के पीछे|के बगल|"
    r"அருகில்|அருகே|பக்கத்தில்|பக்கத்துல|பக்கம்|கிட்ட|எதிரில்|எதிரே|எதிர்ல|பின்னால்)",
    re.IGNORECASE,
)
LANDMARK_NOISE = re.compile(r"^(?:landmark|near|the landmark is)\s*[:\-]?\s*|\s+(?:landmark|ke paas|wala|hai)$",
                            re.IGNORECASE)
# Where the address itself starts: a house/flat/plot word followed by a number, or a token with a
# digit ("B-17", "302", "4B", "12/3"). Everything before it is chatter ("it's", "Should be", "अरे पता गलत है").
HOUSE_KEYWORD = re.compile(
    r"\b(?:flat|house|h\.?\s?no|plot|door|apt|apartment|block|shop|room|building|bldg|wing|qtr|quarter)\b\.?\s*"
    r"(?:no\.?|number)?\s*[:#\-]?\s*[A-Za-z]?-?\d", re.IGNORECASE)
DIGIT_TOKEN = re.compile(r"(?<![\w-])[A-Za-z]{0,2}-?\d+(?:[A-Za-z]|st|nd|rd|th)?(?:/\d+)?(?!\w)")
ADDRESS_HINT = _rx(
    r"\baddress\b", r"\bpata\b", r"\bflat\b", r"\bhouse\b", r"\bplot\b", r"\bfloor\b", r"\bsector\b",
    r"\bstreet\b", r"\blane\b", r"\bcolony\b", r"\bnagar\b", r"\blandmark\b", r"\bnear\b", r"\bke paas\b",
    r"\bghar ka number\b", r"पता", r"के पास", r"मकान", r"முகவரி", r"அருகில்", r"வீடு",
)
INTRO_PHRASES = re.compile(
    r"^(?:it is|it's|its|full address|new address|correct address|my address is|address is|address|"
    r"the address is|pata hai|naya address|sahi address)\s*[:\-]?\s*",
    re.IGNORECASE,
)


@dataclass
class AddressParts:
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None  # whatever digits they sent; may be the wrong length

    @property
    def any(self) -> bool:
        return bool(self.line1 or self.landmark or self.pincode)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip(" ,.-:।")


def parse_address(raw: str) -> AddressParts:
    """Pull house/street, landmark and pincode out of free text. Works on the original text so
    the customer's capitalisation is kept in what we write to the TMS."""
    text = raw.strip()
    parts = AddressParts()

    pins = PIN_CANDIDATE.findall(text)
    if pins:
        parts.pincode = pins[-1]
        # Drop the pincode and its label ("pincode 560038", "पिनकोड 110016").
        text = re.sub(rf"(?:pin ?code|pin|पिनकोड|पिन कोड|पिन|பின்கோடு|பின் கோடு)?\s*[:\-]?\s*{pins[-1]}", "", text,
                      flags=re.IGNORECASE)

    cut = len(text)
    m = LANDMARK_BEFORE.search(text)
    if m:
        parts.landmark = _clean(LANDMARK_NOISE.sub("", m.group(1).strip()))
        cut = m.start()
    else:
        m = LANDMARK_AFTER.search(text)
        if m:
            # The landmark is the last comma-separated chunk before "ke paas" / "landmark".
            chunk = m.group(1).split(",")[-1]
            parts.landmark = _clean(LANDMARK_NOISE.sub("", chunk.strip()))
            cut = m.start() + m.group(1).rfind(chunk)
    if parts.landmark == "":
        parts.landmark = None

    before = text[:cut]
    starts = [mm.start() for mm in (HOUSE_KEYWORD.search(before), DIGIT_TOKEN.search(before)) if mm]
    if starts:
        candidate = _clean(INTRO_PHRASES.sub("", before[min(starts):].strip()))
        if re.search(r"\d", candidate):  # a usable address line has a house/flat/plot number
            parts.line1 = candidate
    return parts


# ---------------------------------------------------------------- analysis


@dataclass
class Signals:
    text: str
    lang: str | None = None
    opt_out: bool = False
    abuse: bool = False
    promise_request: bool = False
    rto: bool = False
    rto_reason: str = ""
    prepaid: bool = False
    want_delivery: bool = False
    off_topic: bool = False
    yes: bool = False
    no: bool = False
    when: When = field(default_factory=When)
    address: AddressParts = field(default_factory=AddressParts)
    address_like: bool = False


NOT_ORDERED = _rx(r"never ordered", r"(didn'?t|did not|have not|haven'?t|not) order", r"order (hi )?(nahi|nahin) (kiya|kia)",
                  "ऑर्डर नहीं किया", "आर्डर नहीं किया", "ஆர்டர் செய்யவில்லை", "ஆர்டர் பண்ணல", "ஆர்டர் பண்ணவே இல்ல",
                  "ஆர்டர் பண்ணவில்லை")


def analyze(text: str) -> Signals:
    t = norm(text)
    s = Signals(text=text, lang=detect_language(text))
    s.opt_out = bool(OPT_OUT.search(t))
    s.abuse = bool(ABUSE.search(t))
    s.promise_request = bool(PROMISE_REQUEST.search(t))
    s.rto = bool(RTO.search(t))
    if s.rto:
        s.rto_reason = "Customer says they did not order it" if NOT_ORDERED.search(t) else "Customer no longer wants it"
    s.prepaid = bool(PREPAID.search(t))
    s.off_topic = bool(OFF_TOPIC.search(t))
    s.when = parse_when(t)
    s.address = parse_address(text)
    s.address_like = bool(ADDRESS_HINT.search(t)) or bool(PIN_CANDIDATE.search(text))
    s.want_delivery = bool(WANT_DELIVERY.search(t)) and not s.rto
    s.no = bool(NO.search(t))
    s.yes = bool(YES.search(t)) and not s.no
    return s
