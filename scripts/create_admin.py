"""Create the first platform admin on a new deployment (after `uv run alembic upgrade head`).
The admin then adds federations' office bearers from the dashboard; they add their leaders.

At a terminal, it asks for the password without showing it:
  uv run python scripts/create_admin.py "Name" 98450 12345

On a server without one, make a hash on your own machine with scripts/hash_password.py and send only that:
  printf '%s' '<hash>' | python scripts/create_admin.py --password-hash-stdin "Name" 98450 12345
That password must be changed at the first sign-in.

No password is ever printed, logged, or taken as an argument.
"""

import argparse
import sys

from sqlalchemy import select

from paaludar.api.access import phone_key
from paaludar.core import password
from paaludar.db import SessionLocal
from paaludar.models import Role, User
from paaludar.services import record


class Parser(argparse.ArgumentParser):
    def error(self, message):
        """argparse repeats what it did not understand; that could be a password typed by mistake."""
        self.exit(2, f"{self.format_usage()}error: wrong arguments (not repeated here, in case one is a password)\n")


def main(argv: list[str] | None = None) -> None:
    ap = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("name")
    ap.add_argument("phone", nargs="+", help="ten digits; spaces are fine")
    ap.add_argument("--password-hash-stdin", action="store_true",
                    help="read a hash made by scripts/hash_password.py from standard input")
    args = ap.parse_args(argv)
    phone = phone_key(" ".join(args.phone))
    if args.password_hash_stdin:
        stored = sys.stdin.read(1000).strip()
        if not password.is_hash(stored):
            raise SystemExit("standard input is not a hash from scripts/hash_password.py; nothing was created")
    else:
        try:
            stored = password.hash_password(password.ask())
        except ValueError as e:
            raise SystemExit(str(e)) from None
    with SessionLocal.begin() as s:
        if s.scalars(select(User).where(User.phone == phone)).first():
            raise SystemExit("an account with this phone number exists")
        u = User(phone=phone, name=args.name, role=Role.ADMIN, password_hash=stored,
                 must_change_password=args.password_hash_stdin, created_by="scripts/create_admin.py")
        s.add(u)
        s.flush()
        record(s, "user.created", "scripts/create_admin.py", {"user": u.id, "role": u.role})
    print(f"admin {args.name} can sign in as {phone}")


if __name__ == "__main__":
    main()
