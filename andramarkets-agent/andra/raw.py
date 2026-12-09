"""What each source answered, and when: proof of the data a run had.

Every response a series is read from is recorded as it arrives: the request
(never a key), the UTC time it was received, the SHA-256 and size of the
response as received, and its last observations. The full responses are not
kept (a year of them would be gigabytes in the repository); the hash proves
which one it was when the source still serves it, and the last observations
show what it held for the session.

data/raw/YYYY-MM-DD/sources.jsonl, one line per series and response, written
at the end of the data step and committed back by the workflow.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import threading
from pathlib import Path

import pandas as pd

RAW = Path(__file__).resolve().parent.parent / "data" / "raw"
TAIL = 3

_lock = threading.Lock()
_seen: list[dict] = []


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _tail(obs) -> list:
    if obs is None:
        return []
    s = pd.Series(obs).dropna().tail(TAIL)
    return [[(i.isoformat() if hasattr(i, "isoformat") else str(i)), float(v)]
            for i, v in s.items()]


def capture(key: str, source: str, request: str, body, observations=None,
            received_at: str | None = None, **extra) -> None:
    """Record one response. `body` is the response as received (bytes or
    text), or for a client library the data it handed back, serialised;
    `observations` the series read from it."""
    if isinstance(body, str):
        body = body.encode("utf-8")
    row = {"key": key, "source": source, "request": request,
           "received_at": received_at or _now(),
           "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
           "last": _tail(observations), **extra}
    with _lock:
        _seen.append(row)


def frame_body(df: pd.DataFrame | pd.Series | None, meta: dict | None = None) -> bytes:
    """A client library's answer as text, for its hash."""
    text = "" if df is None else df.to_csv()
    if meta:
        text += json.dumps(meta, sort_keys=True, default=str)
    return text.encode("utf-8")


def write(day: dt.date, folder: Path | None = None) -> Path | None:
    """Writes what was recorded since the last write, and forgets it."""
    with _lock:
        rows, _seen[:] = list(_seen), []
    if not rows:
        return None
    out = (folder or RAW) / day.isoformat()
    out.mkdir(parents=True, exist_ok=True)
    f = out / "sources.jsonl"
    with f.open("a", encoding="utf-8") as fh:
        for r in sorted(rows, key=lambda r: (r["key"], r["received_at"])):
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    return f
