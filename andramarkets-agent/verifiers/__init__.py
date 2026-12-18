"""The gate between writing and publishing.

    A  freshness      every figure is dated, and nothing from another day is
                      used as the session's move
    B  cross_source   the key series against a second source, and against
                      each other
    C  consistency    one moving average per instrument, stored precision,
                      dollar returns
    D  claims         every sentence of the note against the fact pack

run_daily.py runs A, B and C on the fact pack before the model is called and
D on the note after it. A failure of A, B or C on a key series holds the
note: nothing is composed, sent or published, and verification_report.json
says why. A sentence whose claim still fails after two rewrites is taken out
of the note (drop_sentences); only one that cannot be taken out (the
headline, or a section's last sentence) still holds it.
"""
from __future__ import annotations

import datetime as dt
import os
import time

from . import claims, consistency, crosscheck, freshness
from .common import (CLAIMS, CONSISTENCY, CROSS_SOURCE, FRESHNESS, KEY_SERIES,
                     ROW_BLOCKS, Failure)

__all__ = ["Failure", "KEY_SERIES", "verify_facts", "verify_note", "blocking",
           "accepted_series", "build_report", "summary", "drop_sentences"]


def accepted_series() -> set[str]:
    """Series a person has reviewed and released (ANDRA_ACCEPT_SUSPECT, a
    comma-separated list of keys, set from the manual workflow's `accept`)."""
    return {k.strip().lower() for k in os.getenv("ANDRA_ACCEPT_SUSPECT", "").split(",")
            if k.strip()}


def verify_facts(facts: dict, second: dict | None = None,
                 now: dt.datetime | None = None, settled: dict | None = None) -> dict:
    """A, B and C on the fact pack. Adds to the pack: series_status and
    each row's market_status and data_status (freshness.stamp_status), and
    suspect = true on every row the cross-check could not stand behind (unless
    the series was accepted). `second` is the second source's closes by key,
    {} when it could not be read, None when it was not asked for; `settled`
    the exchange's settlements for crude (andra/settlements.py)."""
    t0 = time.monotonic()
    accepted = accepted_series()
    freshness.stamp_status(facts, now)
    a = freshness.verify(facts, now)
    b, detail = crosscheck.verify(facts, second, settled)
    c = consistency.verify(facts)
    b = [f for f in b if f.series not in accepted]
    flagged = {f.series for f in b if f.series}
    for block in ROW_BLOCKS:
        for r in facts.get(block) or []:
            if isinstance(r, dict) and r.get("key") in flagged:
                r["suspect"] = True

    def status(found):
        return "failed" if any(f.severity == "error" for f in found) else "passed"

    if b:
        cross = "suspect"
    elif second is None:
        cross = "passed"          # coherence checks only
    elif not second:
        cross = "unavailable"
    else:
        cross = "passed"
    return {
        "failures": a + b + c,
        "status": {FRESHNESS: status(a), CROSS_SOURCE: cross, CONSISTENCY: status(c)},
        "second_source": {"name": "etf",
                          "state": ("not_requested" if second is None else
                                    "unavailable" if not second else "read"),
                          "series": detail},
        "accepted": sorted(accepted),
        "seconds": round(time.monotonic() - t0, 2),
    }


def verify_note(content: dict, facts: dict) -> list[Failure]:
    """D on the note."""
    return claims.verify(content, facts)


def drop_sentences(content: dict, failures: list[Failure]) -> tuple[dict, list[dict]]:
    """The note without the sentences that still fail the claim check.

    From 15 to 17 December 2026 the note was held four evenings running on
    one or two sentences left after the rewrites, true errors of the model
    and false alarms of the check alike. A sentence that fails is now taken
    out and the rest goes out. The headline is never cut, nor a section's
    last sentence: those failures stay and hold the note."""
    out, dropped = dict(content), []
    for f in failures:
        sec, sent = f.section, (f.sentence or "").strip()
        v = out.get(sec)
        if not sent or sec == "headline" or not v:
            continue
        if isinstance(v, list):
            items = [str(i) for i in v]
            hit = next((i for i, x in enumerate(items) if sent in x), None)
            if hit is None:
                continue
            rest = " ".join(items[hit].replace(sent, "").split())
            new = items[:hit] + ([rest] if rest else []) + items[hit + 1:]
            if not new:
                continue
            out[sec] = new
        else:
            text = str(v)
            if sent not in text:
                continue
            paras = [" ".join(p.replace(sent, "").split()) if sent in p else p
                     for p in text.split("\n\n")]
            paras = [p for p in paras if p.strip()]
            if not paras:
                continue
            out[sec] = "\n\n".join(paras)
        dropped.append({"section": sec, "sentence": sent, "check": f.check,
                        "message": f.message})
    return out, dropped


def blocking(failures: list[Failure]) -> list[Failure]:
    """The failures that hold the note: A, B or C on a key series."""
    return [f for f in failures if f.verifier != CLAIMS and f.key_series
            and f.severity in ("error", "suspect")]


def summary(checked: dict, claim_failures: list[Failure], retries: int,
            held: bool, seconds: float) -> dict:
    """The manifest's verification block. A warning (severity "warn": a
    reading written as fact) does not fail the claim check or hold the note;
    it is listed under warnings."""
    counts: dict[str, int] = {}
    for f in checked["failures"] + claim_failures:
        counts[f.verifier] = counts.get(f.verifier, 0) + 1
    warnings = [f for f in claim_failures if f.severity == "warn"]
    return {
        "verifiers": {**checked["status"],
                      CLAIMS: ("failed" if len(claim_failures) > len(warnings)
                               else "passed")},
        "warnings": [{"check": f.check, "section": f.section, "sentence": f.sentence,
                      "message": f.message} for f in warnings],
        "failures": counts,
        "retries": retries,
        "held": held,
        "second_source": checked["second_source"]["state"],
        "suspect_series": sorted({f.series for f in checked["failures"]
                                  if f.severity == "suspect" and f.series}),
        "accepted_series": checked["accepted"],
        "seconds": round(seconds, 2),
    }


def build_report(date: str, checked: dict, claim_failures: list[Failure],
                 retries: int, held: bool, reason: str, seconds: float) -> dict:
    """verification_report.json: every failure with where it is, the sentence,
    what the pack says and what was found."""
    return {
        "date": date,
        "held": held,
        "reason": reason,
        **summary(checked, claim_failures, retries, held, seconds),
        "second_source_detail": checked["second_source"],
        "failures": [f.as_dict() for f in checked["failures"] + claim_failures],
    }
