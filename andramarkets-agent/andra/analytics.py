"""Market read derived from the MarketFrame.

Everything the note asserts in prose has to be derivable here. The language
model writes; it does not calculate and it does not estimate.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import MarketFrame
from .futures import month_name
from .settlements import CHANGE_TOL, LEVEL_TOL
from .universe import BLOCKS, all_instruments, fx_only_keys

# (key, field, sign). Sign is +1 when a rise means risk appetite.
BAROMETER = [
    ("spx", "chg", +1), ("rut", "chg", +1), ("vix", "chg", -1),
    ("hyg", "chg", +1), ("lqd", "chg", +1), ("gold", "chg", -1),
    ("dxy", "chg", -1), ("usdjpy", "chg", +1), ("copper", "chg", +1),
    ("btc", "chg", +1), ("emb", "chg", +1), ("move", "chg", -1),
]

LABELS = [(-2.0, "Sharp risk off"), (-1.0, "Risk off"), (-0.35, "Defensive"),
          (0.35, "Neutral"), (1.0, "Constructive"), (2.0, "Risk on"),
          (99.0, "Stretched risk on")]


def _rounder(exact: bool):
    """round, or the value as computed when the unrounded pack is asked for
    (fact_pack keeps it under "calc"; what is shown is rounded once, last)."""
    return (lambda x, n=0: x) if exact else round


def risk_barometer(mf: MarketFrame, exact: bool = False) -> dict:
    rnd = _rounder(exact)
    pts, detail = [], []
    for key, field, sign in BAROMETER:
        v = mf.get(key, field)
        if v is None or key not in mf.px:
            continue
        hist = mf.px[key].pct_change().dropna().tail(252) * 100
        sd = float(hist.std()) if len(hist) > 30 else None
        if not sd:
            continue
        z = float(np.clip(sign * v / sd, -3, 3))
        pts.append(z)
        detail.append({"component": key, "contribution": rnd(z, 2)})
    score = float(np.mean(pts)) if pts else 0.0
    return {"score": rnd(score, 2),
            "label": next(l for u, l in LABELS if score < u),
            "n": len(pts),
            "pos": round((score + 3) / 6 * 100, 1),
            "ticks": [{"pos": round((i + 3) / 6 * 100, 1), "mid": i == 0}
                      for i in range(-3, 4)],
            "detail": sorted(detail, key=lambda d: d["contribution"])}


def breadth(mf: MarketFrame, block: str = "watchlist", exact: bool = False) -> dict:
    rnd = _rounder(exact)
    d = mf.block(block)
    if d.empty:
        return {"advancers": 0, "decliners": 0, "unchanged": 0,
                "ratio": None, "dispersion": 0.0}
    adv = int((d["chg"] > 0.05).sum())
    dec = int((d["chg"] < -0.05).sum())
    return {"advancers": adv, "decliners": dec,
            "unchanged": int(len(d) - adv - dec),
            "ratio": rnd(adv / dec, 2) if dec else None,
            "dispersion": rnd(float(d["chg"].std()), 2)}


def _day(mf: MarketFrame, key: str) -> str | None:
    """The date of the instrument's own last print."""
    return str(mf.snap.at[key, "date"]) if key in mf.snap.index else None


def curve(mf: MarketFrame, exact: bool = False) -> dict:
    """Levels and slopes as last printed. The session's shift, its move type
    and each slope's delta only when every tenor involved printed for the
    session reported on: FRED publishes after the close, and on 30 November
    and 1 December 2026 the previous day's changes went out as the day's."""
    rnd = _rounder(exact)
    target = mf.asof.isoformat()
    lvl = lambda k: mf.get(k, "last")   # noqa: E731
    d1 = lambda k: mf.get(k, "chg")     # noqa: E731
    live = lambda k: _day(mf, k) == target   # noqa: E731
    out: dict = {}
    for name, short, long in (("2s10s", "ust2y", "ust10y"),
                              ("5s30s", "ust5y", "ust30y"),
                              ("3m10y", "ust3m", "ust10y")):
        a, b = lvl(short), lvl(long)
        if a is not None and b is not None:
            both = live(short) and live(long)
            out[name] = {"bp": rnd((b - a) * 100, 1),
                         "delta": (rnd((d1(long) or 0) - (d1(short) or 0), 1)
                                   if both else None),
                         "as_of": min(_day(mf, short), _day(mf, long))}
            if _day(mf, short) != _day(mf, long):
                out[name]["mixed_dates"] = True
    tenors = [k for k in ("ust2y", "ust5y", "ust10y", "ust30y") if lvl(k) is not None]
    out["level"] = {k: lvl(k) for k in tenors}
    out["shift"] = {k: rnd(d1(k), 1) for k in tenors if d1(k) is not None and live(k)}
    days = {_day(mf, k) for k in tenors}
    if days:
        out["as_of"] = min(days)
        if len(days) > 1:
            out["mixed_dates"] = True
    if out["shift"] and len(out["shift"]) == len(tenors):
        out["move_type"] = move_type([round(d1(k), 1) for k in tenors])
    return out


