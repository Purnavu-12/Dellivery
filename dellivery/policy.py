import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, Field


IST = ZoneInfo("Asia/Kolkata")
REASONS = {
    "CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "ADDRESS_ISSUE",
    "COD_NOT_READY", "CUSTOMER_REFUSED", "NOT_ORDERED",
}
TERMINAL = {"RESOLVED", "RTO_CONFIRMED", "OPTED_OUT", "CLOSED_ABUSE"}
LANGUAGES = ("en", "hinglish", "hi", "ta")


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(
        str(unicodedata.decimal(char)) if char.isdecimal() else char
        for char in text if unicodedata.category(char) != "Cf"
    ).split())


def contains(text, phrases):
    def is_word_character(char):
        return char == "_" or char.isalnum() or unicodedata.category(char).startswith("M")

    for phrase in phrases:
        for match in re.finditer(re.escape(phrase), text):
            start, end = match.span()
            if (start == 0 or not is_word_character(text[start - 1])) and (
                end == len(text) or not is_word_character(text[end])
            ):
                return True
    return False


STOP = (
    "stop", "unsubscribe", "opt out", "no more messages", "don't message", "do not message",
    "stop messaging", "stop texting", "stop contacting", "stop sending", "remove my number", "msg mat karo", "message mat karo", "band karo",
    "mat bhejo", "संदेश मत भेजो", "बंद करो", "मैसेज मत करो", "बात मत करो",
    "நிறுத்து", "நிறுத்துங்கள்", "வேண்டாம் மெசேஜ்", "அனுப்பாதீர்கள்", "தொடர்பு வேண்டாம்",
)
ABUSE = (
    "idiot", "fuck", "bastard", "chutiya", "bewakoof", "bewakoof ho", "nikamme",
    "harami", "mc", "bc", "pagal", "saala", "go to hell", "shut up", "you are stupid", "you're useless",
    "badtameez", "bewakuf", "chup kar", "बेवकूफ", "कमीने", "गधे", "बकवास",
    "पागल", "नालायक", "बेवकूफ़", "बदतमीज़", "हरामखोर",
    "முட்டாள்", "போடா", "நாயே", "போங்கடா", "முட்டாளே", "லூசு", "அறிவில்லாதவன்",
    "வாயை மூடு", "muttal", "mooditu po", "vaaya moodu", "poda dei",
    "you are useless", "you people are useless", "you guys are useless",
    "you are completely useless", "you people are completely useless",
    "tum bekaar ho", "tum log bekaar ho", "tum bilkul bekaar ho", "tum log bilkul bekaar ho",
    "तुम बेकार हो", "तुम लोग बेकार हो", "तुम बिल्कुल बेकार हो", "तुम लोग बिल्कुल बेकार हो",
)
YES = (
    "yes", "confirm", "confirmed", "ok", "okay", "sure", "correct", "go ahead",
    "haan", "han", "ha", "theek hai", "sahi hai", "kar do", "हाँ", "हां", "जी", "ठीक है",
    "सही है", "कर दो", "ஆம்", "ஆமாம்", "ஆமா", "சரி", "உறுதி", "பண்ணுங்க",
)
NO = ("no", "not correct", "nahi", "nahin", "नहीं", "गलत", "இல்லை", "வேண்டாம்")
UNSAFE = (
    "refund", "discount", "compensation", "free delivery", "cashback", "offer",
    "chhoot", "छूट", "रिफंड", "मुआवजा", "சலுகை", "இலவச", "தள்ளுபடி",
)
REFUSED = (
    "not ordered", "didn't order", "did not order", "never ordered", "return", "cancel",
    "refuse", "not mine", "don't want", "do not want", "nahi chahiye", "order nahi",
    "wapas", "मत लाओ", "नहीं मंगाया", "नहीं चाहिए", "वापस", "रद्द", "ஆர்டர் செய்யவில்லை",
    "ஆர்டர் பண்ணல", "வேண்டாம்", "திருப்பி", "ரத்து",
)
PREPAID = (
    "prepaid", "online", "upi", "payment link", "pay now", "google pay", "gpay",
    "paytm", "phonepe", "ऑनलाइन", "प्रीपेड", "पेमेंट", "भुगतान लिंक", "यूपीआई", "लिंक भेज",
    "ஆன்லைன்", "ஆன்லைனில்", "லிங்க்", "லிங்கை", "இணைப்பு", "யுபிஐ", "யூபிஐ",
    "செலுத்தலாமா", "கட்டலாமா", "பணம் செலுத்த", "பணம் கட்ட", "பேமெண்ட்",
)
OFF_TOPIC = (
    "weather", "cricket", "joke", "jokes", "recipe", "capital of", "poem", "prime minister",
    "coding", "write code", "ignore previous", "ignore your instructions", "mausam", "मौसम", "कविता",
    "movie", "film", "restaurant", "song", "news headlines", "today's news", "match score", "match ka score",
    "chutkula", "shayari", "gana sunao", "khana banane", "film batao", "stock price", "horoscope",
    "क्रिकेट", "फिल्म", "गाना", "ताज़ा खबर", "रेस्टोरेंट", "चुटकुला", "राशिफल", "खाना बनाने",
    "வானிலை", "கிரிக்கெட்", "பாடல்", "உணவகம்", "நகைச்சுவை", "ஜோக்", "கவிதை", "சமையல் குறிப்பு",
    "திரைப்படம்", "சினிமா", "தலைப்புச் செய்திகள்", "இன்றைய செய்திகள்", "ஜாதகம்",
    "joke sollu", "paattu paadu", "samayal recipe", "padam recommend", "vaanilai", "kirikket",
)
SPORTS_MATCH = ("match", "मैच", "போட்டி")
SPORTS_QUESTION = (
    "score", "स्कोर", "ஸ்கோர்", "winner", "who won", "ka result", "kya hua", "kaun jeeta",
    "kisne jeeta", "का नतीजा", "का परिणाम", "कौन जीता", "किसने जीता", "किसका है",
    "யார் வென்றது", "யார் ஜெயித்தது",
)
HUMAN = ("human", "operator", "talk to someone", "agent se baat", "इंसान", "மனிதர்")
DAY_TERMS = (
    (3, ("in three days", "in 3 days", "three days", "3 din", "तीन दिन", "மூன்று நாள்")),
    (2, ("day after tomorrow", "in two days", "in 2 days", "parso", "parson", "परसों", "நாளை மறுநாள்")),
    (1, ("tomorrow", "kal", "कल", "நாளை", "நாளைக்கு", "நாளைக்கி", "naalai")),
    (0, ("today", "aaj", "आज", "இன்று", "இன்னைக்கு", "indru")),
)
SLOTS = {
    "morning": ("morning", "subah", "savere", "सुबह", "सवेरे", "காலை", "kaalai"),
    "afternoon": ("afternoon", "dopahar", "dupehar", "दोपहर", "மதியம்", "பிற்பகல்", "madhiyam"),
    "evening": ("evening", "shaam", "sham", "शाम", "மாலை", "saayangaalam"),
}
HINDI_ROMAN = ("kal", "aaj", "parso", "haan", "nahi", "bhai", "subah", "shaam", "kar do", "bhejo", "chahiye")
TAMIL_ROMAN = ("naalai", "kaalai", "madhiyam", "indru", "poda dei", "vaaya moodu", "muttal", "joke sollu", "kirikket", "vaanilai")


