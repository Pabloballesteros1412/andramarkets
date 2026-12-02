"""B. Cross-check of the key series.

Against a second, independent source: Stooq's daily closes (free, no key).
Each key series is compared on the date of its own print, in level and in
change. A series outside tolerance is marked suspect: which of the two
sources is wrong cannot be known from here, so the note is held until
someone has looked.

And three checks that need no second source: WTI against Brent, the long
Treasury ETFs against the 10-year yield, and each change against its own
last and previous close.

On 1 December 2026 the pack held Brent at 92.00, down 3.83%, on a day it
closed at 94.79, up 4.81%, with WTI up 4.77% in the same pack.
"""
from __future__ import annotations

import datetime as dt
import io
import logging
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from andra.analytics import FX_KEYS, _META

from .common import CROSS_SOURCE, Failure, row_date, rows_by_key

log = logging.getLogger("andra.verify")

STOOQ_URL = "https://stooq.com/q/d/l/?s={symbol}&d1={start}&d2={end}&i=d"
STOOQ = {"spx": "^spx", "ndx": "^ndx", "dji": "^dji", "rut": "^rut", "vix": "^vix",
         "wti": "cl.f", "brent": "cb.f", "gold": "gc.f", "dxy": "dx.f",
         "eurusd": "eurusd", "usdjpy": "usdjpy", "ust2y": "2usy.b", "ust10y": "10usy.b"}

# (change, level). Change in percentage points and level in percent, or both
# in basis points for a yield. Indices have one official close. Futures and
# currencies trade around the clock, and two sources cut the day at different
# times, so they get more room; the VIX moves ten times as much as an index.
TOLERANCE = {"index": (0.3, 0.5), "round_the_clock": (0.6, 0.75),
             "vix": (2.5, 2.5), "yield": (6.0, 8.0)}
KIND = {"spx": "index", "ndx": "index", "dji": "index", "rut": "index", "vix": "vix",
        "wti": "round_the_clock", "brent": "round_the_clock", "gold": "round_the_clock",
        "dxy": "round_the_clock", "eurusd": "round_the_clock",
        "usdjpy": "round_the_clock", "ust2y": "yield", "ust10y": "yield"}

CRUDE_GAP = 3.0        # points between the WTI and Brent session changes
YIELD_MOVE, ETF_MOVE = 3.0, 0.25    # bp on the 10-year, % on TLT and IEF


# ----------------------------------------------------------- second source
def _stooq_one(symbol: str, start: dt.date, end: dt.date, timeout: int = 15) -> pd.Series:
    url = STOOQ_URL.format(symbol=urllib.request.quote(symbol),
                           start=start.strftime("%Y%m%d"), end=end.strftime("%Y%m%d"))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed https URL
        return parse_stooq(r.read().decode("utf-8", "replace"))


def parse_stooq(text: str) -> pd.Series:
    """Closes by date from a Stooq daily CSV (Date,Open,High,Low,Close,...).
    Anything else (its "No data" page, a quota notice) is an empty series."""
    if not text.lstrip().startswith("Date,"):
        return pd.Series(dtype=float)
    d = pd.read_csv(io.StringIO(text))
    if "Close" not in d.columns:
        return pd.Series(dtype=float)
    s = pd.Series(d["Close"].astype(float).values, index=pd.to_datetime(d["Date"]))
    return s.dropna().sort_index()


def fetch_second_source(asof: dt.date, keys=tuple(STOOQ)) -> dict[str, pd.Series]:
    """Each key series from Stooq, the last three weeks. A series that cannot
    be read is left out: the check then reports it as unavailable."""
    start = asof - dt.timedelta(days=21)
    # One request first: when the source cannot be reached at all (it timed
    # out on every series from GitHub's runners on 1 December 2026), the run
    # waits for one short timeout, not for thirteen long ones.
    try:
        first = _stooq_one(STOOQ[keys[0]], start, asof, timeout=8)
    except Exception as e:  # noqa: BLE001
        log.warning("Second source not reachable (%s): cross-check unavailable.", e)
        return {}

    def one(key):
        try:
            return key, _stooq_one(STOOQ[key], start, asof)
        except Exception as e:  # noqa: BLE001
            log.warning("Second source: %s (%s) not read: %s", key, STOOQ[key], e)
            return key, pd.Series(dtype=float)

    with ThreadPoolExecutor(max_workers=8) as pool:
        got = {keys[0]: first, **dict(pool.map(one, keys[1:]))}
    return {k: s for k, s in got.items() if not s.empty}


