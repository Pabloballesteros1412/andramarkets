"""A. Freshness: every figure carries the date of its own observation, and
nothing observed on another day is used as the session's move.

Three rules:
  1. No observation is dated after the session reported on.
  2. A series that did not print for the session (off_session, or listed in
     series_not_yet_published) takes no part in a change-of-the-day figure:
     curve.shift, curve.move_type, a slope's or a sovereign spread's delta,
     a dollar return. A spread across two dates is marked mixed_dates.
  3. Each series without a print is explained from its market's calendar:
     a holiday, a source that publishes the next day, or a print that should
     have been there. Only the last is a failure, and only for a key series.
  4. Every derived figure (technicals, dollar returns, factor spreads,
     regional averages, the FX analysis's pairs) carries as_of, not after the
     session and not other than the dates of its inputs.

stamp_status gives every row the two things off_session used to mix: whether
its market held a session (market_status) and whether the session's figure is
there (data_status).
"""
from __future__ import annotations

import datetime as dt
import logging
import re

from andra.universe import BLOCKS, all_instruments

from .common import (FRESHNESS, ROW_BLOCKS, Failure, not_of_session, row_date,
                     rows_by_key, session_date)

log = logging.getLogger("andra.verify")

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
SLOPES = {"2s10s": ("ust2y", "ust10y"), "5s30s": ("ust5y", "ust30y"),
          "3m10y": ("ust3m", "ust10y")}
CURVE_TENORS = ("ust2y", "ust5y", "ust10y", "ust30y")

# The exchange calendar (pandas_market_calendars) each series trades on.
_BY_BLOCK = {"us_equity": "NYSE", "sectors": "NYSE", "factors": "NYSE",
             "credit": "NYSE", "watchlist": "NYSE", "volatility": "CBOE_Index_Options",
             "curve": "SIFMA_US", "breakevens": "SIFMA_US",
             "commodities": "CMEGlobex_Energy", "fx": "24/5", "fx_more": "24/5",
             "fx_local": "24/5", "digital": "24/7"}
_BY_KEY = {
    "sx5e": "EUREX", "stoxx600": "EUREX", "dax": "XETR", "cac": "XPAR",
    "ftse": "LSE", "ibex": "XMAD", "mib": "XMIL", "smi": "SIX", "aex": "XAMS",
    "omx": "XSTO", "bel20": "XBRU",
    "nky": "JPX", "hsi": "HKEX", "shcomp": "SSE", "kospi": "XKRX",
    "sensex": "BSE", "nifty": "NSE", "asx": "ASX", "twii": "XTAI", "sti": "XSES",
    "jkse": "XIDX", "klci": "XKLS", "nz50": "XNZE",
    "ibov": "B3", "mexbol": "XMEX", "merval": "XBUE", "tsx": "TSX",
    "bist": "XIST", "ta125": "TASE", "jse": "XJSE",
    "bund10": "EUREX_Bond", "oat10": "EUREX_Bond", "btp10": "EUREX_Bond",
    "bono10": "XMAD", "gilt10": "SIFMA_UK", "jgb10": "SIFMA_JP", "cgb10": "TSX",
    "dxy": "ICE",
}
# Sources that publish a session's figure after this agent runs: the Fed's
# H.15 through FRED, and the issuers' own daily yield files.
LAGGING_SOURCES = {"fred", "official", "bis"}
_META = {i.key: i for i in all_instruments()}
_BLOCK_OF = {i.key: b for b, rows in BLOCKS.items() for i in rows}
SOVEREIGN_BY_NAME = {f"UST 10-year over {i.name}": i.key for i in BLOCKS["sovereigns"]}


def market_calendar(key: str) -> str | None:
    return _BY_KEY.get(key) or _BY_BLOCK.get(_BLOCK_OF.get(key, ""))


def market_session(key: str, day: dt.date):
    """(traded, close) for the series' market on that day: whether it held a
    session and when it closed (UTC), early closes included. (None, None)
    when the calendar is not known."""
    name = market_calendar(key)
    if not name:
        return None, None
    try:
        import pandas_market_calendars as mcal
        sched = mcal.get_calendar(name).schedule(start_date=day, end_date=day)
    except Exception as e:  # noqa: BLE001
        log.debug("No calendar %s for %s: %s", name, key, e)
        return None, None
    if sched.empty:
        return False, None
    return True, sched["market_close"].iloc[0].to_pydatetime()


