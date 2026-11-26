"""Placing a real call, and finding our call when Exotel's stream connects."""

import shutil
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import calls, speech
from ..db import settings
from ..ivr import dialog
from ..models import Call, Member
from . import exotel


def place_call(s: Session, flow: str, member_id: str, order_id: int, day: date,
               ref_id: int | None = None, to: str | None = None) -> Call:
    """Start our side of the call, then ring the phone. `to` overrides the member's number for testing."""
    member = s.get(Member, member_id)
    number = to or (member.phone if member else "")
    if not exotel.allowed(number):
        raise exotel.TelephonyError(f"{number} is not in EXOTEL_ALLOWED_NUMBERS")
    call, turn = calls.start_call(s, flow, member_id, order_id, day, ref_id)
    call.dialled = number
    s.commit()  # the stream may connect before dial() returns
    # Render what only this call says (her name, her statement) now, so she hears it the moment she
    # picks up or enters her PIN, instead of after 2 to 5 s.
    folder = call_dir(call.id)
    for text in [turn.say, *dialog.prepared_texts(call.state)]:
        speech.prepare(text, call.state["lang"], folder)
    call.provider_sid = exotel.dial(number, custom=str(call.id))
    call.provider_status = "dialled"
    s.commit()
    return call


def call_dir(call_id: int) -> Path:
    return Path(settings.call_audio_dir) / str(call_id)


def forget_audio(call_id: int) -> None:
    """It holds her name and money; nothing personal is kept on disk after the call."""
    shutil.rmtree(call_dir(call_id), ignore_errors=True)


def find_call(s: Session, call_sid: str | None, numbers: list[str]) -> Call | None:
    if call_sid:
        hit = s.scalars(select(Call).where(Call.provider_sid == call_sid)).first()
        if hit:
            return hit
    wanted = {exotel.last10(n) for n in numbers if n}
    for c in s.scalars(select(Call).where(Call.done.is_(False), Call.dialled.is_not(None)).order_by(Call.id.desc()).limit(20)):
        if exotel.last10(c.dialled) in wanted:
            return c
    return None
