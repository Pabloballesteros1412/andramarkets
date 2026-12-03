"""What the four verifiers share: the failure record, the key series, and
the reading of a fact pack (its rows by instrument key)."""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass

# The series a wrong figure cannot be published for. A failure of the
# freshness, cross-source or consistency checks on one of these holds the note.
KEY_SERIES = ("spx", "ndx", "dji", "rut", "vix", "wti", "brent", "gold", "dxy",
              "eurusd", "usdjpy", "ust2y", "ust10y")

# Fact-pack blocks that hold one row per instrument.
ROW_BLOCKS = ("us_equity", "sectors", "factors", "europe", "apac", "americas",
              "emea", "treasury_curve", "breakevens", "global_sovereigns",
              "credit", "fx", "commodities", "volatility", "digital")
EQUITY_BLOCKS = ("apac", "europe", "emea", "us_equity", "americas")

FRESHNESS, CROSS_SOURCE, CONSISTENCY, CLAIMS = (
    "freshness", "cross_source", "consistency", "claims")


@dataclass
class Failure:
    verifier: str            # freshness | cross_source | consistency | claims
    check: str               # the rule that failed, e.g. "fx_direction"
    message: str             # what is wrong, in one sentence
    section: str = ""        # note section, or path in the fact pack
    sentence: str = ""       # the sentence of the note, when there is one
    expected: str = ""       # what the fact pack says
    found: str = ""          # what was written or stored
    series: str = ""         # instrument key, when one is involved
    severity: str = "error"  # error | suspect | warn | info

    @property
    def key_series(self) -> bool:
        return self.series in KEY_SERIES

    def as_dict(self) -> dict:
        return {**asdict(self), "key_series": self.key_series}


def rows_by_key(facts: dict) -> dict[str, dict]:
    """Every instrument row of the pack, by key, with its block."""
    out = {}
    for b in ROW_BLOCKS:
        for r in facts.get(b) or []:
            if isinstance(r, dict) and r.get("key"):
                out.setdefault(r["key"], {**r, "block": b})
    return out


def row_date(r: dict) -> str | None:
    return r.get("as_of") or r.get("date")


def of_session(r: dict, facts: dict) -> bool:
    """True when the row's print is the session's own."""
    return not r.get("off_session") and (row_date(r) or facts.get("date")) == facts.get("date")


def not_of_session(facts: dict) -> set[str]:
    """Keys whose print is not from the session reported on, whatever the
    reason: a market without a session, or a figure pending or late. (A row's
    off_session flag now says only the first; its data_status the rest.)"""
    out = set(facts.get("series_off_session") or []) | set(
        facts.get("series_not_yet_published") or []) | set(
        facts.get("series_pending") or []) | set(facts.get("series_late") or [])
    out |= {k for k, r in rows_by_key(facts).items()
            if r.get("off_session") or (row_date(r) and row_date(r) != facts.get("date"))}
    return out


def session_date(facts: dict) -> dt.date:
    return dt.date.fromisoformat(facts["date"])
