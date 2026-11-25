"""Exotel REST calls. Docs: https://developer.exotel.com/docs/voice-v1/api-reference/connect-to-flow

Outbound calls go to the call flow (app) whose Voicebot applet streams audio to /exotel/stream.
Only numbers in EXOTEL_ALLOWED_NUMBERS can be dialled: seed data phones are made up and may
belong to real people.
"""

import re

import httpx

from ..db import settings


class TelephonyError(RuntimeError):
    pass


def last10(number: str) -> str:
    digits = re.sub(r"\D", "", number)
    return digits[-10:]


def allowed(number: str) -> bool:
    allow = {last10(n) for n in settings.exotel_allowed_numbers.split(",") if n.strip()}
    return last10(number) in allow


def _base() -> str:
    if not (settings.exotel_api_key and settings.exotel_api_token and settings.exotel_sid):
        raise TelephonyError("EXOTEL_API_KEY, EXOTEL_API_TOKEN and EXOTEL_SID must be set in .env")
    return f"https://{settings.exotel_subdomain}/v1/Accounts/{settings.exotel_sid}"


def _auth() -> tuple[str, str]:
    return settings.exotel_api_key, settings.exotel_api_token


def balance() -> dict:
    r = httpx.get(f"{_base()}/Balance.json", auth=_auth(), timeout=15)
    if r.status_code != 200:
        raise TelephonyError(f"exotel balance {r.status_code}: {r.text[:200]}")
    return r.json()


def dial(number: str, custom: str = "") -> str:
    """Ring `number` and connect it to our call flow. Returns Exotel's Call Sid."""
    if not allowed(number):
        raise TelephonyError(f"{number} is not in EXOTEL_ALLOWED_NUMBERS")
    data = {
        "From": number,
        "CallerId": settings.exotel_caller_id,
        "Url": f"http://my.exotel.com/{settings.exotel_sid}/exoml/start_voice/{settings.exotel_app_id}",
        "CallType": "trans",
        "TimeLimit": 300,
        "CustomField": custom,
    }
    if settings.public_base_url:
        data["StatusCallback"] = f"{settings.public_base_url.rstrip('/')}/exotel/status"
    r = httpx.post(f"{_base()}/Calls/connect.json", auth=_auth(), data=data, timeout=15)
    if r.status_code != 200:
        raise TelephonyError(f"exotel dial {r.status_code}: {r.text[:300]}")
    return r.json()["Call"]["Sid"]
