"""Market read derived from the MarketFrame.

Everything the note asserts in prose has to be derivable here. The language
model writes; it does not calculate and it does not estimate.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import MarketFrame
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


def risk_barometer(mf: MarketFrame) -> dict:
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
        detail.append({"component": key, "contribution": round(z, 2)})
    score = float(np.mean(pts)) if pts else 0.0
    return {"score": round(score, 2),
            "label": next(l for u, l in LABELS if score < u),
            "n": len(pts),
            "pos": round((score + 3) / 6 * 100, 1),
            "ticks": [{"pos": round((i + 3) / 6 * 100, 1), "mid": i == 0}
                      for i in range(-3, 4)],
            "detail": sorted(detail, key=lambda d: d["contribution"])}


def breadth(mf: MarketFrame, block: str = "watchlist") -> dict:
    d = mf.block(block)
    if d.empty:
        return {"advancers": 0, "decliners": 0, "unchanged": 0,
                "ratio": None, "dispersion": 0.0}
    adv = int((d["chg"] > 0.05).sum())
    dec = int((d["chg"] < -0.05).sum())
    return {"advancers": adv, "decliners": dec,
            "unchanged": int(len(d) - adv - dec),
            "ratio": round(adv / dec, 2) if dec else None,
            "dispersion": round(float(d["chg"].std()), 2)}


def _day(mf: MarketFrame, key: str) -> str | None:
    """The date of the instrument's own last print."""
    return str(mf.snap.at[key, "date"]) if key in mf.snap.index else None


def curve(mf: MarketFrame) -> dict:
    """Levels and slopes as last printed. The session's shift, its move type
    and each slope's delta only when every tenor involved printed for the
    session reported on: FRED publishes after the close, and on 30 November
    and 1 December 2026 the previous day's changes went out as the day's."""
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
            out[name] = {"bp": round((b - a) * 100, 1),
                         "delta": (round((d1(long) or 0) - (d1(short) or 0), 1)
                                   if both else None),
                         "as_of": min(_day(mf, short), _day(mf, long))}
            if _day(mf, short) != _day(mf, long):
                out[name]["mixed_dates"] = True
    tenors = [k for k in ("ust2y", "ust5y", "ust10y", "ust30y") if lvl(k) is not None]
    out["level"] = {k: lvl(k) for k in tenors}
    out["shift"] = {k: round(d1(k), 1) for k in tenors if d1(k) is not None and live(k)}
    days = {_day(mf, k) for k in tenors}
    if days:
        out["as_of"] = min(days)
        if len(days) > 1:
            out["mixed_dates"] = True
    if out["shift"] and len(out["shift"]) == len(tenors):
        out["move_type"] = move_type(list(out["shift"].values()))
    return out


def move_type(v: list) -> str:
    """The curve's move from its daily changes in bp, short tenor first.

    Bull when every yield fell or held, bear when every yield rose or held,
    twist when the ends moved in opposite directions; steepening or flattening
    from the long end against the short. Every steepening was once labelled
    "bear steepening", so notes on days when all yields fell called the move
    bearish (13 notes between September and November 2026).
    """
    if max(v) - min(v) < 3:
        return "parallel shift"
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


def fresh_extremes(mf: MarketFrame, tol: float = 0.005) -> dict:
    # The FX analysis's own pairs and policy rates are not part of the close
    # note's universe.
    s = mf.snap.drop(list(fx_only_keys()), errors="ignore")
    if s.empty:
        return {"highs": [], "lows": []}
    return {"highs": s[s["last"] >= s["high52"] * (1 - tol)]["name"].tolist()[:10],
            "lows": s[s["last"] <= s["low52"] * (1 + tol)]["name"].tolist()[:10]}


def cross_correlation(mf: MarketFrame, keys: list[str], n: int = 60) -> pd.DataFrame:
    keys = [k for k in keys if k in mf.px.columns]
    return mf.px[keys].pct_change().tail(n).corr().round(2)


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


def _move(r) -> dict:
    return {"name": r["name"], "chg": round(float(r["chg"]), 3)}