def move_type(v: list) -> str:
    """The curve's move from its daily changes in bp, short tenor first.

    Bull when every yield fell or held, bear when every yield rose or held,
    twist when the ends moved in opposite directions; steepening or flattening
    from the long end against the short. Every steepening was once labelled
    "bear steepening", so notes on days when all yields fell called the move
    bearish (13 notes between September and November 2026).
    """
    # Parallel: every tenor the same way, by about as much. A shift of 0, +1,
    # +1 and 0bp went out as "a parallel shift" on 3 December 2026.
    if all(x > 0 for x in v) or all(x < 0 for x in v):
        if max(v) - min(v) < 3:
            return "parallel shift"
    elif max(abs(x) for x in v) <= 1:
        return "little changed"
    shape = "steepening" if v[-1] > v[0] else "flattening"
    if all(x <= 0 for x in v):
        return f"bull {shape}"
    if all(x >= 0 for x in v):
        return f"bear {shape}"
    return f"twist {shape}"


def movers(mf: MarketFrame, block: str = "watchlist", n: int = 5) -> dict:
    d = mf.block(block).sort_values("chg", ascending=False)
    cols = ["name", "last", "chg", "ytd"]
    return {"leaders": d.head(n)[cols].reset_index().to_dict("records"),
            "laggards": d.tail(n)[cols].iloc[::-1].reset_index().to_dict("records")}


def fresh_extremes(mf: MarketFrame) -> dict:
    """The instruments whose close of the session is their 52-week high or
    low: last == high52 or last == low52 on the unrounded closes, and only
    for a print of the session reported on. Until 2 December 2026 a close
    within 0.5% of the extreme was listed as being at it."""
    target = mf.asof.isoformat()
    # The FX analysis's own pairs and policy rates are not part of the close
    # note's universe.
    s = mf.snap.drop(list(fx_only_keys()), errors="ignore")
    if s.empty:
        return {"highs": [], "lows": [], "as_of": target}
    s = s[s["date"] == target]
    return {"highs": s[s["last"] == s["high52"]]["name"].tolist()[:10],
            "lows": s[s["last"] == s["low52"]]["name"].tolist()[:10],
            "as_of": target}


# How every correlation in the pack is measured. Until 7 December 2026 the
# window was the last 60 rows of the forward-filled frame, whose calendar
# has weekends (crypto trades daily): 60 calendar days, 41 NYSE sessions,
# and every weekend a pair of zero returns.
CORR_LOOKBACK = 60
CORR_RULES = {
    "return_definition": "close-to-close percentage change between each market's own "
                         "consecutive sessions (rates: change in percentage points)",
    "missing_rule": "returns are paired by calendar date; a date on which either "
                    "market has no close is left out, never filled",
    "holiday_rule": "the window is the anchor's last sessions on its own calendar "
                    "(NYSE for the S&P 500; early closes count as sessions); a market "
                    "closed for a holiday contributes its next return, which spans "
                    "the holiday",
}


def session_returns(mf: MarketFrame, key: str, rate: bool = False) -> pd.Series:
    """The instrument's returns on its own sessions, indexed by date."""
    s = mf.closes(key)
    r = (s.diff() if rate else s.pct_change()).dropna()
    r.index = pd.DatetimeIndex(r.index).normalize()
    return r


def paired_returns(mf: MarketFrame, anchor: str, other: str, n: int = CORR_LOOKBACK,
                   rate: bool = False) -> pd.DataFrame:
    """The anchor's last n session returns and the other's return on the same
    dates: one row per date both printed."""
    a = session_returns(mf, anchor).tail(n)
    return pd.concat([a, session_returns(mf, other, rate)], axis=1, join="inner").dropna()


def pairing(j: pd.DataFrame) -> dict:
    """The pairs a correlation was measured on."""
    return {"count": int(len(j)), "start": j.index[0].date().isoformat(),
            "end": j.index[-1].date().isoformat()} if len(j) else {"count": 0}


def cross_correlation(mf: MarketFrame, keys: list[str], n: int = CORR_LOOKBACK) -> pd.DataFrame:
    """Pairwise correlations over the S&P 500's last n sessions, each market's
    returns on its own sessions."""
    keys = [k for k in keys if k in mf.px.columns]
    if not keys:
        return pd.DataFrame()
    r = pd.concat({k: session_returns(mf, k) for k in keys}, axis=1)
    if "spx" in r.columns:
        r = r[r["spx"].notna()]
    return r.tail(n).corr().round(2)


