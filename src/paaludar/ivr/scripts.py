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
        "accept_none": "All right, no pieces are in your name this time. Thank you for telling us.",
        "reserve_ask": "Namaste {name}, this is Paaludar. Can you make {n} extra pieces for the {product} order? Say yes or no.",
        "offer_ask": "Namaste {name}, this is Paaludar. {giver} cannot finish {n} pieces of the {product} order. "
                     "Could you make them?",
        "offer_reask": "Could you make {n} more? Just say yes or no.",
        "offer_yes": "Thank you so much! {n} pieces added to your share.",
        "offer_no": "No problem, thank you.",
        "bad_input": "Sorry, I did not catch that.",
        "bad_input_2": "Sorry, I still did not get it.",
        "no_input": "Hello, can you hear me?",
        "goodbye_retry": "It seems we cannot talk right now. I will call again in a little while. Thank you.",
        "statement_ask": "Namaste {name}! This is Paaludar. Your account for the {product} order is ready. "
                         "To hear it, key your four-digit PIN.",
        "statement_reask": "Please key your four-digit PIN.",
        "pin_wrong": "That PIN is not right.",
        "pin_keypad": "Please do not say your PIN aloud. Key it on the phone.",
        "pin_locked": "The PIN was wrong too many times. Please ask your group leader for help. Thank you.",
        "statement_body": "You handed in {made} pieces. You are paid for {paid}, so your share is {amount}.",
        "statement_rejects": "{not_paid} are not paid: they were rejected, or the buyer did not need them.",
        "vote_ask": "Is this account right? Say yes, or say no if something is wrong. To hear it again, say again.",
        "vote_reask": "Is this account right? Just say yes or no.",
        "hint_vote": "Press 1 if it is right, 2 if something is wrong, 3 to hear it again.",
        "vote_yes": "Thank you. When most of your group agrees, the money will be sent to your account.",
        "vote_no": "Noted. Your leader will check your account and call you. Thank you.",
        "here_vote_ask": "Is this account right?",
        "here_vote_yes": "Yes, it is right",
        "here_vote_no": "No, something is wrong",
        "here_account_ask": "Is this your own account?",
        "here_account_yes": "Yes, it is mine",
        "here_account_no": "No, it is not mine",
        "account_ask": "Namaste {name}! This is Paaludar. {by} has asked to change the account your money is paid to. "
                       "To hear it, key your four-digit PIN.",
        "account_bank": "The new account is a bank account ending in {tail}.",
        "account_upi": "The new account is the UPI ID starting with {start}, at {handle}.",
        "account_confirm": "Is this your own account? Say yes, or say no if it is not.",
        "account_reask": "Is this your own account? Just say yes or no.",
        "account_yes": "Thank you. Your money will be paid to this account from now on.",
        "account_no": "Noted. Nothing will be paid to that account, and your federation will be told. Thank you.",
        "leader_ask": "Namaste {name}! This is Paaludar, with news of your group on the {product} order.",
        "leader_away": "{member} will be away for {days} days.",
        "leader_away_1": "{member} will be away for a day.",
        "leader_behind": "{member} is {short} pieces behind at her pace.",
        "leader_caught_up": "{member} has caught up.",
        "leader_unreached": "We could not reach {members} last night. Please check on them.",
        "leader_heard": "Did you hear all of that? Say yes, or say again to hear it again.",
        "leader_heard_reask": "Did you hear it? Say yes, or say again.",
        "hint_heard": "Press 1 if you heard it, 3 to hear it again.",
        "leader_bye": "Thank you. Take care.",
        "money": "{r} rupees",
        "money_paise": "{r} rupees {p} paise",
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
        "accept_none": "ಪರವಾಗಿಲ್ಲ, ಈ ಸಲ ನಿಮ್ಮ ಹೆಸರಲ್ಲಿ ಕೆಲಸ ಬರೆದಿಲ್ಲ. ತಿಳಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು.",
        "accept_saved": "ಚೆನ್ನಾಗಿದೆ, {n} ನಿಮ್ಮ ಹೆಸರಲ್ಲಿ ಬರೆದುಕೊಂಡೆ. ಧನ್ಯವಾದಗಳು!",
        "reserve_ask": "ನಮಸ್ಕಾರ {name} ಅವರೇ, ಪಾಲುದಾರ್ ಇಂದ ಮಾತಾಡ್ತಿದ್ದೀನಿ. {product} ಆರ್ಡರ್‌ಗೆ ಇನ್ನೂ {n} ಮಾಡ್ತೀರಾ? ಹೌದು ಅಥವಾ ಇಲ್ಲ ಅಂತ ಹೇಳಿ.",
        "offer_ask": "ನಮಸ್ಕಾರ {name} ಅವರೇ, ಪಾಲುದಾರ್ ಇಂದ ಮಾತಾಡ್ತಿದ್ದೀನಿ. {giver} ಅವರಿಗೆ {product} ಆರ್ಡರ್‌ನ {n} "
                     "ಮುಗಿಸೋಕೆ ಆಗ್ತಿಲ್ಲ. ನೀವು ಮಾಡ್ತೀರಾ?",
        "offer_reask": "ಇನ್ನೂ {n} ಮಾಡ್ತೀರಾ? ಹೌದು ಅಥವಾ ಇಲ್ಲ ಅಂತ ಹೇಳಿ.",
        "offer_yes": "ತುಂಬಾ ಧನ್ಯವಾದಗಳು! ನಿಮ್ಮ ಪಾಲಿಗೆ {n} ಸೇರಿಸಿದ್ದೀನಿ.",
        "offer_no": "ಪರವಾಗಿಲ್ಲ, ಧನ್ಯವಾದಗಳು.",
        "bad_input": "ಕ್ಷಮಿಸಿ, ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ.",
        "bad_input_2": "ಕ್ಷಮಿಸಿ, ಇನ್ನೂ ಅರ್ಥ ಆಗಲಿಲ್ಲ.",
        "no_input": "ಹಲೋ, ಕೇಳಿಸ್ತಿದೆಯಾ?",
        "goodbye_retry": "ಈಗ ಮಾತಾಡೋಕೆ ಆಗ್ತಿಲ್ಲ ಅನ್ಸುತ್ತೆ. ಸ್ವಲ್ಪ ಹೊತ್ತಲ್ಲಿ ಮತ್ತೆ ಕರೆ ಮಾಡ್ತೀನಿ. ಧನ್ಯವಾದಗಳು.",
        "statement_ask": "ನಮಸ್ಕಾರ {name} ಅವರೇ! ಪಾಲುದಾರ್ ಇಂದ ಮಾತಾಡ್ತಿದ್ದೀನಿ. {product} ಆರ್ಡರ್‌ನ ನಿಮ್ಮ ಲೆಕ್ಕ ಸಿದ್ಧವಾಗಿದೆ. "
                         "ಕೇಳಲು ನಿಮ್ಮ ನಾಲ್ಕು ಅಂಕಿಯ ಪಿನ್ ಒತ್ತಿ.",
        "statement_reask": "ನಿಮ್ಮ ನಾಲ್ಕು ಅಂಕಿಯ ಪಿನ್ ಒತ್ತಿ.",
        "pin_wrong": "ಪಿನ್ ಸರಿ ಇಲ್ಲ.",
        "pin_keypad": "ಪಿನ್ ಅನ್ನು ಜೋರಾಗಿ ಹೇಳಬೇಡಿ. ಫೋನ್‌ನಲ್ಲಿ ಒತ್ತಿ.",
        "pin_locked": "ಪಿನ್ ತುಂಬಾ ಸಲ ತಪ್ಪಾಯಿತು. ದಯವಿಟ್ಟು ನಿಮ್ಮ ಗುಂಪಿನ ಲೀಡರ್ ಸಹಾಯ ಕೇಳಿ. ಧನ್ಯವಾದಗಳು.",
        "statement_body": "ನೀವು {made} ಕೊಟ್ಟಿದ್ದೀರಿ. ಅದರಲ್ಲಿ {paid} ಕ್ಕೆ ಹಣ ಸಿಗುತ್ತೆ, ನಿಮ್ಮ ಪಾಲು {amount}.",
        "statement_rejects": "{not_paid} ಕ್ಕೆ ಹಣ ಇಲ್ಲ: ಅವು ತಿರಸ್ಕಾರವಾದವು, ಅಥವಾ ಖರೀದಿದಾರರಿಗೆ ಬೇಕಾಗಿರಲಿಲ್ಲ.",
        "vote_ask": "ಈ ಲೆಕ್ಕ ಸರಿನಾ? ಸರಿ ಇದ್ದರೆ ಹೌದು ಅನ್ನಿ, ತಪ್ಪಿದ್ದರೆ ಇಲ್ಲ ಅನ್ನಿ. ಮತ್ತೆ ಕೇಳಲು ಮತ್ತೊಮ್ಮೆ ಅನ್ನಿ.",
        "vote_reask": "ಈ ಲೆಕ್ಕ ಸರಿನಾ? ಹೌದು ಅಥವಾ ಇಲ್ಲ ಅಂತ ಹೇಳಿ.",
        "hint_vote": "ಸರಿ ಇದ್ದರೆ 1, ತಪ್ಪಿದ್ದರೆ 2, ಮತ್ತೆ ಕೇಳಲು 3 ಒತ್ತಿ.",
        "vote_yes": "ಧನ್ಯವಾದಗಳು. ಗುಂಪಿನ ಹೆಚ್ಚಿನವರು ಒಪ್ಪಿದ ಮೇಲೆ ಹಣ ನಿಮ್ಮ ಖಾತೆಗೆ ಬರುತ್ತೆ.",
        "vote_no": "ಸರಿ, ಬರೆದುಕೊಂಡೆ. ನಿಮ್ಮ ಲೀಡರ್ ನಿಮ್ಮ ಲೆಕ್ಕ ನೋಡಿ ಕರೆ ಮಾಡ್ತಾರೆ. ಧನ್ಯವಾದಗಳು.",
        "here_vote_ask": "ಈ ಲೆಕ್ಕ ಸರಿ ಇದೆಯಾ?",
        "here_vote_yes": "ಹೌದು, ಸರಿ ಇದೆ",
        "here_vote_no": "ಇಲ್ಲ, ಏನೋ ತಪ್ಪಿದೆ",
        "here_account_ask": "ಇದು ನಿಮ್ಮದೇ ಖಾತೆನಾ?",
        "here_account_yes": "ಹೌದು, ನನ್ನದೇ",
        "here_account_no": "ಇಲ್ಲ, ನನ್ನದಲ್ಲ",
        "account_ask": "ನಮಸ್ಕಾರ {name} ಅವರೇ! ಪಾಲುದಾರ್ ಇಂದ ಮಾತಾಡ್ತಿದ್ದೀನಿ. ನಿಮ್ಮ ಹಣ ಬರುವ ಖಾತೆಯನ್ನು ಬದಲಾಯಿಸಲು {by} ಕೇಳಿದ್ದಾರೆ. "
                       "ಕೇಳಲು ನಿಮ್ಮ ನಾಲ್ಕು ಅಂಕಿಯ ಪಿನ್ ಒತ್ತಿ.",
        "account_bank": "ಹೊಸ ಖಾತೆ {tail} ಇಂದ ಕೊನೆಯಾಗುವ ಬ್ಯಾಂಕ್ ಖಾತೆ.",
        "account_upi": "ಹೊಸ ಖಾತೆ {start} ಇಂದ ಶುರುವಾಗುವ {handle} ಯುಪಿಐ ಐಡಿ.",
        "account_confirm": "ಇದು ನಿಮ್ಮದೇ ಖಾತೆನಾ? ಹೌದು ಅಥವಾ ಇಲ್ಲ ಅಂತ ಹೇಳಿ.",
        "account_reask": "ಇದು ನಿಮ್ಮದೇ ಖಾತೆನಾ? ಹೌದು ಅಥವಾ ಇಲ್ಲ ಅಂತ ಹೇಳಿ.",
        "account_yes": "ಧನ್ಯವಾದಗಳು. ಇನ್ನು ಮುಂದೆ ನಿಮ್ಮ ಹಣ ಈ ಖಾತೆಗೆ ಬರುತ್ತೆ.",
        "account_no": "ಸರಿ, ಬರೆದುಕೊಂಡೆ. ಆ ಖಾತೆಗೆ ಹಣ ಹೋಗಲ್ಲ, ಫೆಡರೇಶನ್‌ಗೆ ತಿಳಿಸ್ತೀವಿ. ಧನ್ಯವಾದಗಳು.",
        "leader_ask": "ನಮಸ್ಕಾರ {name} ಅವರೇ! ನಾನು ಪಾಲುದಾರ್ ಇಂದ ಮಾತಾಡ್ತಿದ್ದೀನಿ. {product} ಆರ್ಡರ್‌ನಲ್ಲಿ ನಿಮ್ಮ ಗುಂಪಿನ ಸುದ್ದಿ.",
        "leader_away": "{member} ಅವರು {days} ದಿನ ಕೆಲಸಕ್ಕೆ ಇರೋದಿಲ್ಲ.",
        "leader_away_1": "{member} ಅವರು ಒಂದು ದಿನ ಕೆಲಸಕ್ಕೆ ಇರೋದಿಲ್ಲ.",
        "leader_behind": "{member} ಅವರು ಅವರ ವೇಗದಲ್ಲಿ {short} ಪೀಸ್ ಹಿಂದೆ ಇದ್ದಾರೆ.",
        "leader_caught_up": "{member} ಅವರು ಈಗ ಸರಿಯಾದ ಸಮಯಕ್ಕೆ ಬಂದಿದ್ದಾರೆ.",
        "leader_unreached": "ನಿನ್ನೆ ರಾತ್ರಿ {members} ಅವರಿಗೆ ಕರೆ ಸಿಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಅವರನ್ನು ವಿಚಾರಿಸಿ.",
        "leader_heard": "ಎಲ್ಲಾ ಕೇಳಿಸಿತಾ? ಹೌದು ಅನ್ನಿ, ಮತ್ತೆ ಕೇಳಲು ಮತ್ತೊಮ್ಮೆ ಅನ್ನಿ.",
        "leader_heard_reask": "ಕೇಳಿಸಿತಾ? ಹೌದು ಅಥವಾ ಮತ್ತೊಮ್ಮೆ ಅನ್ನಿ.",
        "hint_heard": "ಕೇಳಿಸಿದ್ದರೆ 1, ಮತ್ತೆ ಕೇಳಲು 3 ಒತ್ತಿ.",
        "leader_bye": "ಧನ್ಯವಾದಗಳು. ಆರೋಗ್ಯ ನೋಡಿಕೊಳ್ಳಿ.",
        "money": "{r} ರೂಪಾಯಿ",
        "money_paise": "{r} ರೂಪಾಯಿ {p} ಪೈಸೆ",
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
        "accept_none": "कोई बात नहीं, इस बार आपके नाम कोई काम नहीं लिखा. बताने के लिए धन्यवाद.",
        "accept_saved": "बढ़िया, {n} आपके नाम लिख दिए. धन्यवाद!",
        "reserve_ask": "नमस्ते {name} जी, पालुदार से बोल रही हूँ। क्या आप {product} के ऑर्डर के लिए {n} और बना पाएँगी? हाँ या ना बोलिए।",
        "offer_ask": "नमस्ते {name} जी, पालुदार से बोल रही हूँ. {giver} जी {product} के {n} पूरे नहीं कर पा रही हैं. "
                     "क्या आप उन्हें बना पाएँगी?",
        "offer_reask": "क्या आप {n} और बना पाएँगी? हाँ या ना बोल दीजिए.",
        "offer_yes": "बहुत धन्यवाद! {n} आपके हिस्से में जोड़ दिए.",
        "offer_no": "कोई बात नहीं, धन्यवाद.",
        "bad_input": "माफ़ कीजिए, ठीक से सुनाई नहीं दिया.",
        "bad_input_2": "माफ़ कीजिए, फिर से समझ नहीं आया.",
        "no_input": "हैलो, क्या आप सुन पा रही हैं?",
        "goodbye_retry": "लगता है अभी बात नहीं हो पा रही. हम थोड़ी देर में फिर कॉल करेंगे. धन्यवाद.",
        "statement_ask": "नमस्ते {name} जी! मैं पालुदार से बोल रही हूँ. {product} के ऑर्डर का आपका हिसाब तैयार है. "
                         "सुनने के लिए अपना चार अंकों का पिन दबाइए.",
        "statement_reask": "अपना चार अंकों का पिन दबाइए.",
        "pin_wrong": "यह पिन सही नहीं है.",
        "pin_keypad": "पिन बोलकर मत बताइए, फ़ोन पर दबाइए.",
        "pin_locked": "पिन कई बार गलत हुआ. अपनी समूह लीडर से मदद लीजिए. धन्यवाद.",
        "statement_body": "आपने {made} जमा किए. उनमें से {paid} के पैसे मिलेंगे, तो आपका हिस्सा {amount} है.",
        "statement_rejects": "{not_paid} के पैसे नहीं बने: वे रिजेक्ट हुए, या खरीदार को उनकी ज़रूरत नहीं थी.",
        "vote_ask": "क्या यह हिसाब सही है? सही है तो हाँ बोलिए, कुछ गलत लगे तो ना बोलिए. फिर से सुनना हो तो दोबारा बोलिए.",
        "vote_reask": "क्या यह हिसाब सही है? बस हाँ या ना बोल दीजिए.",
        "hint_vote": "सही है तो 1, गलत है तो 2, फिर से सुनने के लिए 3 दबाइए.",
        "vote_yes": "धन्यवाद. समूह में ज़्यादातर लोगों की हाँ आने पर पैसे आपके खाते में भेजे जाएँगे.",
        "vote_no": "ठीक है, लिख लिया. आपकी लीडर आपका हिसाब देखकर आपको कॉल करेंगी. धन्यवाद.",
        "here_vote_ask": "क्या यह हिसाब सही है?",
        "here_vote_yes": "हाँ, सही है",
        "here_vote_no": "नहीं, कुछ ग़लत है",
        "here_account_ask": "क्या यह आपका अपना खाता है?",
        "here_account_yes": "हाँ, मेरा है",
        "here_account_no": "नहीं, मेरा नहीं है",
        "account_ask": "नमस्ते {name} जी! मैं पालुदार से बोल रही हूँ. {by} जी ने आपके पैसे आने वाला खाता बदलने को कहा है. "
                       "सुनने के लिए अपना चार अंकों का पिन दबाइए.",
        "account_bank": "नया खाता एक बैंक खाता है, जिसके आख़िरी अंक {tail} हैं.",
        "account_upi": "नया खाता एक यूपीआई आईडी है, जो {start} से शुरू होती है, {handle} पर.",
        "account_confirm": "क्या यह आपका अपना खाता है? हाँ या ना बोलिए.",
        "account_reask": "क्या यह आपका अपना खाता है? बस हाँ या ना बोल दीजिए.",
        "account_yes": "धन्यवाद. अब से आपके पैसे इसी खाते में आएँगे.",
        "account_no": "ठीक है, लिख लिया. उस खाते में पैसे नहीं भेजे जाएँगे, और फ़ेडरेशन को बताया जाएगा. धन्यवाद.",
        "leader_ask": "नमस्ते {name} जी! मैं पालुदार से बोल रही हूँ. {product} के ऑर्डर पर आपके समूह की खबर.",
        "leader_away": "{member} जी {days} दिन काम पर नहीं रहेंगी.",
        "leader_away_1": "{member} जी एक दिन काम पर नहीं रहेंगी.",
        "leader_behind": "{member} जी अपनी रफ़्तार से {short} पीस पीछे हैं.",
        "leader_caught_up": "{member} जी अब समय पर आ गई हैं.",
        "leader_unreached": "कल रात {members} से बात नहीं हो पाई. कृपया उनका हाल पूछ लीजिए.",
        "leader_heard": "क्या आपने सब सुन लिया? हाँ बोलिए, या फिर से सुनने के लिए दोबारा बोलिए.",
        "leader_heard_reask": "सुन लिया? हाँ या दोबारा बोलिए.",
        "hint_heard": "सुन लिया तो 1, फिर से सुनने के लिए 3 दबाइए.",
        "leader_bye": "धन्यवाद. अपना ध्यान रखिए.",
        "money": "{r} रुपये",
        "money_paise": "{r} रुपये {p} पैसे",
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
# "Say it again" during the statement vote
REPEAT_WORDS = {"दोबारा", "फिर", "ಮತ್ತೊಮ್ಮೆ", "ಮತ್ತೆ", "again", "repeat"}
# "I need days off" said instead of a count
ABSENT_WORDS = {"छुट्टी", "छुट्टियां", "ರಜೆ", "ರಜಾ", "leave", "holiday", "off"}

ABSENCE_REASONS = {"1": "illness", "2": "farm work", "3": "family event", "4": "other"}


FEDERATION = {"en": "Your federation", "kn": "ನಿಮ್ಮ ಒಕ್ಕೂಟ", "hi": "आपके महासंघ"}  # who asked, when it was not her leader
AND = {"en": "and", "kn": "ಮತ್ತು", "hi": "और"}  # joins names in a list; not a prompt, so never cached alone


def say(lang: str, key: str, **values) -> str:
    table = PROMPTS.get(lang, PROMPTS["en"])
    return table.get(key, PROMPTS["en"][key]).format(**values)


def product_name(product: str, lang: str) -> str:
    return PRODUCTS.get(product, {}).get(lang, product)


def money(lang: str, paise: int) -> str:
    """Rupees and paise as separate numbers, so TTS says "8870 rupees 25 paise", not "point two five"."""
    r, p = divmod(paise, 100)
    return say(lang, "money_paise", r=r, p=p) if p else say(lang, "money", r=r)
