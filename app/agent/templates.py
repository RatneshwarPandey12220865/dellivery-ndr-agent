"""Every message the agent can send, in English, Hinglish, Hindi and Tamil.

The agent only ever sends these fixed templates. No customer-facing text is written by an LLM,
so the bot cannot invent a refund, a discount or a free delivery (brief: "brands are touchy
about promises"). tests/test_templates.py checks every template exists in every language.
"""
from __future__ import annotations

LANGS = ("en", "hinglish", "hi", "ta")

T: dict[str, dict[str, str]] = {
    # ------------------------------------------------------------ openings
    "open_CUSTOMER_NOT_REACHABLE": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({order}). Our courier couldn't reach you today. When should we bring it again? Any day up to {last_day} (no Sundays): morning, afternoon or evening.",
        "hinglish": "Namaste {name}, Dellivery se aapke {brand} order ({order}) ke baare mein message hai. Aaj courier aap tak nahi pahunch paya. Hum dobara kab laayein? {last_day} tak koi bhi din (Sunday nahi): subah, dopahar ya shaam.",
        "hi": "नमस्ते {name}, Dellivery की ओर से आपके {brand} ऑर्डर ({order}) के बारे में संदेश। आज कूरियर आप तक नहीं पहुँच पाया। हम दोबारा कब लाएँ? {last_day} तक कोई भी दिन (रविवार नहीं): सुबह, दोपहर या शाम।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({order}) பற்றி Dellivery-யிலிருந்து செய்தி. இன்று கூரியர் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. மீண்டும் எப்போது கொண்டு வரலாம்? {last_day} வரை எந்த நாளும் (ஞாயிறு தவிர): காலை, மதியம் அல்லது மாலை.",
    },
    "open_ADDRESS_ISSUE": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({order}). Our courier couldn't find your address. Please send your house/flat number and street, a nearby landmark, and your 6-digit pincode.",
        "hinglish": "Namaste {name}, Dellivery se aapke {brand} order ({order}) ke baare mein message hai. Courier ko aapka address nahi mila. Please ghar/flat number aur gali, paas ka landmark, aur 6 digit pincode bhejiye.",
        "hi": "नमस्ते {name}, Dellivery की ओर से आपके {brand} ऑर्डर ({order}) के बारे में संदेश। कूरियर को आपका पता नहीं मिला। कृपया घर/फ़्लैट नंबर और गली, पास का कोई लैंडमार्क, और 6 अंकों का पिनकोड भेजें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({order}) பற்றி Dellivery-யிலிருந்து செய்தி. கூரியரால் உங்கள் முகவரியைக் கண்டுபிடிக்க முடியவில்லை. தயவுசெய்து வீடு/பிளாட் எண் மற்றும் தெரு, அருகிலுள்ள அடையாளம் (landmark), 6 இலக்க பின்கோடு அனுப்புங்கள்.",
    },
    "open_COD_NOT_READY": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({order}). Cash wasn't ready at delivery, no problem. You can pay online instead (we'll send a secure payment link), or pick a new time to pay cash. What would you like?",
        "hinglish": "Namaste {name}, Dellivery se aapke {brand} order ({order}) ke baare mein message hai. Delivery ke time cash ready nahi tha, koi baat nahi. Aap online pay kar sakte hain (hum payment link bhejenge), ya cash ke liye naya time chun sakte hain. Kya karna chahenge?",
        "hi": "नमस्ते {name}, Dellivery की ओर से आपके {brand} ऑर्डर ({order}) के बारे में संदेश। डिलीवरी के समय नकद तैयार नहीं था, कोई बात नहीं। आप ऑनलाइन भुगतान कर सकते हैं (हम भुगतान लिंक भेजेंगे), या नकद के लिए नया समय चुन सकते हैं। आप क्या चाहेंगे?",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({order}) பற்றி Dellivery-யிலிருந்து செய்தி. டெலிவரியின் போது பணம் தயாராக இல்லை, பரவாயில்லை. நீங்கள் ஆன்லைனில் செலுத்தலாம் (பணம் செலுத்தும் லிங்க் அனுப்புவோம்), அல்லது பணம் செலுத்த புதிய நேரம் தேர்வு செய்யலாம். எது வேண்டும்?",
    },
    "open_CUSTOMER_REFUSED": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({order}). The delivery was marked as refused. If that was a mistake, tell us a day and time and we'll bring it again.",
        "hinglish": "Namaste {name}, Dellivery se aapke {brand} order ({order}) ke baare mein message hai. Delivery refused mark hui hai. Agar galti se hua, toh din aur time bataiye, hum dobara le aayenge.",
        "hi": "नमस्ते {name}, Dellivery की ओर से आपके {brand} ऑर्डर ({order}) के बारे में संदेश। डिलीवरी अस्वीकार दर्ज हुई है। अगर यह गलती से हुआ, तो दिन और समय बताइए, हम दोबारा ले आएँगे।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({order}) பற்றி Dellivery-யிலிருந்து செய்தி. டெலிவரி மறுக்கப்பட்டதாகப் பதிவாகியுள்ளது. தவறுதலாக நடந்திருந்தால், நாள் மற்றும் நேரம் சொல்லுங்கள், மீண்டும் கொண்டு வருகிறோம்.",
    },
    "open_FUTURE_DELIVERY_REQUESTED": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({order}). You asked for a later delivery. Which day and time suit you? Any day up to {last_day} (no Sundays): morning, afternoon or evening.",
        "hinglish": "Namaste {name}, Dellivery se aapke {brand} order ({order}) ke baare mein message hai. Aapne baad mein delivery maangi thi. Kaun sa din aur time theek rahega? {last_day} tak koi bhi din (Sunday nahi): subah, dopahar ya shaam.",
        "hi": "नमस्ते {name}, Dellivery की ओर से आपके {brand} ऑर्डर ({order}) के बारे में संदेश। आपने बाद में डिलीवरी माँगी थी। कौन सा दिन और समय ठीक रहेगा? {last_day} तक कोई भी दिन (रविवार नहीं): सुबह, दोपहर या शाम।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({order}) பற்றி Dellivery-யிலிருந்து செய்தி. பின்னர் டெலிவரி செய்யக் கேட்டிருந்தீர்கள். எந்த நாள், எந்த நேரம் வசதி? {last_day} வரை எந்த நாளும் (ஞாயிறு தவிர): காலை, மதியம் அல்லது மாலை.",
    },
    "footer": {
        "en": "Reply STOP to stop these messages.",
        "hinglish": "Messages band karne ke liye STOP likhiye.",
        "hi": "संदेश बंद करने के लिए STOP लिखें।",
        "ta": "செய்திகளை நிறுத்த STOP என்று அனுப்புங்கள்.",
    },
    "order_cod": {
        "en": "{item}, ₹{amount} cash on delivery",
        "hinglish": "{item}, ₹{amount} COD",
        "hi": "{item}, ₹{amount} कैश ऑन डिलीवरी",
        "ta": "{item}, ₹{amount} கேஷ் ஆன் டெலிவரி",
    },
    "order_prepaid": {"en": "{item}", "hinglish": "{item}", "hi": "{item}", "ta": "{item}"},
    # ------------------------------------------------------------ re-attempt
    "ask_day": {
        "en": "Which day? Any day up to {last_day}, except Sunday.",
        "hinglish": "Kaun sa din? {last_day} tak koi bhi din, Sunday chhodkar.",
        "hi": "कौन सा दिन? {last_day} तक कोई भी दिन, रविवार छोड़कर।",
        "ta": "எந்த நாள்? {last_day} வரை எந்த நாளும், ஞாயிறு தவிர.",
    },
    "ask_slot": {
        "en": "What time on {date}: morning, afternoon or evening?",
        "hinglish": "{date} ko kis time: subah, dopahar ya shaam?",
        "hi": "{date} को किस समय: सुबह, दोपहर या शाम?",
        "ta": "{date} அன்று எந்த நேரம்: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_day_slot": {
        "en": "Which day and time? Any day up to {last_day} except Sunday: morning, afternoon or evening.",
        "hinglish": "Kaun sa din aur time? {last_day} tak koi bhi din (Sunday nahi): subah, dopahar ya shaam.",
        "hi": "कौन सा दिन और समय? {last_day} तक कोई भी दिन (रविवार नहीं): सुबह, दोपहर या शाम।",
        "ta": "எந்த நாள், எந்த நேரம்? {last_day} வரை எந்த நாளும் (ஞாயிறு தவிர): காலை, மதியம் அல்லது மாலை.",
    },
    "bad_sunday": {
        "en": "Sorry, we don't deliver on Sundays. Please pick another day up to {last_day}.",
        "hinglish": "Sorry, Sunday ko delivery nahi hoti. {last_day} tak koi aur din chuniye.",
        "hi": "माफ़ कीजिए, रविवार को डिलीवरी नहीं होती। {last_day} तक कोई और दिन चुनें।",
        "ta": "மன்னிக்கவும், ஞாயிற்றுக்கிழமை டெலிவரி இல்லை. {last_day} வரை வேறு ஒரு நாளைத் தேர்வு செய்யுங்கள்.",
    },
    "bad_window": {
        "en": "Sorry, we can only deliver again up to {last_day}. Please pick a day from {first_day} to {last_day} (no Sundays).",
        "hinglish": "Sorry, hum sirf {last_day} tak dobara delivery kar sakte hain. {first_day} se {last_day} ke beech koi din chuniye (Sunday nahi).",
        "hi": "माफ़ कीजिए, हम केवल {last_day} तक दोबारा डिलीवरी कर सकते हैं। {first_day} से {last_day} के बीच कोई दिन चुनें (रविवार नहीं)।",
        "ta": "மன்னிக்கவும், {last_day} வரை மட்டுமே மீண்டும் டெலிவரி செய்ய முடியும். {first_day} முதல் {last_day} வரை ஒரு நாளைத் தேர்வு செய்யுங்கள் (ஞாயிறு தவிர).",
    },
    "bad_slot": {
        "en": "We deliver in three slots: morning, afternoon or evening. Which one suits you?",
        "hinglish": "Delivery teen time pe hoti hai: subah, dopahar ya shaam. Kaunsa theek rahega?",
        "hi": "डिलीवरी तीन समय पर होती है: सुबह, दोपहर या शाम। कौन सा ठीक रहेगा?",
        "ta": "டெலிவரி மூன்று நேரங்களில் நடக்கும்: காலை, மதியம் அல்லது மாலை. எது வசதி?",
    },
    "slot_passed": {
        "en": "Sorry, the {slot} slot today is already over. Please pick a later slot or another day.",
        "hinglish": "Sorry, aaj ka {slot} ka time nikal gaya. Baad ka time ya koi aur din chuniye.",
        "hi": "माफ़ कीजिए, आज का {slot} का समय निकल गया। बाद का समय या कोई और दिन चुनें।",
        "ta": "மன்னிக்கவும், இன்றைய {slot} நேரம் முடிந்துவிட்டது. பிந்தைய நேரம் அல்லது வேறு நாளைத் தேர்வு செய்யுங்கள்.",
    },
    "confirm_reattempt": {
        "en": "Just to confirm: we'll deliver on {date}, {slot}. Is that correct?",
        "hinglish": "Confirm kar dijiye: hum {date}, {slot} delivery karenge. Sahi hai?",
        "hi": "कृपया पुष्टि करें: हम {date}, {slot} डिलीवरी करेंगे। क्या यह सही है?",
        "ta": "உறுதி செய்யுங்கள்: {date}, {slot} டெலிவரி செய்வோம். சரியா?",
    },
    "done_reattempt": {
        "en": "Done! Your delivery is scheduled for {date}, {slot}. The courier will have it on their next run.",
        "hinglish": "Ho gaya! Aapki delivery {date}, {slot} ke liye schedule hai. Courier agle round mein le aayega.",
        "hi": "हो गया! आपकी डिलीवरी {date}, {slot} के लिए तय है। कूरियर अगले राउंड में ले आएगा।",
        "ta": "முடிந்தது! உங்கள் டெலிவரி {date}, {slot} நேரத்திற்கு திட்டமிடப்பட்டுள்ளது. கூரியர் அடுத்த முறை கொண்டு வருவார்.",
    },
    # ------------------------------------------------------------ address
    "ask_address": {
        "en": "Please send your full address: house/flat number and street, a nearby landmark, and the 6-digit pincode.",
        "hinglish": "Please poora address bhejiye: ghar/flat number aur gali, paas ka landmark, aur 6 digit pincode.",
        "hi": "कृपया पूरा पता भेजें: घर/फ़्लैट नंबर और गली, पास का लैंडमार्क, और 6 अंकों का पिनकोड।",
        "ta": "தயவுசெய்து முழு முகவரியை அனுப்புங்கள்: வீடு/பிளாட் எண் மற்றும் தெரு, அருகிலுள்ள அடையாளம், 6 இலக்க பின்கோடு.",
    },
    "ask_house": {
        "en": "Please include your house or flat number with the street.",
        "hinglish": "Please gali ke saath ghar ya flat number bhi likhiye.",
        "hi": "कृपया गली के साथ घर या फ़्लैट नंबर भी लिखें।",
        "ta": "தெருவுடன் வீடு அல்லது பிளாட் எண்ணையும் சேர்த்து அனுப்புங்கள்.",
    },
    "ask_landmark": {
        "en": "Thanks. Please also share a nearby landmark (like a shop, school or temple).",
        "hinglish": "Shukriya. Paas ka koi landmark bhi bataiye (jaise dukaan, school ya mandir).",
        "hi": "धन्यवाद। पास का कोई लैंडमार्क भी बताइए (जैसे दुकान, स्कूल या मंदिर)।",
        "ta": "நன்றி. அருகிலுள்ள ஒரு அடையாளத்தையும் சொல்லுங்கள் (கடை, பள்ளி அல்லது கோயில் போல).",
    },
    "ask_pincode": {
        "en": "Please share your 6-digit pincode.",
        "hinglish": "Please apna 6 digit pincode bhejiye.",
        "hi": "कृपया अपना 6 अंकों का पिनकोड भेजें।",
        "ta": "உங்கள் 6 இலக்க பின்கோடை அனுப்புங்கள்.",
    },
    "bad_pincode": {
        "en": "The pincode {pincode} doesn't look right: it should have 6 digits. Could you check and send it again?",
        "hinglish": "Pincode {pincode} sahi nahi lag raha, isme 6 digit hone chahiye. Ek baar check karke dobara bhejiye.",
        "hi": "पिनकोड {pincode} सही नहीं लग रहा, इसमें 6 अंक होने चाहिए। कृपया जाँचकर दोबारा भेजें।",
        "ta": "பின்கோடு {pincode} சரியாகத் தெரியவில்லை, அதில் 6 இலக்கங்கள் இருக்க வேண்டும். சரிபார்த்து மீண்டும் அனுப்புங்கள்.",
    },
    "pincode_unserviceable": {
        "en": "Sorry, we don't deliver to pincode {pincode}. Could you check it and send it again?",
        "hinglish": "Sorry, pincode {pincode} par hum delivery nahi karte. Ek baar check karke dobara bhejiye.",
        "hi": "माफ़ कीजिए, पिनकोड {pincode} पर हम डिलीवरी नहीं करते। कृपया जाँचकर दोबारा भेजें।",
        "ta": "மன்னிக்கவும், பின்கோடு {pincode}-க்கு நாங்கள் டெலிவரி செய்வதில்லை. சரிபார்த்து மீண்டும் அனுப்புங்கள்.",
    },
    "confirm_address": {
        "en": "Just to confirm the new address: {line1}, near {landmark}, pincode {pincode}. Is that correct?",
        "hinglish": "Naya address confirm kar dijiye: {line1}, {landmark} ke paas, pincode {pincode}. Sahi hai?",
        "hi": "कृपया नए पते की पुष्टि करें: {line1}, {landmark} के पास, पिनकोड {pincode}। क्या यह सही है?",
        "ta": "புதிய முகவரியை உறுதி செய்யுங்கள்: {line1}, {landmark} அருகில், பின்கோடு {pincode}. சரியா?",
    },
    "done_address": {
        "en": "Done! Your address is updated and the courier will use it on the next attempt.",
        "hinglish": "Ho gaya! Aapka address update ho gaya hai, courier agli baar isi address par aayega.",
        "hi": "हो गया! आपका पता अपडेट हो गया है, कूरियर अगली बार इसी पते पर आएगा।",
        "ta": "முடிந்தது! உங்கள் முகவரி புதுப்பிக்கப்பட்டது, அடுத்த முறை கூரியர் இந்த முகவரிக்கு வருவார்.",
    },
    "address_only": {
        "en": "No problem. Your new address is saved, and the courier will use it on the next attempt.",
        "hinglish": "Koi baat nahi. Aapka naya address save hai, courier agli baar isi par aayega.",
        "hi": "कोई बात नहीं। आपका नया पता सेव है, कूरियर अगली बार इसी पर आएगा।",
        "ta": "பரவாயில்லை. உங்கள் புதிய முகவரி சேமிக்கப்பட்டது, அடுத்த முறை கூரியர் இந்த முகவரிக்கு வருவார்.",
    },
    # ------------------------------------------------------------ prepaid
    "confirm_prepaid": {
        "en": "Just to confirm: we'll switch this order to online payment and send you a payment link. Is that correct?",
        "hinglish": "Confirm kar dijiye: hum is order ko online payment par switch karke aapko payment link bhejenge. Sahi hai?",
        "hi": "कृपया पुष्टि करें: हम इस ऑर्डर को ऑनलाइन भुगतान पर बदलकर आपको भुगतान लिंक भेजेंगे। क्या यह सही है?",
        "ta": "உறுதி செய்யுங்கள்: இந்த ஆர்டரை ஆன்லைன் பணம் செலுத்துதலுக்கு மாற்றி, உங்களுக்கு லிங்க் அனுப்புவோம். சரியா?",
    },
    "done_prepaid": {
        "en": "Done! This order is now prepaid. You'll get the payment link shortly{link}. Once it's paid, the courier will deliver without cash.",
        "hinglish": "Ho gaya! Ab yeh order prepaid hai. Payment link jaldi aa jayega{link}. Payment ke baad courier bina cash ke delivery karega.",
        "hi": "हो गया! अब यह ऑर्डर प्रीपेड है। भुगतान लिंक जल्द ही आएगा{link}। भुगतान के बाद कूरियर बिना नकद के डिलीवरी करेगा।",
        "ta": "முடிந்தது! இந்த ஆர்டர் இப்போது ப்ரீபெய்ட். பணம் செலுத்தும் லிங்க் விரைவில் வரும்{link}. பணம் செலுத்திய பின் கூரியர் பணமின்றி டெலிவரி செய்வார்.",
    },
    # ------------------------------------------------------------ return to origin
    "confirm_rto": {
        "en": "Sorry about this. Should we cancel this delivery and return the order to {brand}? (If someone at home ordered it, we can deliver it again instead.)",
        "hinglish": "Takleef ke liye sorry. Kya hum yeh delivery cancel karke order {brand} ko wapas bhej dein? (Agar ghar mein kisi aur ne order kiya tha, toh hum dobara deliver kar sakte hain.)",
        "hi": "असुविधा के लिए खेद है। क्या हम यह डिलीवरी रद्द करके ऑर्डर {brand} को वापस भेज दें? (अगर घर में किसी और ने ऑर्डर किया था, तो हम दोबारा डिलीवरी कर सकते हैं।)",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இந்த டெலிவரியை ரத்து செய்து ஆர்டரை {brand}-க்குத் திருப்பி அனுப்பலாமா? (வீட்டில் வேறு யாராவது ஆர்டர் செய்திருந்தால், மீண்டும் டெலிவரி செய்யலாம்.)",
    },
    "done_rto": {
        "en": "Okay, we've cancelled the delivery and the order will go back to {brand}. Sorry for the trouble.",
        "hinglish": "Theek hai, delivery cancel kar di hai aur order {brand} ko wapas jayega. Takleef ke liye sorry.",
        "hi": "ठीक है, डिलीवरी रद्द कर दी गई है और ऑर्डर {brand} को वापस जाएगा। असुविधा के लिए खेद है।",
        "ta": "சரி, டெலிவரி ரத்து செய்யப்பட்டது, ஆர்டர் {brand}-க்குத் திருப்பி அனுப்பப்படும். சிரமத்திற்கு மன்னிக்கவும்.",
    },
    # ------------------------------------------------------------ edge cases
    "no_promise": {
        "en": "Sorry, I'm not able to offer any discount or refund. I can arrange another delivery at a time that suits you, or return the order. Which would you prefer?",
        "hinglish": "Sorry, main koi discount ya refund nahi de sakta. Main aapke time par dobara delivery karwa sakta hoon, ya order wapas bhej sakta hoon. Aap kya chahenge?",
        "hi": "माफ़ कीजिए, मैं कोई छूट या रिफंड नहीं दे सकता। मैं आपके समय पर दोबारा डिलीवरी करवा सकता हूँ, या ऑर्डर वापस भेज सकता हूँ। आप क्या चाहेंगे?",
        "ta": "மன்னிக்கவும், தள்ளுபடி அல்லது பணத்தைத் திருப்பித் தர என்னால் முடியாது. உங்களுக்கு வசதியான நேரத்தில் மீண்டும் டெலிவரி செய்யலாம், அல்லது ஆர்டரைத் திருப்பி அனுப்பலாம். எது வேண்டும்?",
    },
    "redirect": {
        "en": "Sorry, I can only help with your {brand} delivery here. {question}",
        "hinglish": "Sorry, main yahan sirf aapki {brand} delivery mein madad kar sakta hoon. {question}",
        "hi": "माफ़ कीजिए, मैं यहाँ केवल आपकी {brand} डिलीवरी में मदद कर सकता हूँ। {question}",
        "ta": "மன்னிக்கவும், இங்கே உங்கள் {brand} டெலிவரிக்கு மட்டுமே உதவ முடியும். {question}",
    },
    # Brands that do not allow switching to prepaid (config/brands.json).
    "open_COD_NOT_READY_cash": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({order}). Cash wasn't ready at delivery, no problem. When should we bring it again? Any day up to {last_day} (no Sundays): morning, afternoon or evening.",
        "hinglish": "Namaste {name}, Dellivery se aapke {brand} order ({order}) ke baare mein message hai. Delivery ke time cash ready nahi tha, koi baat nahi. Hum dobara kab laayein? {last_day} tak koi bhi din (Sunday nahi): subah, dopahar ya shaam.",
        "hi": "नमस्ते {name}, Dellivery की ओर से आपके {brand} ऑर्डर ({order}) के बारे में संदेश। डिलीवरी के समय नकद तैयार नहीं था, कोई बात नहीं। हम दोबारा कब लाएँ? {last_day} तक कोई भी दिन (रविवार नहीं): सुबह, दोपहर या शाम।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({order}) பற்றி Dellivery-யிலிருந்து செய்தி. டெலிவரியின் போது பணம் தயாராக இல்லை, பரவாயில்லை. மீண்டும் எப்போது கொண்டு வரலாம்? {last_day} வரை எந்த நாளும் (ஞாயிறு தவிர): காலை, மதியம் அல்லது மாலை.",
    },
    "prepaid_not_allowed": {
        "en": "Sorry, online payment isn't available for this {brand} order. We can bring it again so you can pay cash. {question}",
        "hinglish": "Sorry, is {brand} order ke liye online payment available nahi hai. Hum dobara la sakte hain, aap cash de dijiyega. {question}",
        "hi": "माफ़ कीजिए, इस {brand} ऑर्डर के लिए ऑनलाइन भुगतान उपलब्ध नहीं है। हम दोबारा ला सकते हैं, आप नकद दे दीजिए। {question}",
        "ta": "மன்னிக்கவும், இந்த {brand} ஆர்டருக்கு ஆன்லைன் பணம் செலுத்தும் வசதி இல்லை. மீண்டும் கொண்டு வருகிறோம், பணமாகச் செலுத்தலாம். {question}",
    },
    "cod_question": {
        "en": "Would you like to pay online (we'll send a payment link), or pick a new day and time to pay cash?",
        "hinglish": "Aap online pay karna chahenge (hum payment link bhejenge), ya cash ke liye naya din aur time chunenge?",
        "hi": "क्या आप ऑनलाइन भुगतान करना चाहेंगे (हम भुगतान लिंक भेजेंगे), या नकद के लिए नया दिन और समय चुनेंगे?",
        "ta": "ஆன்லைனில் செலுத்த விரும்புகிறீர்களா (லிங்க் அனுப்புவோம்), அல்லது பணம் செலுத்த புதிய நாள், நேரம் தேர்வு செய்கிறீர்களா?",
    },
    "close_abuse": {
        "en": "Sorry for the trouble. I'll stop here. If you need help with this delivery, reply here anytime and our support team will pick it up.",
        "hinglish": "Takleef ke liye sorry. Main yahin rokta hoon. Is delivery ke liye madad chahiye toh kabhi bhi yahan likhiye, hamari support team dekh legi.",
        "hi": "असुविधा के लिए खेद है। मैं यहीं रुकता हूँ। इस डिलीवरी के लिए मदद चाहिए तो कभी भी यहाँ लिखें, हमारी सहायता टीम देख लेगी।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இத்துடன் நிறுத்துகிறேன். இந்த டெலிவரிக்கு உதவி வேண்டுமானால் எப்போது வேண்டுமானாலும் இங்கே எழுதுங்கள், எங்கள் உதவிக் குழு பார்த்துக்கொள்ளும்.",
    },
    "opt_out_done": {
        "en": "You're unsubscribed. We won't message you again.",
        "hinglish": "Aapko unsubscribe kar diya gaya hai. Ab aapko hamari taraf se message nahi aayega.",
        "hi": "आपको अनसब्सक्राइब कर दिया गया है। अब आपको हमारी ओर से कोई संदेश नहीं आएगा।",
        "ta": "நீங்கள் விலக்கப்பட்டீர்கள். இனி எங்களிடமிருந்து செய்திகள் வராது.",
    },
    "reminder": {
        "en": "Hi {name}, a quick reminder about your {brand} order. {question} If we don't hear back, our team will contact you.",
        "hinglish": "Namaste {name}, aapke {brand} order ke baare mein ek reminder. {question} Jawab na milne par hamari team aapse sampark karegi.",
        "hi": "नमस्ते {name}, आपके {brand} ऑर्डर के बारे में याद दिला रहे हैं। {question} जवाब न मिलने पर हमारी टीम आपसे संपर्क करेगी।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் பற்றி ஒரு நினைவூட்டல். {question} பதில் இல்லையென்றால், எங்கள் குழு உங்களைத் தொடர்பு கொள்ளும்.",
    },
    "what_to_change": {
        "en": "No problem. {question}",
        "hinglish": "Koi baat nahi. {question}",
        "hi": "कोई बात नहीं। {question}",
        "ta": "பரவாயில்லை. {question}",
    },
    "write_failed": {
        "en": "Thanks, I've noted that. Our system is slow right now, so our team will confirm it with you shortly.",
        "hinglish": "Shukriya, maine note kar liya hai. Hamara system abhi slow hai, hamari team jaldi confirm karegi.",
        "hi": "धन्यवाद, मैंने नोट कर लिया है। हमारा सिस्टम अभी धीमा है, हमारी टीम जल्द ही पुष्टि करेगी।",
        "ta": "நன்றி, குறித்துக்கொண்டேன். எங்கள் அமைப்பு இப்போது மெதுவாக உள்ளது, எங்கள் குழு விரைவில் உறுதி செய்யும்.",
    },
    "already_done": {
        "en": "This is already taken care of. If you need to change anything, our support team will reply here.",
        "hinglish": "Yeh kaam ho chuka hai. Kuch badalna ho toh hamari support team yahan jawab degi.",
        "hi": "यह काम हो चुका है। कुछ बदलना हो तो हमारी सहायता टीम यहाँ जवाब देगी।",
        "ta": "இது ஏற்கனவே முடிந்தது. ஏதாவது மாற்ற வேண்டுமென்றால், எங்கள் உதவிக் குழு இங்கே பதில் சொல்லும்.",
    },
    "handoff": {
        "en": "Thanks. I'm passing this to our support team, and they'll reply here shortly.",
        "hinglish": "Shukriya. Main yeh hamari support team ko de raha hoon, woh jaldi yahan jawab denge.",
        "hi": "धन्यवाद। मैं इसे हमारी सहायता टीम को दे रहा हूँ, वे जल्द ही यहाँ जवाब देंगे।",
        "ta": "நன்றி. இதை எங்கள் உதவிக் குழுவிடம் அனுப்புகிறேன், அவர்கள் விரைவில் இங்கே பதில் சொல்வார்கள்.",
    },
}


def render(key: str, lang: str, **values) -> str:
    lang = lang if lang in LANGS else "en"
    return T[key][lang].format(**values)