def horizon_matrix(mf: MarketFrame, keys: list[str]):
    cols = ["1D", "1W", "1M", "3M", "YTD"]
    fields = ["chg", "w1", "m1", "m3", "ytd"]
    rows, data = [], []
    for k in keys:
        if k not in mf.snap.index:
            continue
        rows.append(str(mf.snap.at[k, "name"]))
        data.append([float(mf.snap.at[k, f]) if pd.notna(mf.snap.at[k, f]) else 0.0
                     for f in fields])
    return rows, cols, data


# Equity regions in the order their sessions close in New York time: Asia
# first, then Europe and the Middle East, then the Americas.
REGIONS = [("Asia-Pacific", "apac"), ("Europe", "europe"),
           ("EMEA emerging", "emea"), ("United States", "us_equity"),
           ("Canada and Latin America", "americas")]


def _move(r, rnd=round) -> dict:
    return {"name": r["name"], "chg": rnd(float(r["chg"]), 3)}


def global_equities(mf: MarketFrame, exact: bool = False) -> dict:
    """Region by region: how many indices rose and fell, the average move,
    and the best and worst index. Only indices that printed for the session
    reported on count; the rest are listed as closed, which means a holiday
    or a close not yet available (off_session_reasons says which). The
    average is the simple mean of the counted indices' session changes;
    constituents lists every index of the region with the date of its print
    and whether it was counted."""
    rnd = _rounder(exact)
    target = mf.asof.isoformat()
    regions, every = [], []
    for label, block in REGIONS:
        d = mf.block(block)
        if d.empty:
            continue
        live = d[d["date"] == target]
        closed = d[d["date"] != target]["name"].tolist()
        row = {"region": label, "indices": int(len(live)), "closed": closed,
               "as_of": target if not live.empty else None,
               "constituents": [{"key": k, "name": r["name"], "as_of": r["date"],
                                 "counted": r["date"] == target}
                                for k, r in d.iterrows()]}
        if not live.empty:
            row.update({
                "advancers": int((live["chg"] > 0).sum()),
                "decliners": int((live["chg"] < 0).sum()),
                "average_chg": rnd(float(live["chg"].mean()), 3),
                "best": _move(live.loc[live["chg"].idxmax()], rnd),
                "worst": _move(live.loc[live["chg"].idxmin()], rnd),
            })
            every += live.reset_index().to_dict("records")
        regions.append(row)
    out = {"regions": regions,
           "advancers": sum(1 for r in every if r["chg"] > 0),
           "decliners": sum(1 for r in every if r["chg"] < 0),
           "as_of": target if every else None}
    if every:
        out["best"] = _move(max(every, key=lambda r: r["chg"]), rnd)
        out["worst"] = _move(min(every, key=lambda r: r["chg"]), rnd)
    return out


SPX_CORR_KEYS = ["sx5e", "stoxx600", "ftse", "nky", "hsi", "shcomp", "ibov", "tsx"]


def _spx_pairs(mf: MarketFrame, n: int) -> dict[str, pd.DataFrame]:
    if "spx" not in mf.px.columns:
        return {}
    out = {}
    for k in SPX_CORR_KEYS:
        if k in mf.px.columns and k in mf.snap.index:
            j = paired_returns(mf, "spx", k, n)
            if len(j) >= 20:
                out[k] = j
    return out


def spx_correlation(mf: MarketFrame, n: int = CORR_LOOKBACK, exact: bool = False) -> dict:
    """Correlation of the S&P 500's daily returns with each region's
    benchmark over the S&P 500's last n sessions, paired by date
    (CORR_RULES)."""
    out = {}
    for k, j in _spx_pairs(mf, n).items():
        c = j.iloc[:, 0].corr(j.iloc[:, 1])
        if pd.notna(c):
            out[str(mf.snap.at[k, "name"])] = _rounder(exact)(float(c), 2)
    return out


def spx_correlation_window(mf: MarketFrame, n: int = CORR_LOOKBACK) -> dict:
    """The sessions spx_correlation_60d is measured over: the intended
    lookback, the S&P 500 sessions it covers and, for each index, the dates
    actually paired."""
    if "spx" not in mf.px.columns:
        return {}
    idx = session_returns(mf, "spx").tail(n).index
    if not len(idx):
        return {}
    return {"start": idx[0].date().isoformat(), "end": idx[-1].date().isoformat(),
            "sessions": int(len(idx)), "as_of": idx[-1].date().isoformat(),
            "lookback_sessions": n, "calendar": "NYSE",
            "paired": {str(mf.snap.at[k, "name"]): pairing(j)
                       for k, j in _spx_pairs(mf, n).items()},
            **CORR_RULES}