def compare(facts: dict, second: dict[str, pd.Series]) -> tuple[list[Failure], dict]:
    """The key series against the second source. Returns the failures and,
    per series, what was compared (for the report and the run log)."""
    rows, out, detail = rows_by_key(facts), [], {}
    for key, kind in KIND.items():
        r, s = rows.get(key), second.get(key)
        if r is None or r.get("last") is None:
            continue
        day = pd.Timestamp(row_date(r) or facts["date"])
        if s is None or day not in s.index:
            detail[key] = {"status": "unavailable"}
            continue
        upto = s[s.index <= day]
        last2 = float(upto.iloc[-1])
        prev2 = float(upto.iloc[-2]) if len(upto) > 1 else None
        tol_chg, tol_lvl = TOLERANCE[kind]
        if kind == "yield":
            lvl_gap = abs(r["last"] - last2) * 100
            chg2 = (last2 - prev2) * 100 if prev2 is not None else None
            unit = "bp"
        else:
            lvl_gap = abs(r["last"] / last2 - 1) * 100
            chg2 = (last2 / prev2 - 1) * 100 if prev2 else None
            unit = "%"
        chg_gap = abs(r["chg"] - chg2) if chg2 is not None and r.get("chg") is not None else None
        bad = lvl_gap > tol_lvl or (chg_gap is not None and chg_gap > tol_chg)
        detail[key] = {"status": "suspect" if bad else "passed",
                       "date": day.date().isoformat(),
                       "last": r["last"], "second_last": round(last2, 4),
                       "chg": r.get("chg"),
                       "second_chg": None if chg2 is None else round(chg2, 2)}
        if bad:
            out.append(Failure(
                CROSS_SOURCE, "second_source",
                f"{r['name']} differs from the second source by more than the "
                f"tolerance ({tol_chg} on the change, {tol_lvl} on the level, in "
                f"{'bp' if unit == 'bp' else 'points and percent'}).",
                section=f"{r['block']}[{key}]",
                expected=f"Stooq {day.date()}: last {last2:g}, change "
                         f"{'n/a' if chg2 is None else format(chg2, '+.2f')}{unit}",
                found=f"last {r['last']}, change {r.get('chg')}{unit}",
                series=key, severity="suspect"))
    return out, detail


# ------------------------------------------------- no second source needed
def coherence(facts: dict) -> list[Failure]:
    rows, session, out = rows_by_key(facts), facts["date"], []
    live = lambda k: (k in rows and rows[k].get("chg") is not None      # noqa: E731
                      and (row_date(rows[k]) or session) == session)

    if live("wti") and live("brent"):
        w, b = rows["wti"]["chg"], rows["brent"]["chg"]
        if abs(w - b) > CRUDE_GAP:
            for key in ("wti", "brent"):
                out.append(Failure(
                    CROSS_SOURCE, "wti_brent",
                    f"WTI ({w:+.2f}%) and Brent ({b:+.2f}%) moved {abs(w - b):.2f} "
                    f"points apart on the session: one of the two is wrong.",
                    section=f"commodities[{key}]",
                    expected=f"within {CRUDE_GAP} points of each other",
                    found=f"WTI {w:+.2f}%, Brent {b:+.2f}%", series=key,
                    severity="suspect"))

    if live("ust10y"):
        y = rows["ust10y"]["chg"]
        for etf in ("tlt", "ief"):
            if not live(etf):
                continue
            p = rows[etf]["chg"]
            # A bond's price falls when its yield rises.
            if abs(y) >= YIELD_MOVE and abs(p) >= ETF_MOVE and (y > 0) == (p > 0):
                out.append(Failure(
                    CROSS_SOURCE, "treasury_etf",
                    f"The 10-year yield moved {y:+.1f}bp and {rows[etf]['name']} "
                    f"({etf.upper()}) {p:+.2f}%: yield and price in the same direction.",
                    section="treasury_curve[ust10y]",
                    expected="yield and bond price in opposite directions",
                    found=f"10-year {y:+.1f}bp, {etf.upper()} {p:+.2f}%",
                    series="ust10y", severity="suspect"))

    for key, r in rows.items():
        last, prev, chg = r.get("last"), r.get("prev"), r.get("chg")
        if None in (last, prev, chg) or last != last or prev != prev or not prev:
            continue
        ins = _META.get(key)
        if ins is not None and ins.unit == "pct":
            want, tol, unit = (last - prev) * 100, 1.1, "bp"   # yields to 2 decimals
        else:
            step = 10.0 ** -(4 if key in FX_KEYS else 2)
            want, unit = (last / prev - 1) * 100, "%"
            tol = 0.011 + 100 * step / abs(prev)
        if abs(chg - want) > tol:
            out.append(Failure(
                CROSS_SOURCE, "change_arithmetic",
                f"{r['name']}: the change does not follow from the last and "
                f"previous close.", section=f"{r['block']}[{key}]",
                expected=f"{want:+.2f}{unit} from {prev} to {last}",
                found=f"{chg:+.2f}{unit}", series=key, severity="suspect"))
    return out


def verify(facts: dict, second: dict[str, pd.Series] | None) -> tuple[list[Failure], dict]:
    """`second` is None when the second source was not asked for (demo and
    replay runs): only the coherence checks run."""
    failures, detail = (compare(facts, second) if second is not None else ([], {}))
    return failures + coherence(facts), detail
