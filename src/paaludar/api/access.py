"""Who is asking, and may they. Every route of the local API passes through guard() (an app-level
dependency): it finds the route's rule in POLICY by endpoint name, refuses a route with no rule (fail
closed), checks the session cookie and, for a change, the CSRF header, then the role, then the scope:
an office bearer or viewer only reaches her own federation, a leader only the groups she leads.

The actor written to the event log comes from the session, never from the request body (act()).
Tests and the demo scripts run the app in-process with guard overridden by trusted_guard, which
takes the actor the request names; that override exists only inside those processes.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from ..db import get_session, settings
from ..models import (
    Assignment,
    Call, Disbursement,
    Group,
    GroupShare,
    LoginSession,
    Member,
    Order,
    PayoutLine,
    QualityCheck,
    Role,
    Transfer,
    User,
)

SESSION_COOKIE = "paaludar_session"
CSRF_HEADER = "x-csrf-token"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
SYSTEM = "system"  # the trusted in-process principal of tests and scripts; never a stored role


@dataclass
class Principal:
    user_id: int | None
    name: str
    role: str
    federation_id: str | None = None
    member_id: str | None = None
    csrf: str = ""
    must_change_password: bool = False
    trusted: bool = False
    _leads: set[str] | None = field(default=None, repr=False)

    @property
    def actor(self) -> str:
        """How the event log names this person. Services check these shapes: a leader is her member
        id; an office bearer starts with her federation id and a colon."""
        if self.role == Role.LEADER:
            return self.member_id or ""
        if self.role == Role.OFFICE_BEARER:
            return f"{self.federation_id}:office-bearer:u{self.user_id}"
        if self.role == Role.VIEWER:
            return f"viewer:u{self.user_id}"  # never passes a federation check
        if self.role == Role.ADMIN:
            return f"admin:u{self.user_id}"
        return SYSTEM

    @property
    def everywhere(self) -> bool:
        return self.trusted or self.role == Role.ADMIN

    def leads(self, s: Session) -> set[str]:
        if self._leads is None:
            self._leads = set(s.scalars(select(Group.id).where(Group.leader_id == self.member_id))) \
                if self.role == Role.LEADER and self.member_id else set()
        return self._leads

    def sees_federation(self, federation_id: str | None) -> bool:
        return self.everywhere or (self.role != Role.LEADER and federation_id is not None
                                   and self.federation_id == federation_id)

    def sees_group(self, s: Session, g: Group) -> bool:
        if self.role == Role.LEADER and not self.trusted:
            return g.id in self.leads(s)
        return self.sees_federation(g.federation_id)

    def sees_member(self, s: Session, m: Member) -> bool:
        return self.sees_group(s, m.group)

    def sees_order(self, s: Session, o: Order) -> bool:
        if self.role == Role.LEADER and not self.trusted:
            mine = self.leads(s)
            return any(gs.group_id in mine for gs in o.shares)
        return self.sees_federation(o.federation_id)


def act(p: Principal, claimed: str | None = None) -> str:
    """The actor for the event log: the signed-in person. Only the trusted in-process principal
    (tests, demo scripts) may name someone else."""
    if p.trusted:
        return claimed or SYSTEM
    return p.actor


def phone_key(raw: str) -> str:
    """+91 and ten digits from what someone typed: 98450 12345, 919845012345, +91-98450-12345."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10:
        digits = "91" + digits
    return "+" + digits


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(s: Session, user: User) -> tuple[str, LoginSession]:
    now = datetime.now(UTC)
    for old in s.scalars(select(LoginSession).where(LoginSession.user_id == user.id, LoginSession.expires_at < now)):
        s.delete(old)
    token = secrets.token_urlsafe(32)
    row = LoginSession(token_hash=_hash(token), user_id=user.id, csrf=secrets.token_urlsafe(24), created_at=now,
                       expires_at=now + timedelta(hours=settings.session_hours))
    s.add(row)
    return token, row