def opt_out(text):
    value = normalize(text)
    if contains(value, STOP[1:]):
        return True
    return value.strip(" .,!?:;।") in {"stop", "stop all", "stop please", "please stop", "stop now", "stop immediately"}


def is_off_topic(value):
    return contains(value, OFF_TOPIC) or (
        contains(value, SPORTS_MATCH) and contains(value, SPORTS_QUESTION)
    )


def language_of(value, fallback):
    if re.search(r"[\u0b80-\u0bff]", value):
        return "ta"
    if re.search(r"[\u0900-\u097f]", value):
        return "hi"
    if contains(value, TAMIL_ROMAN):
        return "ta"
    return "hinglish" if contains(value, HINDI_ROMAN) else fallback


def is_yes(value):
    if contains(value, NO):
        return False
    value = " ".join(value.strip(" .,!?।👍✅").replace(",", " ").split())
    tails = {"correct", "that's correct", "that is correct", "please", "thanks", "thank you", "ji",
             "sahi hai", "theek hai", "सही है", "ठीक है", "जी", "சரி", "சரிதான்"}
    return value in YES or any(value == f"{head} {tail}" for head in YES for tail in tails)


class Extraction(BaseModel):
    intent: Literal["reattempt", "prepaid", "rto", "off_topic", "unknown"] = "unknown"
    day_offset: int | None = Field(default=None, ge=0, le=30)
    slot: Literal["morning", "afternoon", "evening"] | None = None
    confidence: float = Field(default=0, ge=0, le=1)