def explain(key: str, day: dt.date, now: dt.datetime | None = None) -> str:
    """Why a series has no print for the session: holiday, not_yet_published,
    not_closed_yet, or late (it should have printed)."""
    traded, close = market_session(key, day)
    if traded is False:
        return "holiday"
    ins = _META.get(key)
    if ins is not None and ins.src in LAGGING_SOURCES:
        return "not_yet_published"
    if traded and now is not None and close is not None and close > now:
        return "not_closed_yet"
    return "late" if traded else "unknown"


def market_status(key: str, day: dt.date) -> str | None:
    """open (the market held a session that day), holiday (a weekday of its
    own on which it did not) or closed (a day it never trades). None when
    its calendar is not known."""
    traded, _ = market_session(key, day)
    if traded is None:
        return None
    if traded:
        return "open"
    try:
        import pandas_market_calendars as mcal
        week = mcal.get_calendar(market_calendar(key)).weekmask
    except Exception:  # noqa: BLE001
        week = "Mon Tue Wed Thu Fri"
    return "holiday" if day.strftime("%a") in week else "closed"


_DATA_STATUS = {"holiday": "available", "not_yet_published": "pending",
                "not_closed_yet": "pending", "late": "late", "unknown": "late"}


def status_of(key: str, date: str | None, day: dt.date,
              now: dt.datetime | None = None) -> tuple[str | None, str]:
    """(market_status, data_status) of a series whose last print is dated
    `date`, for the session `day`. A print of the session is available and
    its market was open. Otherwise the market's calendar says whether there
    was a session, and data_status whether a figure is owed: pending (its
    source publishes later, or the market had not closed), late (it should be
    there), missing (no print at all). After a holiday the last close is the
    latest there is: available, with its own as_of."""
    if date == day.isoformat():
        return "open", "available"
    market = market_status(key, day)
    if date is None:
        return market, "missing"
    return market, _DATA_STATUS[explain(key, day, now)]


def stamp_status(facts: dict, now: dt.datetime | None = None) -> None:
    """market_status and data_status on every dated row of the pack, and
    off_session narrowed to what it says: the market held no session. A
    pending or late figure is no longer off_session. In the root:
    series_off_session (markets without a session), series_pending,
    series_late and series_status (every series not available for the
    session, with both statuses)."""
    day = session_date(facts)
    seen: dict[str, tuple] = {}

    def stamp(o: dict, key: str):
        market, data = status_of(key, row_date(o), day, now)
        o["market_status"], o["data_status"] = market, data
        if "off_session" in o:
            o["off_session"] = market in ("holiday", "closed")
        seen.setdefault(key, (market, data))

    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("key"), str) and o["key"] in _META and row_date(o):
                stamp(o, o["key"])
            for k, v in o.items():
                if k in ("calc", "methodology", "calendar", "inputs"):
                    continue
                if (isinstance(v, dict) and k in _META and "key" not in v
                        and v.get("as_of")):
                    stamp(v, k)          # fx_analysis.us_rates.ust2y
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    rows = rows_by_key(facts)            # read before the flags change
    for b in ROW_BLOCKS:
        walk(facts.get(b))
    main = dict(seen)
    walk({k: v for k, v in facts.items() if k not in ROW_BLOCKS})
    for k in facts.get("series_without_print") or []:
        main[k] = status_of(k, None, day, now)
    # A series whose last print is too old to make a row (the S&P Merval on
    # 7 December 2026) is still owed: it was listed as not yet published,
    # with the reason late, and missing from series_late and series_status.
    for k in facts.get("series_not_yet_published") or []:
        if k not in main:
            main[k] = (market_status(k, day), _DATA_STATUS[explain(k, day, now)])
    # One status per series, with its reason; every list below is read from it.
    status = {k: {"market_status": m, "data_status": d,
                  "reason": "missing" if d == "missing" else explain(k, day, now)}
              for k, (m, d) in sorted(main.items()) if d != "available" or m != "open"}
    facts["series_status"] = status
    facts["series_off_session"] = sorted(
        k for k, v in status.items() if v["market_status"] in ("holiday", "closed"))
    facts["series_pending"] = sorted(k for k, v in status.items() if v["data_status"] == "pending")
    facts["series_late"] = sorted(k for k, v in status.items() if v["data_status"] == "late")
    fxa = facts.get("fx_analysis")
    if isinstance(fxa, dict) and fxa.get("pairs"):
        fxa["pairs_off_session"] = [p["key"] for p in fxa["pairs"] if p.get("off_session")]
        fxa["pairs_pending"] = [p["key"] for p in fxa["pairs"]
                                if p.get("data_status") in ("pending", "late")]