def global_equities(mf: MarketFrame) -> dict:
    """Region by region: how many indices rose and fell, the average move,
    and the best and worst index. Only indices that printed for the session
    reported on count; the rest are listed in not_counted. That is a holiday
    or a close not yet available (off_session_reasons says which): listed as
    "closed", it made the 2 December 2026 note say the ASX 200 and the NZX 50
    did not print on a day both traded."""
    target = mf.asof.isoformat()
    regions, every = [], []
    for label, block in REGIONS:
        d = mf.block(block)
        if d.empty:
            continue
        live = d[d["date"] == target]
        not_counted = d[d["date"] != target]["name"].tolist()
        row = {"region": label, "indices": int(len(live)), "not_counted": not_counted}
        if not live.empty:
            row.update({
                "advancers": int((live["chg"] > 0).sum()),
                "decliners": int((live["chg"] < 0).sum()),
                "average_chg": round(float(live["chg"].mean()), 3),
                "best": _move(live.loc[live["chg"].idxmax()]),
                "worst": _move(live.loc[live["chg"].idxmin()]),
            })
            every += live.reset_index().to_dict("records")
        regions.append(row)
    out = {"regions": regions,
           "advancers": sum(1 for r in every if r["chg"] > 0),
           "decliners": sum(1 for r in every if r["chg"] < 0)}
    if every:
        out["best"] = _move(max(every, key=lambda r: r["chg"]))
        out["worst"] = _move(min(every, key=lambda r: r["chg"]))
    return out


def spx_correlation(mf: MarketFrame, n: int = 60) -> dict:
    """Correlation of the S&P 500's daily returns with each region's
    benchmark over the trailing n sessions, same calendar day."""
    keys = ["sx5e", "stoxx600", "ftse", "nky", "hsi", "shcomp", "ibov", "tsx"]
    c = cross_correlation(mf, ["spx"] + keys, n)
    if "spx" not in c.columns:
        return {}
    return {str(mf.snap.at[k, "name"]): float(c.at["spx", k])
            for k in keys if k in c.columns and k in mf.snap.index
            and pd.notna(c.at["spx", k])}


def sovereign_spreads(mf: MarketFrame) -> list[dict]:
    """The 10-year Treasury over each other 10-year sovereign, in basis
    points, and its change on the day. The change only when both yields
    printed for the session reported on; a spread across two dates is marked
    mixed_dates and carries no change."""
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
               "bp": round((ust - lvl) * 100, 1),
               "delta": (round(d_ust - d, 1)
                         if both and d_ust is not None and d is not None else None),
               "as_of": min(days)}
        if days[0] != days[1]:
            row["mixed_dates"] = True
        out.append(row)
    return out


def central_banks(mf: MarketFrame) -> list[dict]:
    """Each policy rate, when it last moved and by how much (basis points),
    and its change over three months and the year to date."""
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
            "rate": round(float(s.iloc[-1]), 3),
            "as_of": s.index[-1].date().isoformat(),
            "last_move_date": moves.index[-1].date().isoformat() if not moves.empty else None,
            "last_move_bp": round(float(moves.iloc[-1]) * 100, 1) if not moves.empty else None,
            "m3_bp": round((s.iloc[-1] - ago.iloc[-1]) * 100, 1) if not ago.empty else None,
            "ytd_bp": round((s.iloc[-1] - before.iloc[-1]) * 100, 1) if not before.empty else None,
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


