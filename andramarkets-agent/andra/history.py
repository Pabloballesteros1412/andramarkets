"""Every close the agent published, by session, series and contract.

Written after each delivery (run_daily) and committed with .last_published.
The next delivery reads it to say where its previous value comes from
(andra/data.prev_basis):

    currencies and digital assets   the change is measured from the value
                                    the previous delivery published
    every other series              the change is measured from the
                                    exchange's official close (a future's
                                    settlement) of the previous session; when
                                    that differs from what was published,
                                    the row says so (prev_published,
                                    prev_revised)

On 4 December 2026 gold went out at 3820.1, the last trade at 16:59; it
settled at 3783.3, and the 7 December export quoted that without saying it
differed from the 4 December delivery.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

HISTORY = Path(__file__).resolve().parent.parent / "data" / "history" / "published.csv"
FIELDS = ("date", "key", "contract", "close", "time")


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def published(key: str, day: dt.date, contract: str | None = None,
              path: Path | None = None) -> dict | None:
    """What was published for `key` on `day` (on `contract`, for a future):
    {date, contract, close (float), time}, or None."""
    for r in _read(path or HISTORY):
        if (r["key"], r["date"]) == (key, day.isoformat()) and (
                contract is None or r["contract"] == contract):
            return {**r, "close": float(r["close"]), "time": r.get("time") or None}
    return None


def record(rows: list[dict], day: dt.date, path: Path | None = None) -> int:
    """Keep the session's published closes: rows with key, last and, where
    they have one, contract and time. A session already kept is replaced,
    never repeated. Returns the rows written."""
    path = path or HISTORY
    kept = [r for r in _read(path) if r["date"] != day.isoformat()]
    new = [{"date": day.isoformat(), "key": r["key"], "contract": r.get("contract") or "",
            "close": repr(float(r["last"])), "time": r.get("time") or ""}
           for r in rows if r.get("last") is not None]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(kept + new, key=lambda r: (r["date"], r["key"])))
    return len(new)
