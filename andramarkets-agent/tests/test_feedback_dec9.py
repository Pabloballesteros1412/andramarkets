"""Feedback of 9 December 2026 on the 7 December export.

1. The S&P 500 correlation window said 60 sessions and covered 60 calendar
   days (9 October to 7 December, 41 NYSE sessions): the frame it was cut
   from has a row for every day crypto trades, weekends included, and those
   rows paired two filled, zero returns.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

from andra import analytics
from andra.data import MarketFrame

END = dt.date(2026, 12, 7)


def _nyse(start, end):
    return [d.date() for d in mcal.get_calendar("NYSE").valid_days(start, end)]


def _frame() -> MarketFrame:
    """Closes as the vendor prints them: the S&P 500 and the FTSE on their
    own sessions, bitcoin every day, joined and forward filled as
    data.load does."""
    days = pd.date_range("2026-06-01", END, freq="D")
    rng = np.random.default_rng(7)
    nyse = set(_nyse("2026-06-01", END))
    uk = {d.date() for d in days if d.weekday() < 5} - {dt.date(2026, 8, 31)}
    raw = pd.DataFrame(index=days, columns=["spx", "ftse", "btc"], dtype=float)
    common = rng.normal(0, 0.01, len(days))
    for key, open_days, base in (("spx", nyse, 7000.0), ("ftse", uk, 10000.0),
                                 ("btc", set(days.date), 45000.0)):
        r = common + rng.normal(0, 0.006, len(days))
        level = base * np.cumprod(1 + r)
        raw[key] = [v if d.date() in open_days else np.nan for d, v in zip(days, level)]
    snap = pd.DataFrame({"name": ["S&P 500", "FTSE 100", "Bitcoin"]},
                        index=pd.Index(["spx", "ftse", "btc"], name="key"))
    return MarketFrame(px=raw.ffill(limit=3), snap=snap, asof=END, missing=[], raw=raw)


def test_the_window_is_60_nyse_sessions():
    mf = _frame()
    w = analytics.spx_correlation_window(mf)
    sessions = _nyse("2026-06-01", END)
    assert (w["start"], w["end"], w["sessions"]) == (
        sessions[-60].isoformat(), END.isoformat(), 60)
    assert w["start"] < "2026-09-15"          # 7 December's export said 9 October
    assert (w["lookback_sessions"], w["calendar"]) == (60, "NYSE")
    assert {"return_definition", "missing_rule", "holiday_rule"} <= set(w)


def test_each_correlation_says_how_many_dates_were_paired():
    mf = _frame()
    w = analytics.spx_correlation_window(mf)
    ftse = w["paired"]["FTSE 100"]
    nyse = _nyse("2026-06-01", END)[-60:]
    uk_open = [d for d in nyse if d.weekday() < 5 and d != dt.date(2026, 8, 31)]
    assert ftse["count"] == len(uk_open)
    assert ftse["end"] == END.isoformat()


def test_no_weekend_enters_a_correlation():
    mf = _frame()
    # By hand, on the S&P 500's own sessions.
    spx = mf.raw["spx"].dropna().pct_change().dropna().tail(60)
    btc = mf.raw["btc"].dropna().pct_change().dropna()
    want = spx.corr(btc.reindex(spx.index))
    got = analytics.cross_correlation(mf, ["spx", "btc"]).at["spx", "btc"]
    assert got == round(want, 2)
