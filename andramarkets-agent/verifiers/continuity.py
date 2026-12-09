"""Continuity between two consecutive exports: the prev of each series today
is the last the export before it published.

Only a prev of the same day as that last is compared (prev_as_of; packs from
before 8 December 2026 have none, and a series that printed nothing new
since, a holiday or a close still late, is then left out). Every other
difference is listed with the series' prev_basis, the reason the export
gives for it; a difference with no reason is a break the next export must
not repeat.
"""
from __future__ import annotations

import math

from andra import history


def _rows(facts: dict) -> dict[str, dict]:
    out = {r["key"]: r for b in history.ROW_BLOCKS for r in facts.get(b) or []
           if r.get("key")}
    for p in (facts.get("fx_analysis") or {}).get("pairs") or []:
        out.setdefault(p["key"], p)
    return out


def breaks(before: dict, after: dict) -> list[dict]:
    """`before` is the earlier export's fact pack or its data/history entry."""
    published = before["series"] if "series" in before else history.entry(before)["series"]
    out = []
    for key, r in sorted(_rows(after).items()):
        b = published.get(key)
        if not b or b.get("last") is None or r.get("prev") is None:
            continue
        if r.get("prev_as_of"):
            if r["prev_as_of"] != b.get("as_of"):
                continue                   # another day's close
        elif (r.get("as_of") or r.get("date")) == b.get("as_of"):
            continue                       # nothing new printed since
        if math.isclose(float(r["prev"]), float(b["last"]), rel_tol=1e-9, abs_tol=1e-12):
            continue
        out.append({"key": key, "published_last": b["last"], "published_as_of": b.get("as_of"),
                    "prev": r["prev"], "prev_basis": r.get("prev_basis")})
    return out
