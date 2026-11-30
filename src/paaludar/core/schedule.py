"""When to call. Pure: every function takes the time it should treat as now.

Times are stored in UTC and reasoned about in India time. A check-in asks about today, so a missed
call is retried the same evening or not at all.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
ROUND_AT = time(19, 0)  # the evening round
CUTOFF = time(21, 0)  # no call starts after this
LEADER_AT = time(8, 30)  # each leader hears about the evening before
RETRY_GAP = timedelta(minutes=20)  # goodbye_retry promises a call "in a little while"
MAX_ATTEMPTS = 3  # the round's call and two retries
STALE = timedelta(minutes=10)  # a placed call with no outcome by then is treated as missed


def at(day: date, t: time) -> datetime:
    return datetime.combine(day, t, IST)


def round_at(day: date) -> datetime:
    return at(day, ROUND_AT)


def cutoff(day: date) -> datetime:
    return at(day, CUTOFF)


def leader_at(day: date) -> datetime:
    return at(day, LEADER_AT)


def today(now: datetime) -> date:
    return now.astimezone(IST).date()


def in_round(now: datetime) -> bool:
    """Between the round's start and the cutoff, India time."""
    return round_at(today(now)) <= now < cutoff(today(now))


def in_leader_round(now: datetime) -> bool:
    """Morning to the evening round: never planned alongside her own check-in call."""
    return leader_at(today(now)) <= now < round_at(today(now))


def next_try(ended: datetime, attempt: int, day: date) -> datetime | None:
    """When to call again after attempt `attempt` was missed, or None: out of tries or too late."""
    if attempt >= MAX_ATTEMPTS:
        return None
    t = ended + RETRY_GAP
    return t if t < cutoff(day) else None