# The relationships a note may call "usual": each over the anchor's last 60
# sessions, as spx_correlation_60d. The 7 December 2026 note said bitcoin
# broke "its usual positive beta to risk" and gold "its usual inverse
# relationship" with the dollar with no such figure in the pack.
CROSS_ASSET = (("btc", "spx", "Bitcoin vs S&P 500"), ("gold", "dxy", "Gold vs Dollar index"))


def cross_asset_correlation(mf: MarketFrame, n: int = CORR_LOOKBACK,
                            exact: bool = False) -> tuple[dict, dict]:
    """{name: correlation} and {name: the dates paired, the anchor}."""
    values, window = {}, {}
    for key, anchor, name in CROSS_ASSET:
        if key not in mf.px.columns or anchor not in mf.px.columns:
            continue
        j = paired_returns(mf, anchor, key, n)
        c = j.iloc[:, 0].corr(j.iloc[:, 1]) if len(j) >= 20 else float("nan")
        if pd.notna(c):
            values[name] = _rounder(exact)(float(c), 2)
            window[name] = {**pairing(j), "anchor": anchor, "lookback_sessions": n}
    return values, window


def sovereign_spreads(mf: MarketFrame, exact: bool = False) -> list[dict]:
    """The 10-year Treasury over each other 10-year sovereign, in basis
    points, and its change on the day. The change only when both yields
    printed for the session reported on; a spread across two dates is marked
    mixed_dates and carries no change."""
    rnd = _rounder(exact)
    target = mf.asof.isoformat()
    ust, d_ust = mf.get("ust10y", "last"), mf.get("ust10y", "chg")
    out = []
    for i in BLOCKS["sovereigns"]:
        lvl = mf.get(i.key, "last")
        if ust is None or lvl is None:
            continue
        d = mf.get(i.key, "chg")
        days = (_day(mf, "ust10y"), _day(mf, i.key))
        both = days[0] == target == days[1]
        row = {"name": f"UST 10-year over {i.name}",
               "bp": rnd((ust - lvl) * 100, 1),
               "delta": (rnd(d_ust - d, 1)
                         if both and d_ust is not None and d is not None else None),
               "as_of": min(days)}
        if days[0] != days[1]:
            row["mixed_dates"] = True
        out.append(row)
    return out


def central_banks(mf: MarketFrame, exact: bool = False) -> list[dict]:
    """Each policy rate, when it last moved and by how much (basis points),
    and its change over three months and the year to date."""
    rnd = _rounder(exact)
    out = []
    for i in BLOCKS["policy"]:
        if i.key == "fedlower" or i.key not in mf.px.columns:
            continue
        # The source's own observations: the filled frame repeats a rate
        # on later days, and its last date is then not an observation.
        s = mf.closes(i.key)
        if s.empty:
            continue
        moves = s.diff()
        moves = moves[moves.abs() > 1e-9]
        # By date, not by row: BIS series carry calendar days, not sessions.
        last = s.index[-1]
        ago = s[s.index <= last - pd.Timedelta(days=91)]
        before = s[s.index < pd.Timestamp(last.year, 1, 1)]
        out.append({
            "name": "Fed funds target range, upper bound" if i.key == "fedupper" else i.name,
            "rate": rnd(float(s.iloc[-1]), 3),
            "as_of": s.index[-1].date().isoformat(),
            "last_move_date": moves.index[-1].date().isoformat() if not moves.empty else None,
            "last_move_bp": rnd(float(moves.iloc[-1]) * 100, 1) if not moves.empty else None,
            "m3_bp": rnd(float(s.iloc[-1] - ago.iloc[-1]) * 100, 1) if not ago.empty else None,
            "ytd_bp": rnd(float(s.iloc[-1] - before.iloc[-1]) * 100, 1) if not before.empty else None,
        })
    return out


# The levels the desk view can name: each region's main benchmarks and the
# cross-asset markers.
TECH_KEYS = ["spx", "ndx", "rut", "stoxx600", "ftse", "nky", "hsi", "shcomp",
             "nifty", "ibov", "dxy", "gold", "wti", "btc"]


def _streak(s: pd.Series) -> int:
    """Sessions in a row the close has risen (+) or fallen (-)."""
    n = 0
    for x in np.sign(s.diff().dropna().values)[::-1]:
        if x == 0 or (n and np.sign(n) != x):
            break
        n += int(x)
    return n


def moving_averages(mf: MarketFrame, key: str) -> tuple[float | None, float | None]:
    """The 50- and 200-session averages of an instrument's own closes. The
    only place they are computed: the dollar index once carried two 50-day
    averages in one fact pack (102.38 and 102.71), one of them from the
    frame filled across other markets' holidays."""
    s = mf.closes(key)
    return (float(s.tail(50).mean()) if len(s) >= 50 else None,
            float(s.tail(200).mean()) if len(s) >= 200 else None)