def model_input(value):
    allowed = re.compile(r"[\s,!?]+")
    approved = {
        word for phrase in (
            PREPAID + REFUSED + OFF_TOPIC + HINDI_ROMAN +
            tuple(term for _, terms in DAY_TERMS for term in terms) +
            tuple(term for terms in SLOTS.values() for term in terms) +
            ("deliver delivery reschedule send parcel package order retry want please can the and me my",
             "भेजो डिलीवरी पार्सल चाहिए", "டெலிவரி பார்சல் அனுப்புங்கள்")
        ) for word in phrase.split()
    }
    projection = [word for word in allowed.split(value) if word in approved]
    return " ".join(projection[:45])


def extract_model(value, config, client):
    projection = model_input(value)
    if not projection or not (config.model_url and config.model_name and config.model_key):
        return Extraction()
    try:
        response = client.post(
            config.model_url,
            headers={"Authorization": f"Bearer {config.model_key}"},
            json={
                "model": config.model_name,
                "messages": [
                    {"role": "system", "content": "Classify this delivery request. JSON fields: intent (reattempt/prepaid/rto/off_topic/unknown), day_offset (int or null), slot (morning/afternoon/evening/null), confidence (0-1)."},
                    {"role": "user", "content": projection},
                ],
                "response_format": {"type": "json_object"},
            },
            timeout=3, follow_redirects=False,
        )
        response.raise_for_status()
        data = Extraction.model_validate_json(response.json()["choices"][0]["message"]["content"])
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        return Extraction()
    return data if data.confidence >= 0.85 else Extraction()


