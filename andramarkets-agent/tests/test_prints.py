import datetime as dt
import sys
import types

import numpy as np
import pandas as pd

from andra import data
from andra.analytics import fact_pack
from andra.universe import APAC, all_instruments


def fake_yfinance(monkeypatch, closes, meta):
    class Ticker:
        def __init__(self, symbol):
            self.history_metadata = meta

        def history(self, **kw):
            idx = pd.DatetimeIndex(list(closes), tz="Asia/Tokyo")
            return pd.DataFrame({"Close": list(closes.values())}, index=idx)

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))


NKY = APAC[0]
CLOSED = pd.Timestamp("2026-10-21 15:45:03", tz="Asia/Tokyo")


def test_empty_close_filled_from_metadata(monkeypatch):
    fake_yfinance(monkeypatch, {"2026-10-20": 64075.42, "2026-10-21": np.nan},
                  {"regularMarketPrice": 64621.24, "exchangeTimezoneName": "Asia/Tokyo",
                   "regularMarketTime": int(CLOSED.timestamp())})
    s, stamp = data._yahoo_one(NKY, dt.date(2026, 9, 1), dt.date(2026, 10, 21))
    assert s.loc["2026-10-21"] == 64621.24
    assert stamp == "2026-10-21T15:45:03+09:00"


def test_metadata_after_the_session_is_ignored(monkeypatch):
    # Reporting on 20 Oct: the 21 Oct print must not leak in.
    fake_yfinance(monkeypatch, {"2026-10-19": 64916.70, "2026-10-20": 64075.42},
                  {"regularMarketPrice": 64621.24, "exchangeTimezoneName": "Asia/Tokyo",
                   "regularMarketTime": int(CLOSED.timestamp())})
    s, stamp = data._yahoo_one(NKY, dt.date(2026, 9, 1), dt.date(2026, 10, 20))
    assert s.index[-1] == pd.Timestamp("2026-10-20")
    assert s.iloc[-1] == 64075.42
    assert stamp is None


def fake_futures(monkeypatch, closes, when):
    """Yahoo's chart for a continuous ticker and the contracts behind it:
    symbol -> {date: close}. A symbol not listed has no contract."""
    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol
            last = [v for v in closes.get(symbol, {}).values()][-1:]
            self.history_metadata = {
                "regularMarketPrice": last[0] if last else None, "exchangeName": "NYM",
                "exchangeTimezoneName": "America/New_York",
                "regularMarketTime": int(when.timestamp())}

        def history(self, start=None, **kw):
            if self.symbol not in closes:
                raise Exception(f"{self.symbol}: possibly delisted")
            rows = {d: c for d, c in closes[self.symbol].items()
                    if pd.Timestamp(d).date() >= start}
            idx = pd.DatetimeIndex(list(rows), tz="America/New_York")
            return pd.DataFrame({"Close": list(rows.values())}, index=idx)

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))


BRENT = next(i for i in all_instruments() if i.key == "brent")
# Past the 18:00 New York reopen, when the run of 2 December was made.
EVENING = pd.Timestamp("2026-12-02 18:43:00", tz="America/New_York")
# BZ=F as served that day: 1 December is the February contract's close,
# 2 December the March one's. No January contract is left to quote.
ROLLED = {
    "BZ=F": {"2026-11-30": 95.66, "2026-12-01": 94.79, "2026-12-02": 93.01},
    "BZG27.NYM": {"2026-11-30": 90.44, "2026-12-01": 94.79, "2026-12-02": 95.81},
    "BZH27.NYM": {"2026-11-30": 87.96, "2026-12-01": 92.18, "2026-12-02": 93.01},
}


def test_roll_day_change_is_on_one_contract(monkeypatch):
    fake_futures(monkeypatch, ROLLED, EVENING)
    s, _ = data._yahoo_one(BRENT, dt.date(2026, 11, 1), dt.date(2026, 12, 2))
    assert s.loc["2026-12-01"] == 92.18
    assert round(100 * (s.iloc[-1] / s.iloc[-2] - 1), 2) == 0.90
    assert s.loc["2026-11-30"] == 95.66


def test_no_roll_leaves_the_closes_alone(monkeypatch):
    same = dict(ROLLED, **{"BZ=F": ROLLED["BZG27.NYM"]})
    fake_futures(monkeypatch, same, EVENING)
    s, _ = data._yahoo_one(BRENT, dt.date(2026, 11, 1), dt.date(2026, 12, 2))
    assert s.loc["2026-12-01"] == 94.79


def test_a_past_session_is_judged_on_its_own_closes(monkeypatch):
    # Reporting on 1 December: BZ=F had gone from January to February.
    day = {k: {d: c for d, c in v.items() if d < "2026-12-02"} for k, v in ROLLED.items()}
    fake_futures(monkeypatch, day, EVENING)
    s, _ = data._yahoo_one(BRENT, dt.date(2026, 11, 1), dt.date(2026, 12, 1))
    assert s.loc["2026-11-30"] == 90.44


def test_no_contract_found_leaves_the_closes_alone(monkeypatch):
    fake_futures(monkeypatch, {"BZ=F": ROLLED["BZ=F"]}, EVENING)
    s, _ = data._yahoo_one(BRENT, dt.date(2026, 11, 1), dt.date(2026, 12, 2))
    assert s.loc["2026-12-01"] == 94.79


def test_rows_carry_their_own_date_and_flag():
    idx = pd.bdate_range(end="2026-10-21", periods=60)
    px = pd.DataFrame({"spx": np.linspace(7000, 7757, 60),
                       "nky": np.linspace(60000, 64621, 60)}, index=idx)
    px.loc[idx[-1], "nky"] = np.nan        # Tokyo shut on the session date
    snap = data.snapshot(px, {"spx": "2026-10-21T16:31:21-04:00"})
    mf = data.MarketFrame(px=px.ffill(), snap=snap, asof=dt.date(2026, 10, 21),
                          missing=[])
    facts = fact_pack(mf)
    spx = facts["us_equity"][0]
    nky = facts["apac"][0]
    assert (spx["date"], spx["time"], spx["off_session"]) == \
        ("2026-10-21", "2026-10-21T16:31:21-04:00", False)
    assert (nky["date"], nky["time"], nky["off_session"]) == ("2026-10-20", None, True)
    assert facts["series_off_session"] == ["nky"]
