import datetime as dt
import sys
import types

import numpy as np
import pandas as pd
import pytest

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
    s, stamp, _ = data._yahoo_one(NKY, dt.date(2026, 9, 1), dt.date(2026, 10, 21))
    assert s.loc["2026-10-21"] == 64621.24
    assert stamp == "2026-10-21T15:45:03+09:00"


def test_metadata_after_the_session_is_ignored(monkeypatch):
    # Reporting on 20 Oct: the 21 Oct print must not leak in.
    fake_yfinance(monkeypatch, {"2026-10-19": 64916.70, "2026-10-20": 64075.42},
                  {"regularMarketPrice": 64621.24, "exchangeTimezoneName": "Asia/Tokyo",
                   "regularMarketTime": int(CLOSED.timestamp())})
    s, stamp, _ = data._yahoo_one(NKY, dt.date(2026, 9, 1), dt.date(2026, 10, 20))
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


@pytest.fixture()
def no_history(monkeypatch, tmp_path):
    from andra import history
    monkeypatch.setattr(history, "HISTORY", tmp_path / "history")


def test_roll_day_is_quoted_on_the_reference_contract(monkeypatch, no_history):
    # BZ=F had moved to March; February is still the exchange's reference.
    fake_futures(monkeypatch, ROLLED, EVENING)
    s, _, contract = data._yahoo_one(BRENT, dt.date(2026, 11, 1), dt.date(2026, 12, 2))
    assert (s.loc["2026-12-02"], s.loc["2026-12-01"]) == (95.81, 94.79)
    assert contract["symbol"] == "BZG27"


def test_a_past_session_is_judged_on_its_own_closes(monkeypatch, no_history):
    day = {k: {d: c for d, c in v.items() if d < "2026-12-02"} for k, v in ROLLED.items()}
    fake_futures(monkeypatch, day, EVENING)
    s, _, _ = data._yahoo_one(BRENT, dt.date(2026, 11, 1), dt.date(2026, 12, 1))
    assert s.loc["2026-11-30"] == 90.44


def test_no_contract_found_leaves_the_closes_alone(monkeypatch, no_history):
    monkeypatch.setattr(data.time, "sleep", lambda s: None)
    fake_futures(monkeypatch, {"BZ=F": ROLLED["BZ=F"]}, EVENING)
    s, _, contract = data._yahoo_one(BRENT, dt.date(2026, 11, 1), dt.date(2026, 12, 2))
    assert s.loc["2026-12-01"] == 94.79 and contract is None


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
    assert facts["series_status"] == {}            # every series printed something


def fake_hourly(monkeypatch, daily, hourly, tz):
    class Ticker:
        def __init__(self, symbol):
            self.history_metadata = {}

        def history(self, interval="1d", **kw):
            rows = hourly if interval == "1h" else daily
            idx = pd.DatetimeIndex(list(rows), tz=tz)
            return pd.DataFrame({"Close": list(rows.values())}, index=idx)

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))


BTC = next(i for i in all_instruments() if i.key == "btc")
ASX = next(i for i in all_instruments() if i.key == "asx")
NZ50 = next(i for i in all_instruments() if i.key == "nz50")


def test_an_emptied_bar_is_read_from_the_last_hourly_bar(monkeypatch):
    # 2 December 2026 at 18:55 New York: Yahoo had emptied the day's bar.
    fake_hourly(monkeypatch, {"2026-12-01": 59621.58, "2026-12-02": np.nan},
                {"2026-12-02 22:00": 59300.0, "2026-12-02 23:00": 59405.79,
                 "2026-12-03 00:00": 59184.92}, "UTC")
    s, _, _ = data._yahoo_one(BTC, dt.date(2026, 11, 1), dt.date(2026, 12, 2))
    assert s.loc["2026-12-02"] == 59405.79
    fake_hourly(monkeypatch, {"2026-12-01": 8998.2, "2026-12-02": np.nan},
                {"2026-12-02 15:00": 9060.0, "2026-12-02 16:00": 9066.1},
                "Australia/Sydney")
    s, _, _ = data._yahoo_one(ASX, dt.date(2026, 11, 1), dt.date(2026, 12, 2))
    assert s.loc["2026-12-02"] == 9066.1


def test_a_market_whose_hourly_bars_miss_the_close_is_left_empty(monkeypatch):
    fake_hourly(monkeypatch, {"2026-12-01": 14067.2, "2026-12-02": np.nan},
                {"2026-12-02 16:00": 13911.99}, "Pacific/Auckland")
    s, _, _ = data._yahoo_one(NZ50, dt.date(2026, 11, 1), dt.date(2026, 12, 2))
    assert pd.isna(s.loc["2026-12-02"])


def test_a_day_with_no_hourly_bars_stays_empty(monkeypatch):
    fake_hourly(monkeypatch, {"2026-12-01": 8998.2}, {}, "Australia/Sydney")
    s, _, _ = data._yahoo_one(ASX, dt.date(2026, 11, 1), dt.date(2026, 12, 2))
    assert s.index[-1] == pd.Timestamp("2026-12-01")



SPX = next(i for i in all_instruments() if i.key == "spx")


