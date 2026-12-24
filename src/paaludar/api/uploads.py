"""Photos: saved under the upload folder with a random name, and served only from there."""

import os
import shutil
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse

from ..db import settings

MAX_PHOTO = 10 * 1024 * 1024
MAGIC = {".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",), ".png": (b"\x89PNG\r\n\x1a\n",), ".webp": (b"RIFF",)}


def save_upload(folder: str, f: UploadFile, check_content: bool = False) -> str:
    """folder is ours, never from the request. check_content: for photos from people who aren't signed in."""
    name = (f.filename or "").lower()
    suffix = next((x for x in MAGIC if name.endswith(x)), None)  # the ending is ours, not the sender's text
    if suffix is None:
        raise HTTPException(415, "photo must be jpg, png or webp")
    if f.size is not None and f.size > MAX_PHOTO:
        raise HTTPException(413, "photo is too large; send one under 10 MB")
    if check_content:
        head = f.file.read(12)
        f.file.seek(0)
        if not head.startswith(MAGIC[suffix]) or (suffix == ".webp" and head[8:12] != b"WEBP"):
            raise HTTPException(415, "that file is not a photo")
    root = os.path.normpath(settings.upload_dir)
    to = os.path.normpath(os.path.join(root, folder, f"{uuid.uuid4().hex}{suffix}"))
    if not to.startswith(root + os.sep):
        raise HTTPException(400, "photo can't be saved there")
    path = Path(to)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as out:
        shutil.copyfileobj(f.file, out)
    if path.stat().st_size > MAX_PHOTO:
        path.unlink()
        raise HTTPException(413, "photo is too large; send one under 10 MB")
    return str(path)


def serve_photo(path: str | None) -> FileResponse:
    """Serve a photo whose path came from our own database, and only from under the upload folder."""
    root = Path(settings.upload_dir).resolve()
    p = Path(path).resolve() if path else None
    if p is None or not p.is_relative_to(root) or not p.is_file():
        raise HTTPException(404, "photo not found")
    return FileResponse(p, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