def _span(s: pd.Series, n: int) -> dict:
    """First and last date, and number of sessions, of the last n closes."""
    w = s.tail(n)
    return {"start": w.index[0].date().isoformat(),
            "end": w.index[-1].date().isoformat(), "sessions": int(len(w))}


def technicals(mf: MarketFrame, exact: bool = False) -> list[dict]:
    """50- and 200-session moving averages, the 52-week range and the run of
    up or down sessions, from each instrument's own closes. The close, its
    date and the 52-week range are those of the instrument's row in the main
    sections (the snapshot), never a second reading; window gives the dates
    each average and the range are measured over, the session's close
    included."""
    rnd = _rounder(exact)
    out = []
    for k in TECH_KEYS:
        s = mf.closes(k)
        if len(s) < 200 or k not in mf.snap.index:
            continue
        row = mf.snap.loc[k]
        dec = max(int(row["dec"]), 2)
        last, hi, lo = float(row["last"]), float(row["high52"]), float(row["low52"])
        ma50, ma200 = moving_averages(mf, k)
        run = _streak(s)
        out.append({
            "key": k, "name": str(row["name"]), "last": rnd(last, dec),
            "as_of": str(row["date"]),
            "ma50": rnd(ma50, dec), "ma200": rnd(ma200, dec),
            "vs_ma50_pct": rnd(100 * (last / ma50 - 1), 2),
            "vs_ma200_pct": rnd(100 * (last / ma200 - 1), 2),
            "ma50_above_ma200": ma50 > ma200,
            "high52": rnd(hi, dec), "low52": rnd(lo, dec),
            "from_high52_pct": rnd(100 * (last / hi - 1), 2),
            "from_low52_pct": rnd(100 * (last / lo - 1), 2),
            "streak_sessions": run,
            # The run that ended when this one began, so "snapped a streak"
            # can be checked.
            "prior_streak_sessions": _streak(s.iloc[:len(s) - abs(run)]) if run else 0,
            "window": {"ma50": _span(s, 50), "ma200": _span(s, 200),
                       "range_52w": _span(s, 252)},
        })
    return out


# Each index's currency: the FX key, and True when it is quoted USD/xxx.
INDEX_FX = {
    "sx5e": ("eurusd", False), "stoxx600": ("eurusd", False), "dax": ("eurusd", False),
    "cac": ("eurusd", False), "ibex": ("eurusd", False), "mib": ("eurusd", False),
    "aex": ("eurusd", False), "bel20": ("eurusd", False), "ftse": ("gbpusd", False),
    "smi": ("usdchf", True), "omx": ("usdsek", True),
    "nky": ("usdjpy", True), "hsi": ("usdhkd", True), "shcomp": ("usdcny", True),
    "kospi": ("usdkrw", True), "sensex": ("usdinr", True), "nifty": ("usdinr", True),
    "asx": ("audusd", False), "twii": ("usdtwd", True), "sti": ("usdsgd", True),
    "jkse": ("usdidr", True), "klci": ("usdmyr", True), "nz50": ("nzdusd", False),
    "ibov": ("usdbrl", True), "mexbol": ("usdmxn", True), "tsx": ("usdcad", True),
    "bist": ("usdtry", True), "ta125": ("usdils", True), "jse": ("usdzar", True),
}


def usd_returns(mf: MarketFrame, exact: bool = False) -> list[dict]:
    """Each index's session move in dollars: the local move compounded with
    the currency's own move against the dollar that day. Only when both the
    index and its currency printed for the session reported on."""
    rnd = _rounder(exact)
    target = mf.asof.isoformat()
    out = []
    for k, (fx, inverted) in INDEX_FX.items():
        c, f = mf.get(k, "chg"), mf.get(fx, "chg")
        if (c is None or f is None or mf.snap.at[k, "date"] != target
                or mf.snap.at[fx, "date"] != target):
            continue
        # A rise in USD/xxx is a fall in xxx: 1 / (1 + f) - 1.
        ccy = (100 / (1 + f / 100) - 100) if inverted else f
        out.append({"key": k, "name": str(mf.snap.at[k, "name"]),
                    "chg_local": rnd(c, 3), "ccy_chg": rnd(ccy, 3),
                    "chg_usd": rnd(((1 + c / 100) * (1 + ccy / 100) - 1) * 100, 3),
                    "as_of": target,
                    "inputs": [{"key": k, "as_of": target}, {"key": fx, "as_of": target}]})
    return out


