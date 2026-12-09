"""What each published export said, one file per session in data/history/.

Written when a note is sent, next to the publish marker, and committed back
by the workflow. The next run reads the latest one: the 24-hour markets take
their prev from it (andra.snapshot_time), and a verb such as "turned" is
checked against the label it held (verifiers.claims.state_change).

data/history/YYYY-MM-DD.json:
  {"date": ..., "export_at": ...,
   "series": {key: {"last", "as_of", "snapshot_at"}},
   "labels": {"risk_barometer": "Neutral", "curve.move_type": ..., ...}}
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

HISTORY = Path(__file__).resolve().parent.parent / "data" / "history"

ROW_BLOCKS = ("us_equity", "sectors", "factors", "europe", "apac", "americas", "emea",
              "treasury_curve", "breakevens", "global_sovereigns", "credit", "fx",
              "commodities", "volatility", "digital")


def labels(facts: dict) -> dict[str, str]:
    """The pack's state labels, by path: what a verb of a change of state
    ("turned", "flipped", "moved into") can only be said of."""
    out = {}
    rb = facts.get("risk_barometer") or {}
    if rb.get("label"):
        out["risk_barometer"] = rb["label"]
    cur = facts.get("curve") or {}
    if cur.get("move_type"):
        out["curve.move_type"] = cur["move_type"]
    for name in ("2s10s", "5s30s", "3m10y"):
        bp = (cur.get(name) or {}).get("bp")
        if bp is not None:
            out[f"curve.{name}"] = "inverted" if bp < 0 else "positive"
    for t in facts.get("technicals") or []:
        for ma in ("ma50", "ma200"):
            pct = t.get(f"vs_{ma}_pct")
            if pct:
                out[f"technicals.{t['key']}.vs_{ma}"] = "above" if pct > 0 else "below"
        if t.get("ma50_above_ma200") is not None:
            out[f"technicals.{t['key']}.ma50_vs_ma200"] = (
                "above" if t["ma50_above_ma200"] else "below")
        streak = t.get("streak_sessions")
        if streak:
            out[f"technicals.{t['key']}.streak"] = "up" if streak > 0 else "down"
    return out


def entry(facts: dict) -> dict:
    series = {}
    for b in ROW_BLOCKS:
        for r in facts.get(b) or []:
            if r.get("key") and r.get("last") is not None:
                series[r["key"]] = {"last": r["last"], "as_of": r.get("as_of") or r.get("date"),
                                    "snapshot_at": r.get("snapshot_at")}
    for p in (facts.get("fx_analysis") or {}).get("pairs") or []:
        if p.get("key") and p.get("last") is not None and p["key"] not in series:
            series[p["key"]] = {"last": p["last"], "as_of": p.get("as_of"),
                                "snapshot_at": p.get("snapshot_at")}
    return {"date": facts["date"], "export_at": facts.get("export_at"),
            "series": series, "labels": labels(facts)}


def record(facts: dict, folder: Path | None = None) -> Path:
    folder = folder or HISTORY
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / f"{facts['date']}.json"
    f.write_text(json.dumps(entry(facts), ensure_ascii=False, indent=1, sort_keys=True),
                 encoding="utf-8")
    return f


def previous(date: dt.date, folder: Path | None = None) -> dict | None:
    """The latest export recorded for a session before `date`."""
    files = sorted(f for f in (folder or HISTORY).glob("????-??-??.json")
                   if f.stem < date.isoformat())
    return json.loads(files[-1].read_text(encoding="utf-8")) if files else None
