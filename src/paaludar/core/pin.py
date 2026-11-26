"""Member PINs. Stored as salted PBKDF2-SHA256; never logged, never sent to a speech service.

A 4-digit PIN is weak against someone holding the database, so the real protection is the
online limit: a few tries per call and a lock after repeated failures (see payouts/calls).
"""

import hashlib
import hmac
import secrets

PIN_LENGTH = 4
ITERATIONS = 200_000


def valid(pin: str) -> bool:
    return len(pin) == PIN_LENGTH and pin.isascii() and pin.isdecimal()


def hash_pin(pin: str, salt: bytes | None = None) -> str:
    if not valid(pin):
        raise ValueError(f"PIN must be {PIN_LENGTH} digits")
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def check(pin: str, stored: str | None) -> bool:
    if not stored or not valid(pin):
        return False
    _, iterations, salt, digest = stored.split("$")
    got = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(got.hex(), digest)
