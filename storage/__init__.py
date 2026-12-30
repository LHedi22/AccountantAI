"""Uploaded files in one local folder. The name is the fingerprint of the content, so a stored file is never overwritten
with something else, and a changed file is noticed when it is read."""
import hashlib
import os
import secrets
from pathlib import Path
from uuid import UUID

MAX_BYTES = 10 * 1024 * 1024
KINDS = {b"%PDF-": ("application/pdf", ".pdf"), b"\xff\xd8\xff": ("image/jpeg", ".jpg"), b"\x89PNG\r\n\x1a\n": ("image/png", ".png")}


class Damaged(Exception):
    """The stored file is missing or is no longer the one that was uploaded."""


def kind(content: bytes) -> tuple[str, str] | None:
    """(media type, extension) from the first bytes. The file name and the browser's opinion are not trusted."""
    return next((k for start, k in KINDS.items() if content.startswith(start)), None)


def save(folder: Path, firm: UUID, company: UUID, content: bytes) -> tuple[str, str, str]:
    """Returns (sha256, storage key, media type). Saving the same content twice has one effect."""
    media, extension = kind(content)
    sha = hashlib.sha256(content).hexdigest()
    key = f"{firm}/{company}/{sha}{extension}"
    target = folder / key
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(f".{secrets.token_hex(8)}.part")
        try:
            with open(part, "xb") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            part.replace(target)            # complete or absent, never half written
        finally:
            part.unlink(missing_ok=True)
    return sha, key, media


def path(folder: Path, key: str, sha: str) -> Path:
    target = folder / key
    try:
        content = target.read_bytes()
    except OSError as e:
        raise Damaged("the stored file cannot be read") from e
    if hashlib.sha256(content).hexdigest() != sha:
        raise Damaged("the stored file has changed")
    return target