def factor_spreads(mf: MarketFrame, exact: bool = False) -> list[dict]:
    """Equal weight against cap weight, value against growth: the difference
    in their returns, in percentage points, over the session, one month and
    the year to date."""
    rnd = _rounder(exact)
    out = []
    for name, a, b in (("S&P 500 equal weight minus S&P 500", "rsp", "spx"),
                       ("Russell 1000 Value minus Growth", "iwd", "iwf")):
        row = {"name": name}
        for f in ("chg", "m1", "ytd"):
            x, y = mf.get(a, f), mf.get(b, f)
            row[f] = rnd(x - y, 3) if x is not None and y is not None else None
        if any(row[f] is not None for f in ("chg", "m1", "ytd")):
            row["inputs"] = [{"key": k, "as_of": _day(mf, k)} for k in (a, b)]
            row["as_of"] = min(i["as_of"] for i in row["inputs"])
            out.append(row)
    return out


# ---------------------------------------------------------------- rounding
# One rule for every figure in a fact pack, applied once, last: prices to 2
# decimals (currency pairs to 4), percentages to 2, basis points to 1. The
# packs of 30 November and 1 December 2026 carried 4.999999999999982 and
# 295.1600036621094.
BP_FIELDS = {"bp", "delta", "last_move_bp", "m3_bp", "ytd_bp", "d1_bp", "w1_bp",
             "m1_bp"}
PRICE_FIELDS = {"last", "prev", "ma50", "ma200", "high52", "low52", "high_1m",
                "low_1m", "high_52w", "low_52w", "value"}
MOVE_FIELDS = {"chg", "ytd", "w1", "m1", "m3", "d1"}
_META = {i.key: i for i in all_instruments()}
FX_KEYS = {i.key for b in ("fx", "fx_more", "fx_local") for i in BLOCKS[b]} - {"dxy"}
# Prices stored to 4 decimals: currencies, and XRP, which at 2 showed 0.95
# for 0.9465 in the 2 December 2026 pack.
FOUR_DECIMALS = FX_KEYS | {"xrp"}


def decimals(field: str, unit: str = "px", fx: bool = False, parent: str = "") -> int:
    """How many decimals a figure of the fact pack is stored with. `unit`
    and `fx` are those of the instrument the figure belongs to."""
    if field in BP_FIELDS or parent == "shift" or (unit == "pct" and field in MOVE_FIELDS):
        return 1
    if field in PRICE_FIELDS and fx:
        return 4
    return 2


def round_facts(o, unit: str = "px", fx: bool = False, field: str = "", parent: str = ""):
    """The fact pack with every figure at its stored precision. The calendar
    is left as read: its figures are quoted from the source's own text."""
    if isinstance(o, dict):
        ins = _META.get(o.get("key")) if isinstance(o.get("key"), str) else None
        if ins:
            unit, fx = ins.unit, ins.key in FOUR_DECIMALS
        return {k: v if k in ("calendar", "calc", "methodology")
                else round_facts(v, unit, fx, k, field) for k, v in o.items()}
    if isinstance(o, list):
        return [round_facts(v, unit, fx, field, parent) for v in o]
    if isinstance(o, float):
        return round(o, decimals(field, unit, fx, parent)) + 0.0   # never -0.0
    return o


# Figures that place a mark on a chart, not market values.
_NOT_CALC = {"calendar", "ticks", "pos", "calc", "methodology"}


def calc_of(o):
    """The figures of an unrounded pack, by the same path as the pack: a list
    of rows becomes a dict by key (or name, or region). Only computed values
    (floats); dates, names, counts and flags stay in the pack itself."""
    if isinstance(o, dict):
        out = {k: calc_of(v) for k, v in o.items() if k not in _NOT_CALC}
        return {k: v for k, v in out.items() if v not in (None, {})}
    if isinstance(o, list):
        out = {}
        for i, v in enumerate(o):
            got = calc_of(v) if isinstance(v, dict) else None
            if got:
                out[str(v.get("key") or v.get("name") or v.get("region") or i)] = got
        return out
    if isinstance(o, float) and o == o:
        return o
    return None


