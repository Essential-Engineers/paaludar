"""Call prompts. Fixed templates, not model output; numbers are filled from code.

Kannada and Hindi are first drafts and need review by a native speaker before
any member hears them.
"""

PROMPTS: dict[str, dict[str, str]] = {
    # Speech first: the keypad is offered only after a miss (the *_hint keys). A *_reask key is the
    # shorter question repeated after a miss.
    "en": {
        "checkin_ask": "Namaste {name}! This is Paaludar calling. How is the {product} work going? "
                       "How many did you finish today? If you need days off, just tell me.",
        "checkin_reask": "How many did you finish today? Just say the number, like fifteen.",
        "hint_number": "Or key the number on your phone, then press hash.",
        "too_many": "Your share has only {left} left.",
        "readback": "Okay, {n}. Is that right?",
        "readback_high": "{n}? That is a lot more than usual. Is that right?",
        "confirm_reask": "{n}, is that right? Just say yes or no.",
        "hint_yesno": "Press 1 if it is right, 2 if not.",
        "checkin_saved": "Great, noted! You have made {total} of {committed}. Thank you, take care.",
        "checkin_saved_zero": "No problem, noted. You have made {total} of {committed}. Talk tomorrow.",
        "absent_days": "All right. For how many days will you be away?",
        "absent_days_reask": "How many days? Just say the number.",
        "absent_reason": "What is the reason? Illness, farm work, a family event, or something else?",
        "hint_reason": "Press 1 for illness, 2 for farm work, 3 for a family event, 4 for anything else.",
        "absent_saved": "Okay, {days} days, noted. If needed, your pieces will go to others in the group. Take care.",
        "accept_ask": "Namaste {name}! This is Paaludar calling. Your share of the {product} order is {n} pieces, "
                      "by {day} {month}. Can you make that many?",
        "accept_reask": "Can you make {n}? Say yes, or say no to take fewer.",
        "hint_accept": "Press 1 to accept, 2 to take fewer.",
        "fewer_ask": "No problem. How many can you make?",
        "fewer_reask": "How many can you make? Just say the number.",
        "fewer_limit": "Your share is {n}, so tell me a smaller number.",
        "accept_saved": "Great, {n} pieces are in your name. Thank you!",
        "offer_ask": "Namaste {name}, this is Paaludar. {giver} cannot finish {n} pieces of the {product} order. "
                     "Could you make them?",
        "offer_reask": "Could you make {n} more? Just say yes or no.",
        "offer_yes": "Thank you so much! {n} pieces added to your share.",
        "offer_no": "No problem, thank you.",
        "bad_input": "Sorry, I did not catch that.",
        "bad_input_2": "Sorry, I still did not get it.",
        "no_input": "Hello, can you hear me?",
        "goodbye_retry": "It seems we cannot talk right now. I will call again in a little while. Thank you.",
    },
    "kn": {
        "checkin_ask": "ನಮಸ್ಕಾರ {name} ಅವರೇ! ನಾನು ಪಾಲುದಾರ್ ಇಂದ ಮಾತಾಡ್ತಿದ್ದೀನಿ. {product} ಕೆಲಸ ಹೇಗೆ ನಡೀತಿದೆ? "
                       "ಇವತ್ತು ಎಷ್ಟು ಆಯ್ತು, ಹೇಳಿ. ರಜೆ ಬೇಕಿದ್ದರೆ ಅದನ್ನೂ ಹೇಳಿ.",
        "checkin_reask": "ಇವತ್ತು ಎಷ್ಟು ಆಯ್ತು? ಸಂಖ್ಯೆ ಹೇಳಿ, ಉದಾಹರಣೆಗೆ ಹದಿನೈದು.",
        "hint_number": "ಅಥವಾ ಫೋನ್‌ನಲ್ಲಿ ಸಂಖ್ಯೆ ಒತ್ತಿ, ನಂತರ ಹ್ಯಾಶ್ ಒತ್ತಿ.",
        "too_many": "ನಿಮ್ಮ ಪಾಲಿನಲ್ಲಿ ಇನ್ನು {left} ಮಾತ್ರ ಉಳಿದಿದೆ.",
        "readback": "ಸರಿ, {n}. ಹೌದಾ?",
        "readback_high": "{n}? ಇದು ಸಾಮಾನ್ಯಕ್ಕಿಂತ ತುಂಬಾ ಜಾಸ್ತಿ. ಸರಿನಾ?",
        "confirm_reask": "{n}, ಸರಿನಾ? ಹೌದು ಅಥವಾ ಇಲ್ಲ ಅಂತ ಹೇಳಿ.",
        "hint_yesno": "ಸರಿ ಇದ್ದರೆ 1, ಇಲ್ಲದಿದ್ದರೆ 2 ಒತ್ತಿ.",
        "checkin_saved": "ಚೆನ್ನಾಗಿದೆ, ಬರೆದುಕೊಂಡೆ! {committed} ರಲ್ಲಿ {total} ಆಗಿದೆ. ಧನ್ಯವಾದಗಳು.",
        "checkin_saved_zero": "ಪರವಾಗಿಲ್ಲ, ಬರೆದುಕೊಂಡೆ. {committed} ರಲ್ಲಿ {total} ಆಗಿದೆ. ನಾಳೆ ಮಾತಾಡೋಣ.",
        "absent_days": "ಸರಿ. ಎಷ್ಟು ದಿನ ಕೆಲಸ ಮಾಡೋಕೆ ಆಗಲ್ಲ?",
        "absent_days_reask": "ಎಷ್ಟು ದಿನ? ಸಂಖ್ಯೆ ಹೇಳಿ.",
        "absent_reason": "ಕಾರಣ ಏನು? ಹುಷಾರಿಲ್ಲವಾ, ಹೊಲದ ಕೆಲಸವಾ, ಮನೆಯಲ್ಲಿ ಕಾರ್ಯಕ್ರಮವಾ, ಅಥವಾ ಬೇರೆ ಏನಾದರೂ?",
        "hint_reason": "ಅನಾರೋಗ್ಯಕ್ಕೆ 1, ಹೊಲದ ಕೆಲಸಕ್ಕೆ 2, ಕುಟುಂಬದ ಕಾರ್ಯಕ್ರಮಕ್ಕೆ 3, ಬೇರೆ ಕಾರಣಕ್ಕೆ 4 ಒತ್ತಿ.",
        "absent_saved": "ಸರಿ, {days} ದಿನ ಅಂತ ಬರೆದುಕೊಂಡೆ. ಬೇಕಾದರೆ ನಿಮ್ಮ ಕೆಲಸವನ್ನು ಗುಂಪಿನಲ್ಲಿ ಬೇರೆಯವರಿಗೆ ಕೊಡ್ತೀವಿ. ಆರೋಗ್ಯ ನೋಡಿಕೊಳ್ಳಿ.",
        "accept_ask": "ನಮಸ್ಕಾರ {name} ಅವರೇ! ನಾನು ಪಾಲುದಾರ್ ಇಂದ ಮಾತಾಡ್ತಿದ್ದೀನಿ. {product} ಆರ್ಡರ್‌ನಲ್ಲಿ ನಿಮ್ಮ ಪಾಲು {n}, "
                      "{day} {month} ಒಳಗೆ. ಇಷ್ಟು ಮಾಡೋಕೆ ಆಗುತ್ತಾ?",
        "accept_reask": "{n} ಮಾಡೋಕೆ ಆಗುತ್ತಾ? ಹೌದು ಅಥವಾ ಇಲ್ಲ ಅಂತ ಹೇಳಿ.",
        "hint_accept": "ಒಪ್ಪಿದರೆ 1, ಕಡಿಮೆ ಬೇಕಾದರೆ 2 ಒತ್ತಿ.",
        "fewer_ask": "ಪರವಾಗಿಲ್ಲ. ಎಷ್ಟು ಮಾಡೋಕೆ ಆಗುತ್ತೆ?",
        "fewer_reask": "ಎಷ್ಟು ಮಾಡೋಕೆ ಆಗುತ್ತೆ? ಸಂಖ್ಯೆ ಹೇಳಿ.",
        "fewer_limit": "ನಿಮ್ಮ ಪಾಲು {n}, ಅದಕ್ಕಿಂತ ಕಡಿಮೆ ಹೇಳಿ.",
        "accept_saved": "ಚೆನ್ನಾಗಿದೆ, {n} ನಿಮ್ಮ ಹೆಸರಲ್ಲಿ ಬರೆದುಕೊಂಡೆ. ಧನ್ಯವಾದಗಳು!",
        "offer_ask": "ನಮಸ್ಕಾರ {name} ಅವರೇ, ಪಾಲುದಾರ್ ಇಂದ ಮಾತಾಡ್ತಿದ್ದೀನಿ. {giver} ಅವರಿಗೆ {product} ಆರ್ಡರ್‌ನ {n} "
                     "ಮುಗಿಸೋಕೆ ಆಗ್ತಿಲ್ಲ. ನೀವು ಮಾಡ್ತೀರಾ?",
        "offer_reask": "ಇನ್ನೂ {n} ಮಾಡ್ತೀರಾ? ಹೌದು ಅಥವಾ ಇಲ್ಲ ಅಂತ ಹೇಳಿ.",
        "offer_yes": "ತುಂಬಾ ಧನ್ಯವಾದಗಳು! ನಿಮ್ಮ ಪಾಲಿಗೆ {n} ಸೇರಿಸಿದ್ದೀನಿ.",
        "offer_no": "ಪರವಾಗಿಲ್ಲ, ಧನ್ಯವಾದಗಳು.",
        "bad_input": "ಕ್ಷಮಿಸಿ, ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ.",
        "bad_input_2": "ಕ್ಷಮಿಸಿ, ಇನ್ನೂ ಅರ್ಥ ಆಗಲಿಲ್ಲ.",
        "no_input": "ಹಲೋ, ಕೇಳಿಸ್ತಿದೆಯಾ?",
        "goodbye_retry": "ಈಗ ಮಾತಾಡೋಕೆ ಆಗ್ತಿಲ್ಲ ಅನ್ಸುತ್ತೆ. ಸ್ವಲ್ಪ ಹೊತ್ತಲ್ಲಿ ಮತ್ತೆ ಕರೆ ಮಾಡ್ತೀನಿ. ಧನ್ಯವಾದಗಳು.",
    },
    "hi": {
        "checkin_ask": "नमस्ते {name} जी! मैं पालुदार से बोल रही हूँ. {product} का काम कैसा चल रहा है? "
                       "आज कितने बन गए, बता दीजिए. छुट्टी चाहिए तो वो भी बता दीजिए.",
        "checkin_reask": "आज कितने बने? बस संख्या बोल दीजिए, जैसे पंद्रह.",
        "hint_number": "या फ़ोन पर नंबर दबाकर हैश दबा दीजिए.",
        "too_many": "आपके हिस्से में सिर्फ़ {left} बचे हैं.",
        "readback": "अच्छा, {n}. सही है ना?",
        "readback_high": "{n}? यह रोज़ से काफ़ी ज़्यादा है. सही है ना?",
        "confirm_reask": "{n}, सही है ना? हाँ या ना बोल दीजिए.",
        "hint_yesno": "सही है तो 1 दबाइए, नहीं तो 2.",
        "checkin_saved": "बढ़िया, लिख लिया! अब तक {committed} में से {total} बन गए हैं. धन्यवाद, अपना ध्यान रखिए.",
        "checkin_saved_zero": "कोई बात नहीं, लिख लिया. अब तक {committed} में से {total} बने हैं. कल फिर बात करेंगे.",
        "absent_days": "ठीक है. कितने दिन काम नहीं हो पाएगा?",
        "absent_days_reask": "कितने दिन? बस संख्या बोल दीजिए.",
        "absent_reason": "क्या वजह है? बीमारी, खेत का काम, घर में कोई कार्यक्रम, या कुछ और?",
        "hint_reason": "बीमारी के लिए 1, खेत के काम के लिए 2, परिवार के कार्यक्रम के लिए 3, कुछ और हो तो 4 दबाइए.",
        "absent_saved": "ठीक है, {days} दिन लिख लिया. ज़रूरत हुई तो आपका काम समूह में किसी और को दे देंगे. अपना ध्यान रखिए.",
        "accept_ask": "नमस्ते {name} जी! मैं पालुदार से बोल रही हूँ. {product} के ऑर्डर में आपका हिस्सा {n} है, "
                      "{day} {month} तक. क्या आप इतने बना पाएँगी?",
        "accept_reask": "{n} बना पाएँगी? हाँ बोलिए, या कम लेने हैं तो ना बोलिए.",
        "hint_accept": "हाँ के लिए 1, कम लेने हैं तो 2 दबाइए.",
        "fewer_ask": "कोई बात नहीं. आप कितने बना पाएँगी?",
        "fewer_reask": "कितने बना पाएँगी? बस संख्या बोल दीजिए.",
        "fewer_limit": "आपका हिस्सा {n} है, उससे कम बताइए.",
        "accept_saved": "बढ़िया, {n} आपके नाम लिख दिए. धन्यवाद!",
        "offer_ask": "नमस्ते {name} जी, पालुदार से बोल रही हूँ. {giver} जी {product} के {n} पूरे नहीं कर पा रही हैं. "
                     "क्या आप उन्हें बना पाएँगी?",
        "offer_reask": "क्या आप {n} और बना पाएँगी? हाँ या ना बोल दीजिए.",
        "offer_yes": "बहुत धन्यवाद! {n} आपके हिस्से में जोड़ दिए.",
        "offer_no": "कोई बात नहीं, धन्यवाद.",
        "bad_input": "माफ़ कीजिए, ठीक से सुनाई नहीं दिया.",
        "bad_input_2": "माफ़ कीजिए, फिर से समझ नहीं आया.",
        "no_input": "हैलो, क्या आप सुन पा रही हैं?",
        "goodbye_retry": "लगता है अभी बात नहीं हो पा रही. हम थोड़ी देर में फिर कॉल करेंगे. धन्यवाद.",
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
    "cloth bag": {"en": "cloth bag", "kn": "ಬಟ್ಟೆ ಚೀಲ", "hi": "कपड़े के थैलों"},
}

# Spoken words for the absence menu, in any language. Exact tokens after Hindi nukta/chandrabindu folding.
REASON_WORDS = {
    "1": {"बीमार", "बीमारी", "तबीयत", "बुखार", "ಹುಷಾರಿಲ್ಲ", "ಹುಷಾರಿಲ್ಲವಾ", "ಅನಾರೋಗ್ಯ", "ಜ್ವರ", "sick", "ill", "illness", "fever"},
    "2": {"खेत", "खेती", "फसल", "ಹೊಲ", "ಹೊಲದ", "ಗದ್ದೆ", "ಬೆಳೆ", "farm", "field", "harvest"},
    "3": {"शादी", "कार्यक्रम", "परिवार", "ಮದುವೆ", "ಕಾರ್ಯಕ್ರಮ", "ಕಾರ್ಯಕ್ರಮವಾ", "ಕುಟುಂಬ", "wedding", "family", "function"},
    "4": {"और", "दूसरा", "ಬೇರೆ", "other", "else"},
}
# "I need days off" said instead of a count
ABSENT_WORDS = {"छुट्टी", "छुट्टियां", "ರಜೆ", "ರಜಾ", "leave", "holiday", "off"}

ABSENCE_REASONS = {"1": "illness", "2": "farm work", "3": "family event", "4": "other"}


def say(lang: str, key: str, **values) -> str:
    table = PROMPTS.get(lang, PROMPTS["en"])
    return table.get(key, PROMPTS["en"][key]).format(**values)


def product_name(product: str, lang: str) -> str:
    return PRODUCTS.get(product, {}).get(lang, product)
