"""B. Cross-check of the key series.

Against a second reading: the exchange-traded fund that tracks each series.
The fund is a different instrument with its own price, so a wrong print on
the series (a stale bar, another contract, another day) shows as a gap
between the two session changes. A series outside tolerance is marked
suspect: which of the two is wrong cannot be known from here, so the note is
held until someone has looked. Both come from Yahoo, so this does not catch
Yahoo being wrong about everything at once.

Until 2 December 2026 the second source was Stooq's daily CSV. Stooq now
answers with a browser check instead of the file, and the cross-check read
nothing.

WTI and Brent are quoted on the exchange's reference contract
(andra/futures.py) and checked against the exchange's own settlement of that
contract (andra/settlements.py), a source independent of the vendor: more
than 0.5% apart on the close, or 0.3 points on the change, holds the note.
A settlement that cannot be read (ICE refused the runner with 403 Forbidden
on 15 December 2026, and no note went out) does not: crude goes out on the
vendor's close, marked unchecked in the verification report.

And three checks that need no second source: WTI against Brent, the long
Treasury ETFs against the 10-year yield, and each change against its own
last and previous close (exactly, on the unrounded values under calc).

On 1 December 2026 the pack held Brent at 92.00, down 3.83%, on a day it
closed at 94.79, up 4.81%, with WTI up 4.77% in the same pack.
"""
from __future__ import annotations

import datetime as dt
import logging
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from andra.analytics import FOUR_DECIMALS, _META
from andra.settlements import CHANGE_TOL, LEVEL_TOL

from .common import CROSS_SOURCE, Failure, row_date, rows_by_key

log = logging.getLogger("andra.verify")

# key -> (fund, points allowed between the two session changes). Measured on
# the 500 sessions to 2 December 2026: an index and its fund were within 0.2
# points on 99 days in 100, the dollar index within 0.4. Crude and gold settle
# earlier than the funds close at 16:00 New York and were 4 to 5 and 2.4
# points apart on the worst day in 100, so only a gross error shows there.
# Currencies, the VIX and yields have no fund that follows them day by day.
PROXY = {"spx": ("SPY", 0.75), "ndx": ("QQQ", 0.75), "dji": ("DIA", 0.75),
         "rut": ("IWM", 0.75), "dxy": ("UUP", 0.75),
         "wti": ("USO", 5.0), "brent": ("BNO", 5.0), "gold": ("GLD", 3.0)}

CRUDE_GAP = 3.0        # points between the WTI and Brent session changes
# WTI and Brent against the exchange's settlement of the same contract:
# percent between the two closes, points between the two session changes.
CONTRACT_KEYS = ("wti", "brent")
YIELD_MOVE, ETF_MOVE = 3.0, 0.25    # bp on the 10-year, % on TLT and IEF


# ----------------------------------------------------------- second source
def _proxy_one(symbol: str, start: dt.date, end: dt.date) -> pd.Series:
    """A fund's daily closes, dividends added back so that the day it pays
    one is not read as a fall."""
    import yfinance as yf
    t = yf.Ticker(symbol)
    h = t.history(start=start, end=end + dt.timedelta(days=1), interval="1d",
                  auto_adjust=True)
    s = h["Close"].astype(float)
    s.index = s.index.tz_localize(None).normalize()
    # In the evening Yahoo empties the day's bar and keeps the 16:00 close
    # in the metadata: read at 20:15 on 2 December 2026, no fund had a bar.
    meta = t.history_metadata or {}
    price, when = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    if price is not None and when and len(s) and pd.isna(s.iloc[-1]):
        day = pd.Timestamp(when, unit="s", tz="UTC").tz_convert("America/New_York")
        if day.tz_localize(None).normalize() == s.index[-1]:
            s.iloc[-1] = float(price)
    return s.dropna()


def fetch_second_source(asof: dt.date) -> dict[str, pd.Series]:
    """Each key series' fund, the last three weeks. One that cannot be read
    is left out: the check then reports it as unavailable."""
    start = asof - dt.timedelta(days=21)

    def one(key):
        try:
            return key, _proxy_one(PROXY[key][0], start, asof)
        except Exception as e:  # noqa: BLE001
            log.warning("Second source: %s (%s) not read: %s", key, PROXY[key][0], e)
            return key, pd.Series(dtype=float)

    with ThreadPoolExecutor(max_workers=8) as pool:
        got = dict(pool.map(one, PROXY))
    return {k: s for k, s in got.items() if not s.empty}


# ICE's formula for the dollar index: the weight of each rate in its log
# change. UUP paid its yearly distribution on 21 December 2026 (-2.62% at
# the open, not yet booked as a dividend by the vendor) and the fund check
# held the note three times on a dollar index that had moved -0.13%. With
# the rates taken at 16:00 New York, the formula's change was within 0.03
# points of the index at the median and 0.26 at most over the six months
# to December 2026. When the fund disagrees, the formula decides.
DXY_WEIGHTS = {"eurusd": -0.576, "usdjpy": 0.136, "gbpusd": -0.119,
               "usdcad": 0.091, "usdsek": 0.042, "usdchf": 0.036}
DXY_TOL = 0.4


def _dxy_from_rates(rows: dict) -> float | None:
    """The dollar index's session change (%) from its component rates; a
    rate missing from the pack (USD/SEK) counts as unchanged."""
    import math
    have = {k: rows[k]["chg"] for k in DXY_WEIGHTS
            if k in rows and rows[k].get("chg") is not None}
    if "eurusd" not in have:
        return None
    return sum(DXY_WEIGHTS[k] * math.log(1 + v / 100) for k, v in have.items()) * 100


