# Phone calls on Exotel

Real calls go out through Exotel's Voicebot applet (AgentStream). Exotel rings the member and opens
a websocket to us. Our bridge (`src/paaludar/telephony/bridge.py`) plays Sarvam audio into it, and
reads her keypresses and speech back out.

## Exotel dashboard (one time)

1. Create a flow with only two applets: **Voicebot**, then **Hangup**. The account's default
   "Landing Flow" has Greeting and Connect applets. Those play Exotel's own message and can ring
   the phone twice, so do not use it.
2. Set the Voicebot URL to `wss://<public host>/exotel/stream?token=<EXOTEL_STREAM_TOKEN>`.
   Exotel moves the query parameter into `start.custom_parameters`, and the bridge checks the token
   there. Leave "Record this?" off.
3. The flow's App ID goes in `EXOTEL_APP_ID`.

## .env

| Key | Note |
|---|---|
| `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN` | API settings page. Secret |
| `EXOTEL_SID` | account SID |
| `EXOTEL_SUBDOMAIN` | `api.exotel.com` for the Singapore region |
| `EXOTEL_CALLER_ID` | the ExoPhone calls come from |
| `EXOTEL_APP_ID` | the Voicebot flow above |
| `EXOTEL_ALLOWED_NUMBERS` | comma list. Nothing else can be dialled (seed phones are fake) |
| `PUBLIC_BASE_URL` | the tunnel URL. Exotel posts call status to `/exotel/status` |
| `EXOTEL_STREAM_TOKEN` | random. Generate with `python -c "import secrets; print(secrets.token_urlsafe(18))"` |

Check credentials without placing a call: `exotel.balance()`.

## Running a test call

Only `api/public.py` is exposed. Port 8100 is taken by another local service (vLLM), so use 8101. It serves just `/exotel/stream` and `/exotel/status`, never the
admin API.

```
uv run uvicorn paaludar.api.public:app --host 127.0.0.1 --port 8101
cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8101   # prints https://<random>.trycloudflare.com
uv run python scripts/demo_setup.py            # reseed; order 1 in production
# or: --stage voting [--groups SIM-SHG-03 SIM-SHG-01]   for statement calls, PIN 1234
uv run python scripts/dial.py checkin SIM-SHG-03-M02 1 --to +91XXXXXXXXXX
```

A Cloudflare quick tunnel needs no account, but its address changes every time it starts: put the new
host in `PUBLIC_BASE_URL` and in the flow's Voicebot URL each time.

The language comes from the member: SIM-SHG-03 is Hindi, the other groups are Kannada. Run
`scripts/warm_prompts.py hi kn` after changing prompt wording, so fixed sentences are cached.

## How a call runs

- `place_call` runs the dialog's first step and, before dialling, renders what only this call says
  (the greeting with her name; for a statement call, her statement) into `data/calls/<id>/`. The
  folder is deleted when the stream ends, or on Exotel's final status if she never picks up.
- A reply is played piece by piece: fixed sentences come from the shared cache, and the first piece
  starts while the next is being made.
- A statement call takes the PIN by keypad only (no audio goes to the recogniser, digits are masked
  in logs). Four digits submit on their own.
- Speech is cut by an energy endpointer (turn ends after 0.7 s of silence) and sent to Sarvam.
  A keypress cuts the prompt short (`clear`). A count ends with `#` or a 3 s pause.
- Short filler sounds ("hmm", or "हाँ" while we wait for a count) are ignored twice before they
  count as a miss. Silence for 6 s gets "hello, can you hear me?".
- The keypad hint is spoken only after a second miss. A third miss ends the call politely.
- Counts above her usual daily rate are confirmed, not refused. Counts above what is left of her
  share are refused with the reason.

## Measured (2026-11-26, Hindi, one tester)

- Spoken check-in, call 5: "आज 25 बन गए" then "जी हाँ, सही है", saved on the first try.
- About 1 to 1.5 s from end of speech to reply (0.7 s endpointer + STT + TTS of the read-back).
- Cost: about Rs 0.75 per short call on the trial account, plus Sarvam per turn.

Statement calls, same day: call 2 (Hindi) waited about 4 s after the PIN while the statement and an
uncached question were made. After rendering the statement before dialling, call 3 (Kannada) moved
from the 4th digit to the statement in 0.1 s, with no speech request in between.

## Still to do

1. **Pickup delay.** After the greeting was pre-rendered, a gap after answering is still noticeable.
   What is left is Exotel's stream setup. Measure it from AnswerTime in the call details against our
   `connected` log line, and ask Exotel whether the applet can connect before answer.
2. **Talking over the prompt.** Only a keypress interrupts. Voice barge-in needs echo checks on
   real phones.
3. **Kannada.** New wording needs native review, and its fixed sentences need warming.
4. **Retries.** `goodbye_retry` promises a call back. The scheduler for that is not built.
5. **Production.** Replace the tunnel with a hosted endpoint, and move off the trial account (check
   Exotel's limits and compliance steps for outbound calls before going live).