def end_sessions(s: Session, user_id: int, keep: str | None = None) -> None:
    for row in s.scalars(select(LoginSession).where(LoginSession.user_id == user_id)):
        if row.token_hash != keep:
            s.delete(row)


def principal_of(user: User, csrf: str = "") -> Principal:
    return Principal(user_id=user.id, name=user.name, role=user.role, federation_id=user.federation_id,
                     member_id=user.member_id, csrf=csrf, must_change_password=user.must_change_password)


def _from_cookie(conn: HTTPConnection, s: Session) -> tuple[Principal, LoginSession]:
    token = conn.cookies.get(SESSION_COOKIE)
    row = s.get(LoginSession, _hash(token)) if token else None
    if row is None or row.expires_at <= datetime.now(UTC):
        raise HTTPException(401, "please sign in")
    user = s.get(User, row.user_id)
    if user is None or not user.active:
        raise HTTPException(401, "please sign in")
    return principal_of(user, row.csrf), row


# ---- the route table ----

A, OB, L, V = Role.ADMIN, Role.OFFICE_BEARER, Role.LEADER, Role.VIEWER


@dataclass(frozen=True)
class Rule:
    roles: frozenset = frozenset()
    public: bool = False  # no sign-in (the page itself, sign-in, the phone company's callbacks)
    demo: bool = False  # exists only with PAALUDAR_DEMO=1
    before_password_change: bool = False  # allowed while a reset password still has to be changed


def roles(*r: str, **kw) -> Rule:
    return Rule(roles=frozenset(r), **kw)


PUBLIC = Rule(public=True)
ANYONE = roles(A, OB, L, V)
READ_FED = roles(A, OB, V)