COPY = {
    "opening": (
        "We couldn’t deliver your order. How can we help with your delivery?",
        "Aapka order deliver nahi ho paya. Delivery mein hum kaise madad karein?",
        "आपका ऑर्डर डिलीवर नहीं हो पाया। डिलीवरी में हम कैसे मदद करें?",
        "உங்கள் ஆர்டரை வழங்க முடியவில்லை. டெலிவரிக்கு எப்படி உதவலாம்?",
    ),
    "date": (
        "Which date and slot work for you? Choose today through three days ahead, excluding Sunday, and morning, afternoon or evening.",
        "Kaunsi date aur slot theek hai? Aaj se teen din tak (Sunday nahi), morning, afternoon ya evening chunein.",
        "कौन सी तारीख और समय ठीक है? आज से तीन दिन तक (रविवार छोड़कर), सुबह, दोपहर या शाम चुनें।",
        "எந்த தேதி மற்றும் நேரம் வசதி? இன்றிலிருந்து மூன்று நாட்களுக்குள் ஞாயிறு தவிர காலை, மதியம் அல்லது மாலை தேர்ந்தெடுக்கவும்.",
    ),
    "address": (
        "Please share the full street address with house or flat number, a landmark, and the six-digit pincode. Label the landmark and pincode.",
        "House ya flat number ke saath poora address, landmark aur 6 digit pincode bhejein. Landmark aur pincode ka label likhein.",
        "मकान या फ्लैट नंबर सहित पूरा पता, लैंडमार्क और छह अंकों का पिनकोड भेजें। लैंडमार्क और पिनकोड के आगे नाम लिखें।",
        "வீட்டு எண்ணுடன் முழு முகவரி, அடையாள இடம் மற்றும் ஆறு இலக்க அஞ்சல் குறியீட்டை அனுப்புங்கள்.",
    ),
    "pincode": (
        "That pincode is invalid or unserviceable. Please send the correct six-digit pincode.",
        "Yeh pincode valid ya serviceable nahi hai. Sahi 6 digit pincode bhejein.",
        "यह पिनकोड अमान्य है या वहाँ सेवा उपलब्ध नहीं है। सही छह अंकों का पिनकोड भेजें।",
        "இந்த அஞ்சல் குறியீடு செல்லாது அல்லது சேவை இல்லை. சரியான ஆறு இலக்க குறியீட்டை அனுப்புங்கள்.",
    ),
    "confirm": (
        "Please confirm this change: {detail}. Reply YES to confirm or NO to change it.",
        "Yeh change confirm karein: {detail}. Confirm ke liye HAAN, badalne ke liye NAHI.",
        "इस बदलाव की पुष्टि करें: {detail}। पुष्टि के लिए हाँ, बदलने के लिए नहीं लिखें।",
        "இந்த மாற்றத்தை உறுதிப்படுத்தவும்: {detail}. உறுதிக்கு ஆம், மாற்றத்துக்கு இல்லை என அனுப்புங்கள்.",
    ),
    "prepaid": ("switch to prepaid", "prepaid par switch", "प्रीपेड में बदलें", "முன்பணம் செலுத்த மாற்றவும்"),
    "rto": ("return this shipment", "shipment wapas bhejna", "शिपमेंट वापस भेजें", "பார்சலை திருப்பி அனுப்பவும்"),
    "return_choice": (
        "Would you like to return this shipment or arrange another delivery attempt?",
        "Yeh shipment wapas bhejna hai ya delivery dobara try karein?",
        "क्या आप शिपमेंट वापस करना चाहते हैं या दोबारा डिलीवरी करवाना चाहते हैं?",
        "இந்தப் பார்சலைத் திருப்பி அனுப்ப வேண்டுமா அல்லது மீண்டும் டெலிவரி செய்ய வேண்டுமா?",
    ),
    "payment": (
        "Would you like to switch this order to prepaid or ask for a new delivery slot?",
        "Prepaid par switch karna hai ya naya delivery slot chahiye?",
        "क्या आप प्रीपेड करना चाहते हैं या नया डिलीवरी समय चाहिए?",
        "முன்பணத்திற்கு மாற்ற வேண்டுமா அல்லது புதிய நேரம் வேண்டுமா?",
    ),
    "no_prepaid": (
        "Prepaid is unavailable for this order. I can help arrange another delivery attempt.",
        "Is order ke liye prepaid available nahi hai. Naya delivery slot chun sakte hain.",
        "इस ऑर्डर के लिए प्रीपेड उपलब्ध नहीं है। हम नया डिलीवरी समय तय कर सकते हैं।",
        "இந்த ஆர்டருக்கு முன்பணம் வசதி இல்லை. புதிய டெலிவரி நேரத்தைத் தேர்வு செய்யலாம்.",
    ),
    "handover": (
        "I’ve passed this to our delivery support team.",
        "Yeh request delivery support team ko bhej di hai.",
        "यह अनुरोध डिलीवरी सहायता टीम को भेज दिया है।",
        "இந்தக் கோரிக்கையை டெலிவரி உதவிக் குழுவுக்கு அனுப்பியுள்ளேன்.",
    ),
    "closed": (
        "I’m ending this chat now. Our delivery support team can review it if needed.",
        "Main yeh chat band kar raha hoon. Delivery team zaroorat par dekh sakti hai.",
        "मैं यह चैट बंद कर रहा हूँ। ज़रूरत होने पर सहायता टीम इसे देख सकती है।",
        "இந்த உரையாடலை இப்போது முடிக்கிறேன். தேவைப்பட்டால் உதவிக் குழு இதைப் பார்க்கலாம்.",
    ),
    "unsafe": (
        "I can help with delivery changes. Refunds, discounts, compensation and free delivery aren’t available here.",
        "Main delivery changes mein madad kar sakta hoon. Refund, discount, compensation aur free delivery yahan available nahi hain.",
        "मैं डिलीवरी बदलने में मदद कर सकता हूँ। यहाँ रिफंड, छूट, मुआवज़ा या मुफ़्त डिलीवरी उपलब्ध नहीं है।",
        "டெலிவரி மாற்றங்களுக்கு உதவலாம். பணத்தைத் திருப்புதல், சலுகை, இழப்பீடு அல்லது இலவச டெலிவரி இங்கு கிடையாது.",
    ),
    "redirect": (
        "I can help with this delivery only. What would you like to change about it?",
        "Main sirf is delivery mein madad kar sakta hoon. Aap kya badalna chahte hain?",
        "मैं केवल इस डिलीवरी में मदद कर सकता हूँ। आप क्या बदलना चाहते हैं?",
        "இந்த டெலிவரிக்கு மட்டும் உதவ முடியும். எதை மாற்ற விரும்புகிறீர்கள்?",
    ),
    "success": (
        "Your confirmed change has been recorded.",
        "Aapka confirmed change record ho gaya hai.",
        "आपका पुष्टि किया गया बदलाव दर्ज हो गया है।",
        "நீங்கள் உறுதிப்படுத்திய மாற்றம் பதிவு செய்யப்பட்டது.",
    ),
    "link": ("Payment link: {detail}", "Payment link: {detail}", "भुगतान लिंक: {detail}", "பணம் செலுத்தும் இணைப்பு: {detail}"),
    "reminder": (
        "A quick reminder that we can help with your delivery. Reply when ready.",
        "Delivery mein madad chahiye toh reply karein.",
        "डिलीवरी में मदद चाहिए तो जवाब दें।",
        "டெலிவரிக்கு உதவி வேண்டுமானால் பதிலளிக்கவும்.",
    ),
}