def test_a_us_index_with_no_daily_bar_is_read_from_the_last_hourly_bar(monkeypatch):
    # 16 December 2026 at 19:11 New York: no daily bar for the S&P 500 yet.
    fake_hourly(monkeypatch, {"2026-12-14": 6984.58, "2026-12-15": 6893.46},
                {"2026-12-16 14:30": 6950.1, "2026-12-16 15:30": 6969.9},
                "America/New_York")
    s, _, _ = data._yahoo_one(SPX, dt.date(2026, 11, 1), dt.date(2026, 12, 16))
    assert s.loc["2026-12-16"] == 6969.9
    assert s.loc["2026-12-15"] == 6893.46

TREASURY_FILES = {
    "yield": "<G_NEW_DATE><BID_CURVE_DATE>01-DEC-26</BID_CURVE_DATE><BC_2YEAR>4.84"
             "</BC_2YEAR><BC_10YEAR>5.06</BC_10YEAR></G_NEW_DATE><G_NEW_DATE>"
             "<BID_CURVE_DATE>02-DEC-26</BID_CURVE_DATE><BC_2YEAR>4.86</BC_2YEAR>"
             "<BC_10YEAR>5.07</BC_10YEAR><BC_30YEAR>5.42</BC_30YEAR></G_NEW_DATE>",
    "real_yield": "<G_NEW_DATE><TIPS_CURVE_DATE>02-DEC-26</TIPS_CURVE_DATE>"
                  "<TC_10YEAR>   2.910988</TC_10YEAR></G_NEW_DATE>",
}


def test_the_treasury_file_gives_the_session_and_only_the_session(monkeypatch):
    monkeypatch.setattr(data, "_get", lambda url: TREASURY_FILES[url.split("/")[-1][:-4]])
    assert data._treasury(dt.date(2026, 12, 2)) == {
        "ust2y": 4.86, "ust10y": 5.07, "ust30y": 5.42, "real10y": 2.91}
    assert data._treasury(dt.date(2026, 12, 3)) == {}


def _fx_frame(**cols):
    return pd.DataFrame(cols, index=pd.to_datetime(["2026-11-30", "2026-12-01",
                                                    "2026-12-02"]))


ECB = pd.DataFrame({"USD": [1.0880, 1.0882, 1.0856], "IDR": [19950.0, 19980.2, 19988.1],
                    "ILS": [3.5400, 3.5296, 3.5440], "JPY": [173.6, 173.9, 175.17],
                    "EUR": [1.0, 1.0, 1.0]},
                   index=pd.to_datetime(["2026-11-30", "2026-12-01", "2026-12-02"]))


def test_a_currency_far_from_the_ecb_fix_loses_its_print():
    # USD/IDR as Yahoo served it on 2 December 2026, and USD/ILS whose close
    # of 1 December was the one out of line.
    raw = data._drop_bad_fx(_fx_frame(usdidr=[18300.0, 18249.0, 17852.4],
                                      usdils=[3.2540, 3.2868, 3.2470],
                                      usdjpy=[159.5, 159.61, 160.71]), ECB)
    assert pd.isna(raw.at[pd.Timestamp("2026-12-02"), "usdidr"])
    assert raw["usdidr"].dropna().index[-1] == pd.Timestamp("2026-12-01")
    # The close before was the bad one: neither it nor the change on it stands.
    assert raw["usdils"].dropna().index[-1] == pd.Timestamp("2026-11-30")
    # A major half a percent from the fix is the afternoon's trading.
    assert raw.at[pd.Timestamp("2026-12-02"), "usdjpy"] == 160.71


def test_a_day_the_ecb_did_not_fix_is_not_judged():
    raw = data._drop_bad_fx(_fx_frame(usdidr=[18300.0, 18360.0, 17852.4]),
                            ECB.iloc[:2])
    assert raw.at[pd.Timestamp("2026-12-02"), "usdidr"] == 17852.4


def _silver(last):
    return pd.Series([42.918, 43.273, last],
                     index=pd.to_datetime(["2026-11-30", "2026-12-01", "2026-12-02"]))


def test_after_the_reopen_a_future_is_read_at_its_settlement():
    # SI=F at 20:03 New York on 2 December 2026: 44.605 was the evening's
    # trading, 44.725 the settlement of the session just closed.
    meta = {"regularMarketTime": int(pd.Timestamp("2026-12-02 20:03",
                                                  tz="America/New_York").timestamp()),
            "previousClose": 44.725}
    assert data._settled(_silver(44.605), meta, dt.date(2026, 12, 2)).iloc[-1] == 44.725
    # Before the reopen previousClose is still the close of the day before.
    early = {"regularMarketTime": int(pd.Timestamp("2026-12-02 16:20",
                                                   tz="America/New_York").timestamp()),
             "previousClose": 43.273}
    assert data._settled(_silver(44.46), early, dt.date(2026, 12, 2)).iloc[-1] == 44.46
    # A run the next day for a past session: that bar is already final.
    late = dict(meta, regularMarketTime=meta["regularMarketTime"] + 86400)
    assert data._settled(_silver(44.725), late, dt.date(2026, 12, 2)).iloc[-1] == 44.725