POLICY: dict[str, Rule] = {
    # page, sign-in, health, phone company
    "dashboard_redirect": PUBLIC, "dashboard_page": PUBLIC, "dashboard_asset": PUBLIC, "font": PUBLIC, "words": PUBLIC, "landing_page": PUBLIC, "healthz": PUBLIC, "login": PUBLIC, "exotel_status": PUBLIC, "exotel_stream": PUBLIC,
    "demo_users": Rule(public=True, demo=True), "demo_login": Rule(public=True, demo=True),
    "me": roles(A, OB, L, V, before_password_change=True), "logout": roles(A, OB, L, V, before_password_change=True),
    "change_password": roles(A, OB, L, V, before_password_change=True),
    "list_users": roles(A, OB), "create_user": roles(A, OB), "reset_password": roles(A, OB),
    "set_active": roles(A, OB),
    # reading
    "list_orders": ANYONE, "get_order": READ_FED, "groups": ANYONE, "federations": ANYONE,
    "leader_view": ANYONE, "federation_view": READ_FED, "leader_today": ANYONE, "federation_today": READ_FED, "order_progress": READ_FED, "delivery_report": ANYONE,
    "payout_report": ANYONE, "sample_photo": ANYONE, "check_photo": ANYONE, "verify": READ_FED,
    "call_schedule": READ_FED, "list_trades": ANYONE, "guess_trade": ANYONE,
    "group_members": ANYONE,
    # a buyer's request: the public form and the buyer's private page (its token is the key), then the federation's side
    "request_page": PUBLIC, "request_form": PUBLIC, "request_find": PUBLIC, "request_send": PUBLIC, "request_view": PUBLIC,
    "request_agree": PUBLIC, "request_cancel": PUBLIC, "request_add_photo": PUBLIC, "request_see_photo": PUBLIC,
    "request_sample": PUBLIC, "request_extra_sample": PUBLIC, "request_share": PUBLIC,
    "list_requests": roles(A, OB), "read_request": roles(A, OB), "call_request": roles(OB), "decline_request": roles(A, OB),
    "spam_request": roles(A, OB), "assign_request": roles(A), "offer_request": roles(OB), "confirm_request": roles(OB),
    "relink_request": roles(OB), "request_photo": roles(A, OB), "request_switch": roles(A),
    "add_federation": roles(A), "list_federation": roles(A), "federation_rows": roles(A, OB), "pause_federation": roles(OB),
    # the buyer's sample and each group's copy, before bulk work starts
    "order_sheet": READ_FED, "group_sheet": ANYONE, "send_sample": roles(OB), "ask_extra_sample": roles(OB), "buyer_photo": ANYONE, "send_copy": roles(OB), "answer_question": roles(OB),
    "add_material": roles(OB), "remove_material": roles(OB), "buy_material": roles(OB), "send_material": roles(OB),
    "receive_material": roles(L), "faulty_material": roles(L), "hand_out_material": roles(L), "return_material": roles(L),
    "check_pieces": roles(L), "check_dispatch": roles(OB), "dispatch_fixed": roles(L),
    "request_report": PUBLIC, "answer_report": roles(OB), "report_photo": READ_FED,
    "copy_received": roles(L), "sheet_understood": roles(L), "ask_question": roles(L), "round_photo": READ_FED,
    # onboarding: the federation adds an SHG with its leader; the leader adds her members
    "add_group": roles(OB), "add_member": roles(L), "change_leader": roles(OB),
    "correct_member": roles(OB, L), "member_leaves": roles(OB, L),
    # the federation: orders, splitting across groups, quality sample, delivery, money
    "create_order": roles(OB), "quote": roles(OB), "propose_split": roles(OB), "approve_split": roles(OB),
    "read_text": roles(OB), "read_voice": roles(OB), "read_photo": roles(OB),
    "upload_sample": roles(OB), "receipt": roles(OB), "close_delivery": roles(OB),
    "release_payout": roles(OB), "retry_payment": roles(OB), "buyer_deduction": roles(OB),
    "allow_shared_account": roles(OB), "set_group_account": roles(OB), "record_buyer_payment": roles(OB),
    "next_round": roles(OB), "cancel_order": roles(OB), "record_refund": roles(OB),
    "draft_buyer_update": roles(OB), "create_buyer_link": roles(OB), "list_buyer_links": roles(OB),
    "revoke_buyer_link": roles(OB), "track_page": PUBLIC, "track_view": PUBLIC, "retry_fund": roles(OB), "offer_advance": roles(OB),
    "retry_advance": roles(OB),
    # the leader: her group's split, members' work, handovers, photos, payout and vote
    "member_split": roles(L), "adjust_member_split": roles(L), "alerts_seen": roles(L), "checkin": roles(L),
    "record_absence": roles(L), "upload_photo": roles(L), "decide_quality": roles(L), "handover": roles(L),
    "prepare_payout": roles(L), "open_vote": roles(L), "resolve_dispute": roles(L), "answer_advance": roles(L),
    # whole-order reads and moves span every group, so they stay with the federation (a leader's
    # screen is /dashboard/leader, scoped to her group)
    # either: answers a member gave in person, her PIN and account
    "respond": roles(OB, L), "respond_transfer": roles(OB, L), "propose_moves": roles(OB),
    "move_options": roles(OB, L), "offer_moves": roles(OB, L), "withdraw_move": roles(OB, L), "give_back": roles(OB, L),
    "free_pieces": roles(OB, L),
    "release_reserve": roles(OB), "withdraw_reserve": roles(OB),
    "set_pin": roles(OB, L), "set_payout_account": roles(OB, L),
    # face to face: she keys her own PIN on the phone her leader or the federation is signed in on
    "statement_in_person": roles(OB, L), "account_in_person": roles(OB, L),
    # paying by hand: only the federation sees a full account, one at a time, and says what it paid
    "payment_account": roles(OB), "payment_paid": roles(OB), "payment_unpaid": roles(OB),
    # demo only: the on-screen call player answers as the member; dial-out rings a test phone
    "start_call": roles(OB, L, demo=True), "call_input": roles(OB, L, demo=True),
    "checkin_round": roles(OB, demo=True), "dial": roles(OB, L, demo=True), "call_progress": roles(OB, L, demo=True),
}


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _member_of(s: Session, key: str, value) -> Member | None:
    """The member a path id belongs to, for scope. None when the id is unknown (the route 404s)."""
    i = _int(value)
    row = None
    if key == "assignment_id" and i is not None:
        a = s.get(Assignment, i)
        row = a and a.member_id
    elif key == "transfer_id" and i is not None:
        t = s.get(Transfer, i)
        row = t and t.to_member
    elif key == "call_id" and i is not None:
        c = s.get(Call, i)
        row = c and c.member_id
    elif key == "check_id" and i is not None:
        q = s.get(QualityCheck, i)
        row = q and q.member_id
    elif key == "line_id" and i is not None:
        pl = s.get(PayoutLine, i)
        row = pl and pl.member_id
    elif key == "member_id":
        row = value
    return s.get(Member, row) if row else None