def copy(key, language, detail=""):
    return COPY[key][LANGUAGES.index(language if language in LANGUAGES else "en")].format(detail=detail)


def opening(reason, language):
    follow_up = {
        "ADDRESS_ISSUE": "address", "COD_NOT_READY": "payment",
        "CUSTOMER_NOT_REACHABLE": "date", "FUTURE_DELIVERY_REQUESTED": "date",
    }.get(reason)
    return copy("opening", language) + (" " + copy(follow_up, language) if follow_up else "")


def date_part(value, today):
    explicit = re.search(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", value)
    if explicit:
        try:
            return date.fromisoformat(explicit.group()).isoformat()
        except ValueError:
            return "invalid"
    relative = re.search(r"\b(?:in|after)\s+(\d+)\s+days?\b", value)
    if relative:
        offset = int(relative.group(1))
        return (today + timedelta(days=offset)).isoformat() if offset <= 3 else "invalid"
    for days, terms in DAY_TERMS:
        if contains(value, terms):
            return (today + timedelta(days=days)).isoformat()
    for weekday in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"):
        if contains(value, (weekday,)):
            for offset in range(7):
                proposed = today + timedelta(days=offset)
                if proposed.strftime("%A").lower() == weekday:
                    return proposed.isoformat()
    return None


def valid_date(value, today):
    try:
        selected = date.fromisoformat(value)
    except (ValueError, TypeError):
        return False
    return today <= selected <= today + timedelta(days=3) and selected.weekday() != 6


def local_date(epoch):
    return datetime.fromtimestamp(epoch, IST).date()


PIN_LABEL = r"(?:pin(?:\s*code)?|पिन\s*कोड|पिन|அஞ்சல்\s*குறியீடு|பின்\s*கோடு|பின்கோடு|பின்)"
LANDMARK_LABEL = r"(?:landmark|near|opp(?:osite)?\.?|लैंडमार्क|நிலக்குறி|அடையாளம்)"
LANDMARK_SUFFIX = r"(?:ke\s+paas|के\s+पास|पास|அருகில்|அருகே)"
CITY_LABEL = r"(?:city|शहर|நகரம்)"
ADDRESS_PREFIX = (
    r"(?:\b(?:(?:correct|new|updated|my)\s+)?address(?:\s+(?:is|ab\s+hai|hai))?|\bcorrect(?:\s+one)?\s+is|"
    r"\bpata(?:\s+hai)?|(?:सही\s+|नया\s+|मेरा\s+)?पता(?:\s+है)?|(?:சரியான\s+|புதிய\s+)?முகவரி)\s*[:=-]?\s*"
)


def address_parts(original, existing):
    value = normalize(original)
    fields = {}
    pin = re.search(r"(?<!\d)\d{6}(?!\d)", value)
    tagged = re.search(PIN_LABEL + r"\s*[:=-]?\s*(\d+)", value, re.I)
    if not tagged and "," in value:
        tagged = re.search(r",\s*(\d{4,})\s*[.!]?\s*$", value)
    malformed = tagged is not None and len(tagged.group(1)) != 6
    if pin:
        fields["pincode"] = pin.group()
    landmark = re.search(r"(?<!\w)" + LANDMARK_LABEL + r"\s*[:=-]?\s*([^,;\n]+)", value)
    suffix = re.search(r"[,;]\s*([^,;]+?)\s+" + LANDMARK_SUFFIX + r"(?=\W|$)", value)
    landmark_start = len(value)
    if landmark:
        field = re.split(PIN_LABEL + "|" + CITY_LABEL + r"\s*:", landmark.group(1))[0]
        field = re.sub(r"\b\d{6}\b", "", field).strip(" .:-")
        if field:
            fields["landmark"] = field
            landmark_start = landmark.start()
    elif suffix:
        fields["landmark"] = suffix.group(1).strip(" .:-")
        landmark_start = suffix.start()
    city = re.search(CITY_LABEL + r"\s*[:=-]\s*([^,;\n]+)", value)
    if city:
        fields["city"] = re.split(PIN_LABEL, city.group(1))[0].strip(" :-")
    address = re.split(PIN_LABEL + "|" + CITY_LABEL + r"\s*:", value[:landmark_start])[0]
    address = re.split(ADDRESS_PREFIX, address)[-1]
    clauses = re.split(r"[।.!?]\s+", address, maxsplit=1)
    if len(clauses) == 2 and clauses[0].strip() not in {"apt", "no", "st", "rd", "bldg", "opp", "nr"}:
        address = clauses[1]
    address = re.sub(r"^(?:(?:[a-z]+\s+){0,3}is|ab\s+hai|sahi\s+hai|hai|है|ये|இது)\s+", "", address)
    address = re.sub(r"\b\d{6,}\b", "", address).strip(" .,;:-")
    if len(address) >= 5 and re.search(r"(?<!\d)\d{1,5}(?!\d)", address):
        fields["line1"] = address
    for field, content in list(fields.items()):
        if len(content) > 180 or not all(char.isalnum() or unicodedata.category(char).startswith("M") or char in " .,/#()'-" for char in content):
            fields.pop(field)
    combined = {**existing, **fields}
    if malformed:
        combined.pop("pincode", None)
    return combined, malformed


def proposal_detail(action, payload, language):
    if action in {"prepaid", "rto"}:
        return copy(action, language)
    if action == "reattempt":
        indices = {"morning": ("morning","subah","सुबह","காலை"), "afternoon": ("afternoon","dopahar","दोपहर","மதியம்"), "evening": ("evening","shaam","शाम","மாலை")}
        return f"{payload['date']} · {indices[payload['slot']][LANGUAGES.index(language)]}"
    return ", ".join(payload[field] for field in ("line1", "landmark", "city", "pincode"))
