"""Order intake routes (O-02). Each returns a draft for the office bearer to confirm and send to
POST /orders; none creates an order. Mounted on the local API only, never the public app."""

import shutil
import uuid
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import intake, lyzr, speech
from ..db import get_session, settings
from ..services import WorkflowError
from .access import Me, federation_in_scope

router = APIRouter(prefix="/intake", tags=["intake"])
DB = Annotated[Session, Depends(get_session)]

# What Sarvam's speech-to-text accepts (docs.sarvam.ai); a WhatsApp voice note is .ogg or .opus.
AUDIO = {".wav", ".mp3", ".aac", ".aiff", ".ogg", ".opus", ".flac", ".m4a", ".mp4", ".amr", ".wma", ".webm"}
MAX_AUDIO = 5 * 1024 * 1024  # Sarvam takes 30 seconds at most; this is far more than that
PHOTO = {".jpg", ".jpeg", ".png", ".webp"}
MAX_PHOTO = 10 * 1024 * 1024


def _guard(s: Session, fn, *args):
    try:
        out = fn(s, *args)
        s.commit()
        return out
    except WorkflowError as e:
        s.rollback()
        raise HTTPException(409, str(e))
    except lyzr.LyzrError as e:
        s.rollback()
        raise HTTPException(503, f"could not read the purchase order: {e}")


def _read(s: Session, federation_id: str, text: str, kind: str, today: date | None, language: str | None) -> dict:
    return _guard(s, intake.read_order, federation_id, text, kind, today or date.today(), language)


class TextIn(BaseModel):
    federation_id: str
    text: str = Field(min_length=1, max_length=20_000, description="the purchase order as typed or pasted")
    today: date | None = None


@router.post("/text")
def read_text(body: TextIn, p: Me, s: DB):
    federation_in_scope(p, body.federation_id)
    return _read(s, body.federation_id, body.text, "text", body.today, None)


@router.post("/voice")
def read_voice(s: DB, p: Me, federation_id: Annotated[str, Form()], language: Annotated[Literal["kn", "hi", "en"], Form()],
               audio: UploadFile = File(), today: Annotated[date | None, Form()] = None):
    federation_in_scope(p, federation_id)
    suffix = Path(audio.filename or "").suffix.lower()
    if suffix not in AUDIO:
        raise HTTPException(415, f"voice note must be one of {', '.join(sorted(AUDIO))}")
    data = audio.file.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO:
        raise HTTPException(413, "voice note is too large; keep it under 30 seconds")
    _guard(s, intake.can_read, federation_id, "voice")
    try:
        transcript = speech.hear(data, language, filename=f"voice{suffix}")
    except speech.SpeechError as e:
        if "duration" in str(e).lower():  # Sarvam: "Audio duration exceeds the maximum limit of 30 seconds"
            raise HTTPException(413, "voice note is longer than 30 seconds; send a shorter one")
        raise HTTPException(503, f"could not hear the voice note: {e}")
    return _read(s, federation_id, transcript, "voice", today, language)


@router.post("/photo")
def read_photo(s: DB, p: Me, federation_id: Annotated[str, Form()], photo: UploadFile = File(),
               today: Annotated[date | None, Form()] = None):
    federation_in_scope(p, federation_id)
    suffix = Path(photo.filename or "").suffix.lower()
    if suffix not in PHOTO:
        raise HTTPException(415, "photo must be jpg, png or webp")
    _guard(s, intake.can_read, federation_id, "photo")
    folder = Path(settings.upload_dir) / "intake"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}{suffix}"
    with path.open("wb") as out:
        shutil.copyfileobj(photo.file, out)
    if path.stat().st_size > MAX_PHOTO:
        path.unlink()
        raise HTTPException(413, "photo is too large; send one under 10 MB")
    text = _guard(s, lambda s, p: intake.copy_photo(p), path)
    out = _read(s, federation_id, text, "photo", today, None)
    return out | {"photo": str(path)}