def _check_scope(conn: HTTPConnection, s: Session, p: Principal) -> None:
    params = dict(conn.query_params) | dict(conn.path_params)
    deny = HTTPException(403, "that is not in your federation or group")
    oid = _int(params.get("order_id"))
    if oid is not None and (o := s.get(Order, oid)) is not None and not p.sees_order(s, o):
        raise deny
    gid = params.get("group_id")
    if gid and (g := s.get(Group, gid)) is not None and not p.sees_group(s, g):
        raise deny
    if (d := s.get(Disbursement, _int(params["disbursement_id"]) or 0) if "disbursement_id" in params else None) is not None \
            and not p.sees_group(s, s.get(Group, d.payout.group_id)):
        raise deny
    for key in ("member_id", "assignment_id", "transfer_id", "call_id", "check_id", "line_id"):
        m = _member_of(s, key, conn.path_params[key]) if key in conn.path_params else None
        if m is not None and not p.sees_member(s, m):
            raise deny


def guard(conn: HTTPConnection, s: Annotated[Session, Depends(get_session)]) -> Principal | None:
    endpoint = conn.scope.get("endpoint")
    rule = POLICY.get(getattr(endpoint, "__name__", ""))
    if rule is None:
        raise HTTPException(403, "this route has no access rule")
    if rule.demo and not settings.paaludar_demo:
        raise HTTPException(404, "Not Found")
    if rule.public:
        return None
    p, _ = _from_cookie(conn, s)
    if conn.scope["type"] == "http" and conn.scope["method"] in UNSAFE:
        sent = conn.headers.get(CSRF_HEADER, "")
        if not sent or not secrets.compare_digest(sent, p.csrf):
            raise HTTPException(403, "missing or wrong CSRF token; reload the page")
    if p.must_change_password and not rule.before_password_change:
        raise HTTPException(403, "change your password first")
    if p.role not in rule.roles:
        raise HTTPException(403, "your role cannot do this")
    _check_scope(conn, s, p)
    return p


def trusted_guard() -> Principal:
    """For tests and in-process demo scripts only: app.dependency_overrides[guard] = trusted_guard."""
    return Principal(user_id=None, name="system", role=SYSTEM, trusted=True)


Me = Annotated[Principal, Depends(guard)]


def need(ok: bool, what: str = "that is not in your federation or group") -> None:
    if not ok:
        raise HTTPException(403, what)


def member_in_scope(s: Session, p: Principal, member_id: str) -> Member:
    m = s.get(Member, member_id)
    if m is None:
        raise HTTPException(404, "member not found")
    need(p.sees_member(s, m))
    return m


def federation_in_scope(p: Principal, federation_id: str) -> None:
    need(p.sees_federation(federation_id), "that is not your federation")


def shares_of(s: Session, order_id: int) -> list[str]:
    return list(s.scalars(select(GroupShare.group_id).where(GroupShare.order_id == order_id)))