def technicals(mf: MarketFrame) -> list[dict]:
    """50- and 200-session moving averages, the 52-week range and the run of
    up or down sessions, from each instrument's own closes."""
    out = []
    for k in TECH_KEYS:
        s = mf.closes(k)
        if len(s) < 200 or k not in mf.snap.index:
            continue
        dec = max(int(mf.snap.at[k, "dec"]), 2)
        last = float(s.iloc[-1])
        ma50, ma200 = moving_averages(mf, k)
        run = _streak(s)
        hi, lo = float(s.tail(252).max()), float(s.tail(252).min())
        out.append({
            "key": k, "name": str(mf.snap.at[k, "name"]), "last": round(last, dec),
            "ma50": round(ma50, dec), "ma200": round(ma200, dec),
            "vs_ma50_pct": round(100 * (last / ma50 - 1), 2),
            "vs_ma200_pct": round(100 * (last / ma200 - 1), 2),
            "ma50_above_ma200": ma50 > ma200,
            "high52": round(hi, dec), "low52": round(lo, dec),
            "from_high52_pct": round(100 * (last / hi - 1), 2),
            "from_low52_pct": round(100 * (last / lo - 1), 2),
            "streak_sessions": run,
            # The run that ended when this one began, so "snapped a streak"
            # can be checked.
            "prior_streak_sessions": _streak(s.iloc[:len(s) - abs(run)]) if run else 0,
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


def usd_returns(mf: MarketFrame) -> list[dict]:
    """Each index's session move in dollars: the local move compounded with
    the currency's own move against the dollar that day. Only when both the
    index and its currency printed for the session reported on."""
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
                    "chg_local": round(c, 3), "ccy_chg": round(ccy, 3),
                    "chg_usd": round(((1 + c / 100) * (1 + ccy / 100) - 1) * 100, 3)})
    return out


def factor_spreads(mf: MarketFrame) -> list[dict]:
    """Equal weight against cap weight, value against growth: the difference
    in their returns, in percentage points, over the session, one month and
    the year to date."""
    out = []
    for name, a, b in (("S&P 500 equal weight minus S&P 500", "rsp", "spx"),
                       ("Russell 1000 Value minus Growth", "iwd", "iwf")):
        row = {"name": name}
        for f in ("chg", "m1", "ytd"):
            x, y = mf.get(a, f), mf.get(b, f)
            row[f] = round(x - y, 3) if x is not None and y is not None else None
        if any(row[f] is not None for f in ("chg", "m1", "ytd")):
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
        return {k: v if k == "calendar" else round_facts(v, unit, fx, k, field)
                for k, v in o.items()}
    if isinstance(o, list):
        return [round_facts(v, unit, fx, field, parent) for v in o]
    if isinstance(o, float):
        return round(o, decimals(field, unit, fx, parent)) + 0.0   # never -0.0
    return o


def fact_pack(mf: MarketFrame) -> dict:
    """The verified facts handed to the writer. Nothing else is admissible.

    Any figure that appears in the note must exist in this structure. That is
    the contract that makes the prose auditable.
    """
    target = mf.asof.isoformat()

    def blk(name, cols=("name", "last", "prev", "chg", "ytd", "date", "time")):
        d = mf.block(name)
        if d.empty:
            return []
        rows = d[list(cols)].round(4).reset_index().to_dict("records")
        for r in rows:
            # A row whose print is not from the session reported on (a market
            # closed that day, a late or missing print) is flagged, so the
            # reader of the facts can hold a note that mixes dates.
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

    return round_facts({
        "date": target,
        "risk_barometer": risk_barometer(mf),
        "breadth": breadth(mf),
        "curve": curve(mf),
        "movers": movers(mf),
        "extremes": fresh_extremes(mf),
        "us_equity": blocks["us_equity"], "sectors": blocks["sectors"],
        "factors": blocks["factors"], "factor_spreads": factor_spreads(mf),
        "technicals": technicals(mf),
        "europe": blocks["europe"], "apac": blocks["apac"],
        "americas": blocks["americas"], "emea": blocks["emea"],
        "global_equities": global_equities(mf),
        "usd_returns": usd_returns(mf),
        "spx_correlation_60d": spx_correlation(mf),
        "treasury_curve": blocks["curve"], "breakevens": blocks["breakevens"],
        "global_sovereigns": blocks["sovereigns"],
        "sovereign_spreads": sovereign_spreads(mf),
        "central_banks": central_banks(mf),
        "credit": blocks["credit"], "fx": blocks["fx"],
        "commodities": blocks["commodities"], "volatility": blocks["volatility"],
        "digital": blocks["digital"],
        "series_without_print": mf.missing,
        "series_not_yet_published": getattr(mf, "stale", []),
        # Every row above whose own print date is not `date`.
        "series_off_session": off,
    })
