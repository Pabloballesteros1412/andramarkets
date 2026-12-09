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


# 2. The previous value. Of the 119 rows in both exports, 43 had a prev on
#    7 December other than the 4 December delivery's last, ten of them
#    changing the direction of the move. Each must now be the previous
#    delivery's value (currencies, digital assets) or the official close
#    with the published value beside it.
import os                                               # noqa: E402
from pathlib import Path                                # noqa: E402

import pytest                                           # noqa: E402

import replay                                           # noqa: E402
from andra import data, futures, history                # noqa: E402
from verifiers.common import rows_by_key                # noqa: E402

DAYS = Path(os.getenv("ANDRA_VERIFY_DAYS") or Path(__file__).resolve().parent.parent / "replay")


def _exports():
    out = []
    for day in ("2026-12-04", "2026-12-07"):
        folder = DAYS / day / "input"
        if not folder.is_dir():
            pytest.skip(f"archived run of {day} not fetched ({folder})")
        out.append(rows_by_key(replay.load_folder(folder)["facts"]))
    return out


@pytest.fixture()
def on_7_december(monkeypatch, tmp_path):
    """The 7 December rows read again, with the 4 December delivery in the
    history, as run_daily records it after sending."""
    dec4, dec7 = _exports()
    monkeypatch.setattr(history, "HISTORY", tmp_path / "published.csv")
    history.record([{"key": k, "contract": (r.get("contract") or "").split(".")[0],
                     "last": r["last"], "time": r.get("time")}
                    for k, r in dec4.items() if r.get("date") == "2026-12-04"],
                   dt.date(2026, 12, 4))
    snap = pd.DataFrame([{"key": k, "last": r["last"], "prev": r["prev"], "chg": r["chg"],
                          "date": r["date"], "contract": (r.get("contract") or "").split(".")[0]
                          or None, "prev_date": "2026-12-04"}
                         for k, r in dec7.items()]).set_index("key")
    return dec4, data.prev_basis(snap, END)


@pytest.mark.parametrize("key, chg", [("eurusd", -0.07), ("sol", 5.40), ("btc", 3.09)])
def test_currencies_and_crypto_move_from_the_previous_delivery(on_7_december, key, chg):
    dec4, snap = on_7_december
    r = snap.loc[key]
    assert (r["prev"], r["prev_basis"], r["prev_date"]) == (
        dec4[key]["last"], "published", "2026-12-04")
    assert r["chg"] == pytest.approx(chg, abs=0.011)    # Luca's, from the rounded closes


def test_gold_says_its_settlement_differs_from_what_was_published(on_7_december):
    _, snap = on_7_december
    g = snap.loc["gold"]
    assert (g["prev"], g["prev_basis"], g["prev_published"], g["prev_revised"]) == (
        3783.3, "settlement", 3820.1, True)
    assert round(g["chg"], 2) == 0.04


def test_every_difference_is_explained(on_7_december):
    dec4, snap = on_7_december
    unexplained = []
    for key, r in snap.iterrows():
        if key not in dec4 or dec4[key].get("date") != "2026-12-04":
            continue
        last4 = dec4[key]["last"]
        if r["prev"] == last4 or (r["prev_revised"] and r["prev_published"] == last4):
            continue
        # The 7 December export read these on the expiring December contract.
        # The reference contract (andra/futures.py) is the same on both days,
        # so the history and the settlement are of one contract.
        c4, c7 = (dec4[key].get("contract") or ""), (r["contract"] or "")
        if c4.split(".")[0] != c7:
            root = futures.root_of(c7[:-3] + "=F")
            assert futures.reference(root, dt.date(2026, 12, 4)) == futures.reference(root, END)
            continue
        unexplained.append(key)
    assert unexplained == []
    assert snap["prev_basis"].notna().all() and snap["prev_date"].notna().all()
