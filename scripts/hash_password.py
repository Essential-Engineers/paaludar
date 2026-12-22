"""Turn a password into the salted hash scripts/create_admin.py --password-hash-stdin takes. Run it on
your own machine: the password stays there and only the hash goes to the server. Needs no database.

  uv run python scripts/hash_password.py

The hash may end up in the server's deployment log, where someone could try passwords against it, so a
long one is required: let a password manager make it.
"""

from paaludar.core import password

MIN_LENGTH = 16


def main() -> None:
    try:
        print(password.hash_password(password.ask(MIN_LENGTH)))
    except ValueError as e:
        raise SystemExit(str(e)) from None


if __name__ == "__main__":
    main()
