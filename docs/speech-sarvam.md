# Speech on Sarvam

Paaludar uses Sarvam for all speech: Bulbul v3 for text to speech and Saaras v4 for speech to text,
over REST with `httpx` (`src/paaludar/speech/sarvam.py`). The self-hosted services used during
early testing were removed on 2026-11-25.

## Setup

Put the key in `.env` without echoing it or leaving it in shell history:

```bash
read -rsp "Sarvam API key: " K && echo && sed -i '/^SARVAM_API_KEY=/d' .env && echo "SARVAM_API_KEY=$K" >> .env && unset K && chmod 600 .env
```

Optional overrides (defaults in `src/paaludar/db.py`):

| Setting | Default | Note |
|---|---|---|
| `SARVAM_STT_MODEL` | `saaras:v4` | docs call it the current default; `saaras:v3` still available |
| `SARVAM_TTS_MODEL` | `bulbul:v3` | |
| `SARVAM_SPEAKER_KN` / `_HI` / `_EN` | `kavitha` / `priya` / `priya` | female voices from the Bulbul v3 list |
| `SARVAM_SAMPLE_RATE` | `8000` | phone quality; Bulbul also offers 16000, 22050, 24000 |

## Prompt cache

`speech/prompt_cache.py` synthesises a prompt one sentence at a time. Sentences that appear word for
word in `ivr/scripts.py` with no placeholder (menus, instructions, goodbyes) are cached under
`data/tts_cache/`, keyed by voice, language and text. Sentences with a name, a count or money, and
any text not from a template, are synthesised fresh and never stored. Consecutive fresh sentences
go out as one request.

Measured: the Kannada check-in greeting drops from 4 requests (4.9 s) to 1 request (1.6 s) once
cached. Run `uv run python scripts/warm_prompts.py kn hi` before a demo. Changing a template
sentence, voice or sample rate just creates new cache entries; delete `data/tts_cache/` to reclaim
space.

## API facts we rely on (from docs.sarvam.ai, 2026-11-25)

- Auth header `api-subscription-key`. Language codes `kn-IN`, `hi-IN`, `en-IN`.
- STT: `POST /speech-to-text`, multipart `file`, `model`, `language_code`, `mode=transcribe`;
  response `transcript`. Synchronous endpoint is for audio under 30 seconds.
- TTS: `POST /text-to-speech`, JSON `text`, `model`, `language_code`, `speaker`,
  `speech_sample_rate`; response `audios` (base64 WAV strings, joined then decoded).
  Max 2,500 characters per request.

## Measured on 2026-11-25 (synthetic speech, loopback)

`uv run python scripts/speech_check.py kn|hi`, 12 cases each (10 counts, yes, no):

| | Correct | TTS | STT |
|---|---|---|---|
| Kannada | 12/12 | 12 requests, 292 chars | 12 requests, 30.6 s audio |
| Hindi | 11/12 | 12 requests, 203 chars | 12 requests, 22.2 s audio |

- Saaras returns counts as digits ("ಇವತ್ತು 18 ಮಾಡಿದೆ.", "2,496"), including zero. `numbers.parse`
  handles digits, digit groups with commas, and number words.
- Hindi miss: "सात" (7) heard as "साथ" (with). A real homophone, so it is not mapped to 7; the call
  asks again and the keypad always works.
- Latency: TTS about 0.7 to 1.2 s, STT about 0.4 to 0.8 s per turn.

Credit use: compare the dashboard balance before and after a `speech_check.py` run and divide by
12 for a per-turn cost.

## Still to do

1. **Real recordings.** Test on phone recordings of real members, not only synthetic speech. Add
   each misheard spelling to the variant tables in `numbers.py`. Never add fuzzy matching: one
   letter separates ಇವತ್ತು "today" from ಐವತ್ತು 50.
2. **Telephony codec.** Check the format the phone provider wants (8 kHz WAV, mu-law, ...).
3. **Cost.** Confirm free credits and per-minute price in the dashboard (docs on 2026-11-25:
   about Rs 100 free on signup; STT between Rs 0.50 and Rs 1.50 a minute depending on the page).
4. **Privacy.** Member voice leaves our machine. Check Sarvam's data retention terms and tell
   members at onboarding that calls are transcribed by a third party (DPDP Act 2023).
