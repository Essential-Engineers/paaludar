"""Create the first platform admin on a new deployment (after `uv run alembic upgrade head`).
The admin then adds federations' office bearers from the dashboard; they add their leaders.

  uv run python scripts/create_admin.py "Name" 98450 12345
  uv run python scripts/create_admin.py --one-time "Name" 98450 12345   # no terminal to type a password in

--one-time prints a random password that must be changed at the first sign-in.
"""

import argparse
import getpass
import secrets

from sqlalchemy import select

from paaludar.api.access import phone_key
from paaludar.core import password
from paaludar.db import SessionLocal
from paaludar.models import Role, User
from paaludar.services import record


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("phone", nargs="+", help="ten digits; spaces are fine")
    ap.add_argument("--one-time", action="store_true", help="print a random password instead of asking for one")
    args = ap.parse_args()
    phone = phone_key(" ".join(args.phone))
    if args.one_time:
        pw = secrets.token_urlsafe(12)
    else:
        pw = getpass.getpass("Password (8 or more characters): ")
        if (why := password.problem(pw)) or pw != getpass.getpass("Again: "):
            raise SystemExit(why or "the two passwords differ")
    with SessionLocal.begin() as s:
        if s.scalars(select(User).where(User.phone == phone)).first():
            raise SystemExit("an account with this phone number exists")
        u = User(phone=phone, name=args.name, role=Role.ADMIN, password_hash=password.hash_password(pw),
                 must_change_password=args.one_time,
                 created_by="scripts/create_admin.py")
        s.add(u)
        s.flush()
        record(s, "user.created", "scripts/create_admin.py", {"user": u.id, "role": u.role})
    print(f"admin {args.name} can sign in as {phone}" + (f" with the one-time password {pw}" if args.one_time else ""))


if __name__ == "__main__":
    main()