def compare(facts: dict, second: dict[str, pd.Series]) -> tuple[list[Failure], dict]:
    """The key series against their funds, on the session change. Returns the
    failures and, per series, what was compared (for the report and the log)."""
    rows, out, detail = rows_by_key(facts), [], {}
    for key, (fund, tol) in PROXY.items():
        r, s = rows.get(key), second.get(key)
        if r is None or r.get("chg") is None:
            continue
        day = pd.Timestamp(row_date(r) or facts["date"])
        upto = s[s.index <= day] if s is not None else []
        if len(upto) < 2 or upto.index[-1] != day:
            detail[key] = {"status": "unavailable"}
            continue
        chg2 = (float(upto.iloc[-1]) / float(upto.iloc[-2]) - 1) * 100
        bad = abs(r["chg"] - chg2) > tol
        detail[key] = {"status": "suspect" if bad else "passed",
                       "date": day.date().isoformat(), "proxy": fund,
                       "chg": r["chg"], "second_chg": round(chg2, 2)}
        if bad and key == "dxy":
            est = _dxy_from_rates(rows)
            if est is not None and abs(r["chg"] - est) <= DXY_TOL:
                bad = False
                detail[key].update(status="passed", formula_chg=round(est, 2),
                                   note=f"{fund} disagreed; the index's own formula "
                                        f"from its component rates agreed")
        if bad:
            out.append(Failure(
                CROSS_SOURCE, "second_source",
                f"{r['name']} and the fund that tracks it ({fund}) moved more "
                f"than {tol} points apart on the session.",
                section=f"{r['block']}[{key}]",
                expected=f"{fund} {day.date()}: change {chg2:+.2f}%",
                found=f"change {r['chg']:+.2f}%",
                series=key, severity="suspect"))
    return out, detail


def settlement(facts: dict, settled: dict | None) -> tuple[list[Failure], dict]:
    """WTI and Brent against the exchange's own settlement of the same
    contract (andra/settlements.py): more than LEVEL_TOL percent apart on the
    close, or CHANGE_TOL points on the session change, and the series is
    suspect, as is a row with no reference contract. A settlement that could
    not be read, or a contract ICE has not settled, is a warning: crude goes
    out unchecked, marked so in detail."""
    rows, calc, out, detail = rows_by_key(facts), facts.get("calc") or {}, [], {}
    for key in CONTRACT_KEYS:
        r = rows.get(key)
        if r is None or r.get("chg") is None or row_date(r) != facts["date"]:
            continue
        exact = (calc.get(r["block"]) or {}).get(key) or r
        where, code = f"{r['block']}[{key}]", r.get("contract")
        got = (settled or {}).get(code) if code else None
        if got is None:
            why = ("no reference contract" if not code else
                   "the exchange's settlements could not be read" if not settled else
                   f"the exchange has no settlement for {code}")
            # No reference contract is a fault of the pack and holds the note;
            # ICE not answering, or not having settled, is not.
            held = not code
            detail[key] = {"status": "suspect" if held else "unchecked",
                           "contract": code, "reason": why}
            out.append(Failure(
                CROSS_SOURCE, "settlement",
                f"{r['name']}: {why}, so the close has not been checked against "
                f"a second source.", section=where,
                expected="the exchange's settlement of the reference contract",
                found=why, series=key, severity="suspect" if held else "warn"))
            continue
        s_chg = (got["settle"] / got["prev"] - 1) * 100
        level = abs(exact["last"] / got["settle"] - 1) * 100
        move = abs(exact["chg"] - s_chg)
        bad = level > LEVEL_TOL or move > CHANGE_TOL
        detail[key] = {"status": "suspect" if bad else "passed", "contract": code,
                       "last": r["last"], "settle": got["settle"],
                       "level_gap_pct": round(level, 3), "chg": r["chg"],
                       "settle_chg": round(s_chg, 2), "chg_gap_points": round(move, 3)}
        if bad:
            out.append(Failure(
                CROSS_SOURCE, "settlement",
                f"{r['name']} ({code}) is {level:.2f}% from the exchange's settlement "
                f"and its change {move:.2f} points from it (limits {LEVEL_TOL}% "
                f"and {CHANGE_TOL} points).", section=where,
                expected=f"settlement {got['settle']:.2f}, change {s_chg:+.2f}%",
                found=f"{r['last']}, change {r['chg']:+.2f}%",
                series=key, severity="suspect"))
    return out, detail


# ------------------------------------------------- no second source needed
def coherence(facts: dict) -> list[Failure]:
    rows, session, out = rows_by_key(facts), facts["date"], []
    calc = facts.get("calc") or {}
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
        exact = (calc.get(r["block"]) or {}).get(key) or {}
        if all(isinstance(exact.get(f), float) for f in ("last", "prev", "chg")):
            # From the unrounded values: no margin for rounding.
            last, prev, chg, tol = exact["last"], exact["prev"], exact["chg"], 1e-6
            rate = ins is not None and ins.unit == "pct"
            want = (last - prev) * 100 if rate else (last / prev - 1) * 100
            unit = "bp" if rate else "%"
        elif ins is not None and ins.unit == "pct":
            want, tol, unit = (last - prev) * 100, 1.1, "bp"   # yields to 2 decimals
        else:
            step = 10.0 ** -(4 if key in FOUR_DECIMALS else 2)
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


def verify(facts: dict, second: dict[str, pd.Series] | None,
           settled: dict | None = None) -> tuple[list[Failure], dict]:
    """`second` is None when the second source was not asked for (demo and
    replay runs): only the coherence checks run. `settled` is the exchange's
    settlements for crude, None when they could not be read."""
    failures, detail = (compare(facts, second) if second is not None else ([], {}))
    if second is not None:
        more, found_ = settlement(facts, settled)
        failures += more
        for key, found in found_.items():
            detail.setdefault(key, {})["settlement"] = found
    return failures + coherence(facts), detail