def off_session_reasons(facts: dict, now: dt.datetime | None = None) -> dict[str, str]:
    """Why each series is not of the session. After stamp_status, the reasons
    of series_status, so the lists and the reasons cannot disagree."""
    day, status = session_date(facts), facts.get("series_status") or {}
    return {k: status[k]["reason"] if k in status else explain(k, day, now)
            for k in sorted(not_of_session(facts) | set(status))}


def _future_dates(o, session: str, path: str = ""):
    """(path, date, key) for every observation dated after the session."""
    if isinstance(o, dict):
        key = o.get("key") if isinstance(o.get("key"), str) else ""
        for k, v in o.items():
            if k == "calendar":
                continue      # next session's events are dated after it by design
            p = f"{path}.{k}" if path else k
            if (k in ("as_of", "date", "last_move_date", "last_decision")
                    and isinstance(v, str) and _DATE.fullmatch(v) and v > session):
                yield p, v, key or str(o.get("name") or o.get("short") or "")
            else:
                yield from _future_dates(v, session, p)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            tag = v.get("key") or v.get("name") if isinstance(v, dict) else None
            yield from _future_dates(v, session, f"{path}[{tag or i}]")


def verify(facts: dict, now: dt.datetime | None = None) -> list[Failure]:
    session = facts["date"]
    rows, stale = rows_by_key(facts), not_of_session(facts)
    day_of = lambda k: row_date(rows[k]) if k in rows else None   # noqa: E731
    out: list[Failure] = []

    def fail(check, message, section, expected="", found="", series="", severity="error"):
        out.append(Failure(FRESHNESS, check, message, section=section, expected=expected,
                           found=found, series=series, severity=severity))

    # 1. Nothing is dated after the session.
    for path, date, key in _future_dates(facts, session):
        fail("as_of_after_session", f"{path} is dated {date}, after the {session} session.",
             path, expected=f"a date on or before {session}", found=date,
             series=key if key in rows else "")

    # 2. No change of the day from a series that did not print for the day.
    cur = facts.get("curve") or {}
    for k, v in (cur.get("shift") or {}).items():
        if k in stale:
            fail("stale_in_day_change",
                 f"curve.shift.{k} is the change of {day_of(k)}, not of the session.",
                 f"curve.shift.{k}", expected="no shift for a series dated "
                 f"{day_of(k)}", found=str(v), series=k)
    late = [k for k in CURVE_TENORS if k in stale]
    if cur.get("move_type") and late:
        fail("stale_in_day_change",
             f"curve.move_type ({cur['move_type']}) is read from yields dated "
             f"{day_of(late[0])}, not from the session.", "curve.move_type",
             expected="no move_type", found=cur["move_type"],
             series="ust10y" if "ust10y" in late else late[0])
    for name, legs in SLOPES.items():
        s = cur.get(name)
        if not isinstance(s, dict):
            continue
        late = [k for k in legs if k in stale]
        if s.get("delta") is not None and late:
            fail("stale_in_day_change",
                 f"curve.{name}.delta uses {late[0]}, dated {day_of(late[0])}.",
                 f"curve.{name}.delta", expected="delta omitted", found=str(s["delta"]),
                 series=late[0])
        days = {day_of(k) for k in legs if day_of(k)}
        if len(days) > 1 and not s.get("mixed_dates"):
            fail("mixed_dates", f"curve.{name} combines yields dated {sorted(days)} "
                 "and is not marked mixed_dates.", f"curve.{name}",
                 expected="mixed_dates = true", found="not marked", series=legs[0])
    for r in facts.get("sovereign_spreads") or []:
        k = SOVEREIGN_BY_NAME.get(r.get("name"))
        if not k:
            continue
        late = [x for x in ("ust10y", k) if x in stale]
        where = f"sovereign_spreads[{r['name']}]"
        if r.get("delta") is not None and late:
            fail("stale_in_day_change",
                 f"The change in the {r['name']} spread uses {late[0]}, dated "
                 f"{day_of(late[0])}.", f"{where}.delta", expected="delta omitted",
                 found=str(r["delta"]), series=late[0])
        days = {day_of(x) for x in ("ust10y", k) if day_of(x)}
        if len(days) > 1 and not r.get("mixed_dates"):
            fail("mixed_dates", f"{r['name']} combines yields dated {sorted(days)} and "
                 "is not marked mixed_dates.", where, expected="mixed_dates = true",
                 found="not marked", series=k)
    for r in facts.get("usd_returns") or []:
        if r.get("key") in stale:
            fail("stale_in_day_change", f"usd_returns carries {r['key']}, which did "
                 "not print for the session.", f"usd_returns[{r['key']}]",
                 expected="no dollar return", found=str(r.get("chg_usd")), series=r["key"])
    us = (facts.get("fx_analysis") or {}).get("us_rates") or {}
    for k in ("ust2y", "ust10y"):
        v = us.get(k)
        if v and k in stale and v.get("d1_bp") is not None and not v.get("as_of"):
            fail("stale_in_day_change", f"fx_analysis.us_rates.{k}.d1_bp is the change "
                 f"of {day_of(k)} and carries no as_of.", f"fx_analysis.us_rates.{k}",
                 expected=f"as_of = {day_of(k)}", found=str(v["d1_bp"]), series=k)

    # 4. Derived figures are dated, and by their inputs.
    derived = [("technicals", r) for r in facts.get("technicals") or []]
    derived += [("usd_returns", r) for r in facts.get("usd_returns") or []]
    derived += [("factor_spreads", r) for r in facts.get("factor_spreads") or []]
    derived += [("global_equities.regions", r)
                for r in (facts.get("global_equities") or {}).get("regions") or []
                if r.get("indices")]
    derived += [("fx_analysis.pairs", r)
                for r in (facts.get("fx_analysis") or {}).get("pairs") or []]
    calc = facts.get("calc") or {}
    fx_calc = (facts.get("fx_analysis") or {}).get("calc")
    for block, r in derived:
        tag = r.get("key") or r.get("name") or r.get("region")
        where, key = f"{block}[{tag}]", r.get("key") or ""
        as_of = r.get("as_of")
        if not as_of:
            # A section with no unrounded copy was written before derived
            # figures were dated (3 December 2026) and is replayed as it was.
            old = not (fx_calc if block == "fx_analysis.pairs" else calc.get(block.split(".")[0]))
            fail("derived_dated", f"{where} carries no as_of.", where,
                 expected="as_of: the date of its oldest input", found="none", series=key,
                 severity="info" if old else "error")
            continue
        own = day_of(key) if block in ("technicals", "fx_analysis.pairs") and key in rows else None
        if own and own != as_of:
            fail("derived_dated", f"{where} is dated {as_of} and its instrument's "
                 f"row {own}.", where, expected=own, found=as_of, series=key)
        dates = [i.get("as_of") for i in r.get("inputs") or [] if i.get("as_of")]
        dates += [c["as_of"] for c in r.get("constituents") or [] if c.get("counted")]
        if block != "fx_analysis.pairs" and dates and min(dates) != as_of:
            fail("derived_dated", f"{where} is dated {as_of} and its oldest input "
                 f"{min(dates)}.", where, expected=min(dates), found=as_of, series=key)
        for i in r.get("inputs") or []:
            if i.get("key") in rows and day_of(i["key"]) != i.get("as_of"):
                fail("derived_dated", f"{where} gives {i['key']} as of {i.get('as_of')}; "
                     f"its row is dated {day_of(i['key'])}.", where,
                     expected=str(day_of(i["key"])), found=str(i.get("as_of")),
                     series=i["key"])

    # 3. Was the print expected? From each market's own calendar.
    for k, why in off_session_reasons(facts, now).items():
        if why == "late":
            fail("print_expected", f"{k} has no print for {session}, a day its market "
                 f"traded: the last one is dated {day_of(k)}.", "series_off_session",
                 expected=f"a print dated {session}", found=str(day_of(k)), series=k,
                 severity="error" if k in ("spx", "ndx", "dji", "rut", "vix", "wti",
                                           "brent", "gold", "dxy", "eurusd", "usdjpy")
                 else "info")
    return out
