"""Dashboard passwords: salted PBKDF2-SHA256, compared in constant time. Same scheme as member PINs."""

import getpass
import hashlib
import hmac
import re
import secrets
import warnings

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


def is_hash(text: str) -> bool:
    """Exactly what hash_password() returns, at today's strength."""
    return re.fullmatch(rf"pbkdf2_sha256\${ITERATIONS}\$[0-9a-f]{{32}}\$[0-9a-f]{{64}}", text) is not None


def ask(min_length: int = MIN_LENGTH) -> str:
    """A new password typed twice at a terminal, never shown. Raises ValueError, without the password in it.
    getpass would fall back to reading it in the open when there is no terminal; that is refused."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            typed = getpass.getpass(f"Password ({min_length} or more characters): ")
            again = getpass.getpass("Again: ")
        except (getpass.GetPassWarning, EOFError):
            raise ValueError("no terminal to type a password in; see scripts/hash_password.py") from None
    if len(typed) < min_length:
        raise ValueError(f"use at least {min_length} characters")
    if why := problem(typed):
        raise ValueError(why)
    if typed != again:
        raise ValueError("the two passwords differ")
    return typed


def check(password: str, stored: str | None) -> bool:
    if not stored or not password or len(password) > 128:
        return False
    _, iterations, salt, digest = stored.split("$")
    got = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(got.hex(), digest)


# Compared against when the phone number is unknown, so a wrong number takes as long as a wrong password.
DUMMY = hash_password(secrets.token_hex(8))
