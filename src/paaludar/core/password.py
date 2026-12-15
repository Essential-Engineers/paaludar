"""Dashboard passwords: salted PBKDF2-SHA256, compared in constant time. Same scheme as member PINs."""

import hashlib
import hmac
import secrets

MIN_LENGTH = 8
ITERATIONS = 310_000


def problem(password: str) -> str | None:
    """Why a new password is refused, or None."""
    if len(password) < MIN_LENGTH:
        return f"use at least {MIN_LENGTH} characters"
    if len(password) > 128:
        return "use at most 128 characters"
    return None


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def check(password: str, stored: str | None) -> bool:
    if not stored or not password or len(password) > 128:
        return False
    _, iterations, salt, digest = stored.split("$")
    got = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(got.hex(), digest)


# Compared against when the phone number is unknown, so a wrong number takes as long as a wrong password.
DUMMY = hash_password(secrets.token_hex(8))
