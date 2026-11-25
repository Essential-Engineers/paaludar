"""Call prompts. Fixed templates, not model output; numbers are filled from code.

Kannada and Hindi are first drafts and need review by a native speaker before
any member hears them.
"""

PROMPTS: dict[str, dict[str, str]] = {
    "en": {
        "checkin_ask": "Namaskara {name}. Paaludar calling about the {product} order. "
                       "How many did you finish today? Key the number, then press hash. "
                       "If you cannot work in the coming days, press star.",
        "checkin_reask": "How many did you finish today? Key the number, then press hash.",
        "readback": "You said {n}. Press 1 if correct, 2 to say again.",
        "checkin_saved": "Saved. You have made {total} of {committed}. Thank you.",
        "absent_days": "How many days will you be away? Key the number, then press hash.",
        "absent_reason": "Press 1 for illness, 2 for farm work, 3 for a family event, 4 for anything else.",
        "absent_saved": "Noted, {days} days. Your pieces may be offered to others in the group. Take care.",
        "accept_ask": "Namaskara {name}. Your share of the {product} order is {n} pieces by {day} {month}. "
                      "Press 1 to accept, 2 to take fewer.",
        "fewer_ask": "How many can you make? Key the number, then press hash.",
        "accept_saved": "Saved. You have accepted {n} pieces. Thank you.",
        "offer_ask": "{giver} cannot finish {n} pieces of the {product} order. "
                     "Can you make them? Press 1 for yes, 2 for no.",
        "offer_yes": "Thank you. {n} pieces added to your share.",
        "offer_no": "No problem. Thank you.",
        "bad_input": "Sorry, I did not get that.",
        "goodbye_retry": "We will call you again later. Thank you.",
    },
    "kn": {
        "checkin_ask": "ನಮಸ್ಕಾರ {name}. ಪಾಲುದಾರ್ ಇಂದ ಕರೆ, {product} ಆರ್ಡರ್ ಬಗ್ಗೆ. "
                       "ಇವತ್ತು ಎಷ್ಟು ಮುಗಿಸಿದಿರಿ? ಸಂಖ್ಯೆ ಒತ್ತಿ, ನಂತರ ಹ್ಯಾಶ್ ಒತ್ತಿ. "
                       "ಮುಂದಿನ ದಿನಗಳಲ್ಲಿ ಕೆಲಸ ಮಾಡಲು ಆಗದಿದ್ದರೆ ಸ್ಟಾರ್ ಒತ್ತಿ.",
        "checkin_reask": "ಇವತ್ತು ಎಷ್ಟು ಮುಗಿಸಿದಿರಿ? ಸಂಖ್ಯೆ ಒತ್ತಿ, ನಂತರ ಹ್ಯಾಶ್ ಒತ್ತಿ.",
        "readback": "ನೀವು {n} ಎಂದು ಹೇಳಿದಿರಿ. ಸರಿ ಇದ್ದರೆ 1 ಒತ್ತಿ, ಮತ್ತೆ ಹೇಳಲು 2 ಒತ್ತಿ.",
        "checkin_saved": "ಉಳಿಸಲಾಗಿದೆ. {committed} ರಲ್ಲಿ {total} ಮಾಡಿದ್ದೀರಿ. ಧನ್ಯವಾದಗಳು.",
        "absent_days": "ಎಷ್ಟು ದಿನ ಕೆಲಸ ಮಾಡಲು ಆಗುವುದಿಲ್ಲ? ಸಂಖ್ಯೆ ಒತ್ತಿ, ನಂತರ ಹ್ಯಾಶ್ ಒತ್ತಿ.",
        "absent_reason": "ಅನಾರೋಗ್ಯಕ್ಕೆ 1, ಹೊಲದ ಕೆಲಸಕ್ಕೆ 2, ಕುಟುಂಬದ ಕಾರ್ಯಕ್ರಮಕ್ಕೆ 3, ಬೇರೆ ಕಾರಣಕ್ಕೆ 4 ಒತ್ತಿ.",
        "absent_saved": "{days} ದಿನ ಎಂದು ಬರೆದುಕೊಂಡಿದ್ದೇವೆ. ನಿಮ್ಮ ಕೆಲಸವನ್ನು ಗುಂಪಿನ ಬೇರೆಯವರಿಗೆ ಕೊಡಬಹುದು. ಜಾಗ್ರತೆ ವಹಿಸಿ.",
        "accept_ask": "ನಮಸ್ಕಾರ {name}. {product} ಆರ್ಡರ್‌ನಲ್ಲಿ ನಿಮ್ಮ ಪಾಲು {n}, {day} {month} ಒಳಗೆ. "
                      "ಒಪ್ಪಿದರೆ 1, ಕಡಿಮೆ ಬೇಕಾದರೆ 2 ಒತ್ತಿ.",
        "fewer_ask": "ನೀವು ಎಷ್ಟು ಮಾಡಬಹುದು? ಸಂಖ್ಯೆ ಒತ್ತಿ, ನಂತರ ಹ್ಯಾಶ್ ಒತ್ತಿ.",
        "accept_saved": "ಉಳಿಸಲಾಗಿದೆ. ನೀವು {n} ಒಪ್ಪಿಕೊಂಡಿದ್ದೀರಿ. ಧನ್ಯವಾದಗಳು.",
        "offer_ask": "{giver} ಅವರಿಗೆ {product} ಆರ್ಡರ್‌ನ {n} ಮುಗಿಸಲು ಆಗುತ್ತಿಲ್ಲ. "
                     "ನೀವು ಮಾಡುತ್ತೀರಾ? ಹೌದು ಎಂದರೆ 1, ಇಲ್ಲ ಎಂದರೆ 2 ಒತ್ತಿ.",
        "offer_yes": "ಧನ್ಯವಾದಗಳು. ನಿಮ್ಮ ಪಾಲಿಗೆ {n} ಸೇರಿಸಲಾಗಿದೆ.",
        "offer_no": "ಪರವಾಗಿಲ್ಲ. ಧನ್ಯವಾದಗಳು.",
        "bad_input": "ಕ್ಷಮಿಸಿ, ಅರ್ಥವಾಗಲಿಲ್ಲ.",
        "goodbye_retry": "ನಾವು ಮತ್ತೆ ಕರೆ ಮಾಡುತ್ತೇವೆ. ಧನ್ಯವಾದಗಳು.",
    },
    "hi": {
        "checkin_ask": "नमस्ते {name}. पालुदार से कॉल, {product} ऑर्डर के बारे में. "
                       "आज आपने कितने पूरे किए? नंबर दबाएँ, फिर हैश दबाएँ. "
                       "अगर आने वाले दिनों में काम नहीं कर पाएँगी तो स्टार दबाएँ.",
        "checkin_reask": "आज आपने कितने पूरे किए? नंबर दबाएँ, फिर हैश दबाएँ.",
        "readback": "आपने {n} कहा. सही है तो 1 दबाएँ, फिर से बताने के लिए 2 दबाएँ.",
        "checkin_saved": "सेव हो गया. {committed} में से {total} बन गए हैं. धन्यवाद.",
        "absent_days": "कितने दिन काम नहीं कर पाएँगी? नंबर दबाएँ, फिर हैश दबाएँ.",
        "absent_reason": "बीमारी के लिए 1, खेत के काम के लिए 2, परिवार के कार्यक्रम के लिए 3, किसी और कारण के लिए 4 दबाएँ.",
        "absent_saved": "{days} दिन लिख लिया है. आपका काम समूह में दूसरों को दिया जा सकता है. अपना ध्यान रखें.",
        "accept_ask": "नमस्ते {name}. {product} ऑर्डर में आपका हिस्सा {n} है, {day} {month} तक. "
                      "मंज़ूर है तो 1, कम चाहिए तो 2 दबाएँ.",
        "fewer_ask": "आप कितने बना सकती हैं? नंबर दबाएँ, फिर हैश दबाएँ.",
        "accept_saved": "सेव हो गया. आपने {n} मंज़ूर किए. धन्यवाद.",
        "offer_ask": "{giver} {product} ऑर्डर के {n} पूरे नहीं कर पा रही हैं. "
                     "क्या आप बना सकती हैं? हाँ के लिए 1, ना के लिए 2 दबाएँ.",
        "offer_yes": "धन्यवाद. आपके हिस्से में {n} जोड़ दिए गए.",
        "offer_no": "कोई बात नहीं. धन्यवाद.",
        "bad_input": "माफ़ कीजिए, समझ नहीं आया.",
        "goodbye_retry": "हम आपको बाद में फिर कॉल करेंगे. धन्यवाद.",
    },
}

MONTHS = {
    "en": ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"],
    "kn": ["ಜನವರಿ", "ಫೆಬ್ರವರಿ", "ಮಾರ್ಚ್", "ಏಪ್ರಿಲ್", "ಮೇ", "ಜೂನ್", "ಜುಲೈ",
           "ಆಗಸ್ಟ್", "ಸೆಪ್ಟೆಂಬರ್", "ಅಕ್ಟೋಬರ್", "ನವೆಂಬರ್", "ಡಿಸೆಂಬರ್"],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई",
           "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
}

PRODUCTS = {
    "cloth bag": {"en": "cloth bag", "kn": "ಬಟ್ಟೆ ಚೀಲ", "hi": "कपड़े का थैला"},
}

ABSENCE_REASONS = {"1": "illness", "2": "farm work", "3": "family event", "4": "other"}


def say(lang: str, key: str, **values) -> str:
    table = PROMPTS.get(lang, PROMPTS["en"])
    return table.get(key, PROMPTS["en"][key]).format(**values)


def product_name(product: str, lang: str) -> str:
    return PRODUCTS.get(product, {}).get(lang, product)
