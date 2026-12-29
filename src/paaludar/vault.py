"""Bank account numbers and UPI IDs are encrypted in the database, so a stolen backup or a look at the
tables shows none of them. The key, ACCOUNT_KEY, lives only in the server's settings, never beside a backup.

Models declare such a column as `Secret`; the rest of the code reads and writes plain text. Finding two
members on one account needs an equal match, which encrypted text can't give (the same number never
encrypts the same way twice), so members.account_tag holds a keyed fingerprint of the account.

To change the key: ACCOUNT_KEY=<new>,<old>, restart, `python -m paaludar.vault`, then remove the old one.
"""

import hashlib
import hmac
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import String, text
from sqlalchemy.types import TypeDecorator

from .db import settings

MARK = "enc1:"
COLUMNS = {"members": ("upi_id", "bank_account", "bank_ifsc", "pending_upi_id", "pending_bank_account", "pending_bank_ifsc"),
           "groups": ("bank_account", "bank_ifsc")}


@lru_cache
def _box(keys: str) -> MultiFernet:
    return MultiFernet([Fernet(k.strip()) for k in keys.split(",")])  # the first encrypts, all decrypt


def seal(value: str | None) -> str | None:
    if value is None or not settings.account_key:  # no key: development and the demo, where no account is real
        return value
    return MARK + _box(settings.account_key).encrypt(value.encode()).decode()


def unseal(value: str | None) -> str | None:
    if value is None or not value.startswith(MARK):  # neither a UPI ID nor an account number can start so
        return value
    if not settings.account_key:
        raise RuntimeError("accounts in this database are encrypted, but ACCOUNT_KEY is not set")
    try:
        return _box(settings.account_key).decrypt(value[len(MARK):].encode()).decode()
    except InvalidToken:
        raise RuntimeError("ACCOUNT_KEY is not the key these accounts were encrypted with") from None


class Secret(TypeDecorator):
    """Text that is encrypted on its way into the database and decrypted on its way out."""
    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return seal(value)

    def process_result_value(self, value, dialect):
        return unseal(value)


def tag(upi_id: str | None, bank_account: str | None, ifsc: str | None) -> str | None:
    """The same for the same account, however it was typed: UPI IDs ignore case and spaces, a bank account
    counts by its bank (the first four letters of the IFSC) and number. A UPI ID wins, as in payments."""
    if upi_id:
        plain = f"upi:{upi_id.strip().lower()}"
    elif bank_account:
        plain = f"bank:{(ifsc or '').strip()[:4].upper()}:{bank_account.strip()}"
    else:
        return None
    key = hashlib.sha256(b"account tag:" + settings.account_key.split(",")[0].strip().encode()).digest()
    return hmac.new(key, plain.encode(), hashlib.sha256).hexdigest()


def reseal(conn, open_only: bool = False) -> int:
    """Write every account again with the current key (or, open_only, in the open) and its tag. Returns the rows done."""
    done = 0
    for table, columns in COLUMNS.items():
        for row in conn.execute(text(f"SELECT id, {', '.join(columns)} FROM {table} FOR UPDATE")).mappings().all():
            plain = {c: unseal(row[c]) for c in columns}
            if not any(plain.values()):
                continue
            new = plain if open_only else {c: seal(v) for c, v in plain.items()}
            if table == "members" and not open_only:
                new["account_tag"] = tag(plain["upi_id"], plain["bank_account"], plain["bank_ifsc"])
            conn.execute(text(f"UPDATE {table} SET {', '.join(f'{c} = :{c}' for c in new)} WHERE id = :id"), new | {"id": row["id"]})
            done += 1
    return done


if __name__ == "__main__":
    from .db import engine
    with engine.begin() as c:
        print(f"{reseal(c)} accounts written with the current key")