def methodology(mf: MarketFrame | None = None) -> dict:
    """How the figures of the pack are computed, in the pack itself. The
    parameters are read from the code's own constants."""
    out = {
        "rounding": {
            "rule": "Every figure is computed from unrounded values and rounded "
                    "once, for display. The unrounded value of each computed "
                    "figure is under calc, at the same path (rows by key or name).",
            "prices_decimals": 2, "fx_decimals": 4, "percent_decimals": 2,
            "basis_points_decimals": 1,
            "four_decimal_series": sorted(FOUR_DECIMALS),
            "note": "Yields are levels in percent, to 2 decimals as their "
                    "sources publish them; their changes are in basis points.",
        },
        "moving_averages": {
            "type": "simple arithmetic mean", "windows_sessions": [50, 200],
            "close_used": "the instrument's own daily closes (settlement for "
                          "futures), on its own sessions only: no value is "
                          "carried across another market's holiday",
            "includes_session_close": True,
            "dates": "technicals[].window gives the first and last date of each window",
        },
        "range_52w": {"window_sessions": 252, "includes_session_close": True,
                      "close_used": "daily closes, not intraday highs or lows"},
        "futures": {
            "reference_contract": "the delivery month the exchange lists as the "
                                  "reference, from its own rules: Brent, the month "
                                  "whose last trading day (the last UK business day of "
                                  "the second month before delivery) has not passed; "
                                  "WTI, last trading day three business days before "
                                  "the 25th of the month before delivery; natural "
                                  "gas, three business days before the delivery "
                                  "month; metals, grains and softs, the first month "
                                  "of the exchange's active cycle whose delivery has "
                                  "not started. Each row carries it as contract "
                                  "(exchange code, e.g. BZG27) and contract_month",
            "close": "the session's settlement of that contract",
            "previous_close": "the same contract's settlement of the previous "
                              "session (prev_basis settlement); when the previous "
                              "delivery published another value for it, that value "
                              "is in prev_published and prev_revised is true",
            "history": "longer windows (moving averages, 52-week range) use the "
                       "front-month series, which follows the reference contract",
            "settlement": "a read after the 18:00 New York reopen takes the "
                          "session's settlement, not the next trade date's price",
            "cross_check": f"WTI and Brent against the exchange's own published "
                           f"settlement of the same contract: more than "
                           f"{LEVEL_TOL}% (level) or {CHANGE_TOL} points (change) "
                           f"apart, or a settlement that cannot be read, holds "
                           f"the note",
        },
        "regional_averages": {
            "formula": "simple unweighted mean of the session change (%) of the "
                       "region's indices that printed for the session",
            "constituents": {label: [i.name for i in BLOCKS[block]]
                             for label, block in REGIONS},
            "counted": "global_equities.regions[].constituents says which were counted",
        },
        "sovereign_spreads": {"formula": "100 x (UST 10-year yield - local 10-year yield)",
                              "unit": "basis points",
                              "delta": "change in the spread on the session, only "
                                       "when both yields printed for it"},
        "curve_slopes": {"formula": "100 x (long yield - short yield)",
                         "unit": "basis points"},
        "extremes": "an instrument is listed only when its close of the session "
                    "equals its 52-week high or low (last == high52 or last == "
                    "low52, unrounded, same closes as its row)",
        "streaks": "sessions in a row the close rose (+) or fell (-), on the "
                   "instrument's own sessions",
        "usd_returns": "(1 + local change) x (1 + currency change against the "
                       "dollar) - 1, both of the session reported on",
        "factor_spreads": "difference of the two returns, in percentage points",
        "cross_asset_correlation_60d": "Pearson correlation of daily changes over the "
                                       "anchor's last 60 sessions (the S&P 500 for "
                                       "bitcoin, the dollar index for gold), paired as "
                                       "in spx_correlation_window",
        "previous_value": {
            "basis": "prev_basis: published (currencies and digital assets, which have "
                     "no official close: the value the previous delivery published, so "
                     "the change runs from one delivery to the next), settlement (a "
                     "future: the same contract's settlement of the previous session), "
                     "official_close (every other series: the market's close of its "
                     "previous session), daily_close (a currency or digital asset whose "
                     "previous delivery is not on record: the source's previous daily bar)",
            "date": "prev_date is the date of the previous value; prev_time its time, "
                    "with its zone, when on record, otherwise null",
            "revision": "prev_published is the value the previous delivery published "
                        "for prev_date when the official close differs from it, and "
                        "prev_revised says whether it differs",
            "series_id": "the series' own key, the same in every delivery",
        },
        "observation_time": "time is the source's own time of the print, with its zone "
                            "(time_basis observed); time_basis date_only when the source "
                            "gives only the session date; retrieved_at is when the "
                            "agent read it (UTC)",
        "spx_correlation_60d": "Pearson correlation of daily percentage changes "
                               "over the sessions in spx_correlation_window: "
                               + CORR_RULES["return_definition"] + "; "
                               + CORR_RULES["missing_rule"],
        "status": {
            "market_status": {"open": "the market held a session on the date reported on",
                              "holiday": "a weekday on which the market held no session",
                              "closed": "a day the market does not trade (its weekend)"},
            "data_status": {"available": "the row is the market's latest close: of "
                                         "the session, or of its last session "
                                         "before a holiday (as_of says which)",
                            "pending": "the market traded and its source publishes "
                                       "the figure later; the row is the prior print",
                            "late": "the market traded and the print should be "
                                    "there; the row is the prior print",
                            "missing": "no print at all (series_without_print)"},
            "off_session": "true only when the market held no session on the date "
                           "reported on; never used for pending or late data",
        },
        "timestamps": {"retrieved_at": "UTC time the source's response was received, per series",
                       "export_at": "UTC time this file was written",
                       "time": "the exchange's own timestamp of the print, where given"},
        "calendar": {"timezone": "event times are New York time (America/New_York); "
                                 "time_utc is the same instant in UTC",
                     "verified": "true when the date and time match the releasing "
                                 "body's own schedule (official_source), unchecked "
                                 "when that schedule could not be read or the body "
                                 "is not covered"},
    }
    if mf is not None and "contract" in mf.snap.columns:
        used = mf.snap["contract"].dropna()
        out["futures"]["contracts_used"] = {k: f"{v} ({month_name(v)})"
                                            for k, v in used.items()}
    return out


