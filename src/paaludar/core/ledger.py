"""Append-only, hash-chained event log. Editing any past entry breaks every hash after it."""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

GENESIS = "0" * 64


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def entry_hash(prev_hash: str, seq: int, ts: str, kind: str, payload: dict) -> str:
    body = canonical({"prev": prev_hash, "seq": seq, "ts": ts, "kind": kind, "payload": payload})
    return hashlib.sha256(body.encode()).hexdigest()


@dataclass(frozen=True)
class Entry:
    seq: int
    ts: str
    kind: str
    payload: dict
    prev_hash: str
    hash: str


def make_entry(prev: Entry | None, ts: str, kind: str, payload: dict) -> Entry:
    seq = 0 if prev is None else prev.seq + 1
    prev_hash = GENESIS if prev is None else prev.hash
    return Entry(seq, ts, kind, payload, prev_hash, entry_hash(prev_hash, seq, ts, kind, payload))


def verify(entries: list[Entry]) -> int | None:
    """Return the seq of the first bad entry, or None if the chain is intact."""
    prev_hash = GENESIS
    for i, e in enumerate(entries):
        if e.seq != i or e.prev_hash != prev_hash:
            return e.seq
        if e.hash != entry_hash(e.prev_hash, e.seq, e.ts, e.kind, e.payload):
            return e.seq
        prev_hash = e.hash
    return None