# Per row: fields added when the snapshot has them (a futures contract).
_ROW_OPTIONAL = ("contract", "contract_last", "contract_prev", "prev_source", "prev_date",
                 "prev_basis", "prev_published", "prev_revised", "series_id")
# Kept as null when unknown, so a reader can tell "no time" from "not asked".
_ROW_NULLABLE = ("prev_time",)


def fact_pack(mf: MarketFrame) -> dict:
    """The verified facts handed to the writer. Nothing else is admissible.

    Any figure that appears in the note must exist in this structure. That is
    the contract that makes the prose auditable.

    Built unrounded and rounded once, last (round_facts). The unrounded value
    of every computed figure is kept under "calc", by the same path.
    """
    target = mf.asof.isoformat()

    def blk(name, cols=("name", "last", "prev", "chg", "ytd", "high52", "low52",
                        "date", "time", "time_basis", "retrieved_at")):
        d = mf.block(name)
        if d.empty:
            return []
        rows = d[[c for c in cols + _ROW_OPTIONAL + _ROW_NULLABLE if c in d.columns]
                 ].reset_index().to_dict("records")
        for r in rows:
            for c in _ROW_OPTIONAL:
                if c in r and pd.isna(r[c]):
                    del r[c]
            for c in _ROW_NULLABLE:
                if c in r and pd.isna(r[c]):
                    r[c] = None
            if r.get("contract"):
                r["contract_month"] = month_name(r["contract"])
            # True when the print is not from the session reported on. The
            # verifiers then narrow it to "the market held no session" and
            # give the row its market_status and data_status
            # (verifiers.freshness.stamp_status).
            r["off_session"] = r["date"] != target
            # The date of the observation itself, under the name every
            # dated figure in the pack uses.
            r["as_of"] = r["date"]
        return rows

    blocks = {name: blk(name) for name in (
        "us_equity", "sectors", "factors", "europe", "apac", "americas", "emea", "curve",
        "breakevens", "sovereigns", "credit", "fx", "commodities", "volatility",
        "digital")}
    off = sorted(r["key"] for rows in blocks.values() for r in rows if r["off_session"])

    exact = {
        "date": target,
        "risk_barometer": risk_barometer(mf, exact=True),
        "breadth": breadth(mf, exact=True),
        "curve": curve(mf, exact=True),
        "movers": movers(mf),
        "extremes": fresh_extremes(mf),
        "us_equity": blocks["us_equity"], "sectors": blocks["sectors"],
        "factors": blocks["factors"], "factor_spreads": factor_spreads(mf, exact=True),
        "technicals": technicals(mf, exact=True),
        "europe": blocks["europe"], "apac": blocks["apac"],
        "americas": blocks["americas"], "emea": blocks["emea"],
        "global_equities": global_equities(mf, exact=True),
        "usd_returns": usd_returns(mf, exact=True),
        "spx_correlation_60d": spx_correlation(mf, exact=True),
        "spx_correlation_window": spx_correlation_window(mf),
        "cross_asset_correlation_60d": cross_asset_correlation(mf, exact=True)[0],
        "cross_asset_correlation_window": cross_asset_correlation(mf)[1],
        "treasury_curve": blocks["curve"], "breakevens": blocks["breakevens"],
        "global_sovereigns": blocks["sovereigns"],
        "sovereign_spreads": sovereign_spreads(mf, exact=True),
        "central_banks": central_banks(mf, exact=True),
        "credit": blocks["credit"], "fx": blocks["fx"],
        "commodities": blocks["commodities"], "volatility": blocks["volatility"],
        "digital": blocks["digital"],
        "series_without_print": mf.missing,
        "series_not_yet_published": getattr(mf, "stale", []),
        # Every row above whose own print date is not `date`.
        "series_off_session": off,
    }
    pack = round_facts(exact)
    pack["calc"] = calc_of(exact)
    pack["methodology"] = methodology(mf)
    return pack
