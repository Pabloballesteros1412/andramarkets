"""Brent on 1, 2 and 3 December 2026, and the rules behind the fix.

The published notes quoted Brent on the March contract, which the vendor's
continuous series had moved to early:

    1 December  published 92.00 (-3.83%)    market 94.79 (+4.81%)
    2 December  published 92.66             market 95.33
    3 December  published 90.15 (-2.71%),   market 92.94 (-2.5%), prev 95.33
                prev 92.66

The vendor is simulated with the closes of both contracts. The tests read
Brent the way the agent does (data._yahoo_one) and check the close and the
change against the market's.
"""
from __future__ import annotations

import datetime as dt
import json

import pandas as pd
import pytest

from andra import data
from andra.universe import all_instruments

try:                                    # not in the code before the fix
    from andra import futures
except ImportError:                     # pragma: no cover
    futures = None

NY = "America/New_York"
DAYS = ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]
FEB = dict(zip(DAYS, [90.44, 94.79, 95.33, 92.94]))      # BZG27, the reference
MAR = dict(zip(DAYS, [95.66, 92.00, 92.66, 90.15]))      # BZH27


class FakeTicker:
    """The vendor on the evening of `day`. BZ=F quotes March on the day and
    February the day before, as it did around its early roll."""

    def __init__(self, symbol: str, day: str):
        self.symbol, self.day = symbol, day
        upto = [d for d in DAYS if d <= day]
        if symbol == "BZ=F":
            closes = {d: FEB[d] for d in upto[:-1]} | {day: MAR[day]}
        elif symbol == "BZG27.NYM":
            closes = {d: FEB[d] for d in upto}
        elif symbol == "BZH27.NYM":
            closes = {d: MAR[d] for d in upto}
        else:
            closes = None                   # no such contract
        self.closes = closes
        when = pd.Timestamp(f"{day} 14:30", tz=NY)
        self.history_metadata = {} if closes is None else {
            "regularMarketPrice": closes[day], "regularMarketTime": int(when.timestamp()),
            "exchangeTimezoneName": NY, "exchangeName": "NYM",
            "previousClose": closes[upto[-2]] if len(upto) > 1 else None}

    def history(self, start=None, end=None, raise_errors=False, **_):
        if self.closes is None:
            raise ValueError(f"{self.symbol}: no data")
        s = pd.Series(self.closes, dtype=float)
        s.index = pd.to_datetime(s.index)
        s = s[(s.index >= pd.Timestamp(start)) & (s.index < pd.Timestamp(end))]
        return pd.DataFrame({"Close": s})


@pytest.fixture()
def brent_on(monkeypatch, tmp_path):
    import yfinance as yf
    monkeypatch.setattr(data.time, "sleep", lambda s: None)
    ins = next(i for i in all_instruments() if i.key == "brent")

    def read(day: str):
        monkeypatch.setattr(yf, "Ticker", lambda symbol: FakeTicker(symbol, day))
        d = dt.date.fromisoformat(day)
        s, _, contract = data._yahoo_one(ins, d - dt.timedelta(days=10), d)
        s = s.dropna()
        return float(s.iloc[-1]), float(s.iloc[-2]), contract
    return read


@pytest.mark.parametrize("day, last, prev, chg", [
    ("2026-12-01", 94.79, 90.44, 4.81),
    ("2026-12-02", 95.33, 94.79, 0.57),
    ("2026-12-03", 92.94, 95.33, -2.51),
])
def test_brent_is_the_reference_contract_close(brent_on, day, last, prev, chg):
    got_last, got_prev, contract = brent_on(day)
    assert round(got_last, 2) == last
    assert round(got_prev, 2) == prev
    assert round((got_last / got_prev - 1) * 100, 2) == chg
    assert contract["symbol"] == "BZG27"


def test_a_settlement_other_than_the_published_close_is_a_revision(brent_on):
    # Had the 2 December note said 95.21 (a last trade), against BZG27's
    # settlement of 95.33, the 3 December
    # row keeps the settlement and says why it is not the figure published
    # (snapshot_time.revisions, against data/history/).
    from types import SimpleNamespace
    from andra import snapshot_time
    last, prev, contract = brent_on("2026-12-03")
    assert (last, prev) == (92.94, 95.33)
    snap = pd.DataFrame([{"key": "brent", "last": last, "prev": prev,
                          "prev_as_of": "2026-12-02"}]).set_index("key")
    previous = {"date": "2026-12-02",
                "series": {"brent": {"last": 95.21, "as_of": "2026-12-02"}}}
    got = snapshot_time.revisions(SimpleNamespace(snap=snap), previous)
    assert got["brent"].startswith("revision: the export of 2026-12-02 published 95.21 ")
    assert "95.33" in got["brent"]


# ----------------------------------------------------- the exchange's rules
@pytest.mark.parametrize("root, day, code", [
    ("BZ", "2026-11-30", "BZF27"),      # January's last trading day
    ("BZ", "2026-12-01", "BZG27"),
    ("BZ", "2026-12-31", "BZG27"),      # February's last trading day
    ("BZ", "2027-01-04", "BZH27"),
    ("CL", "2026-11-20", "CLZ26"),      # 25 Nov is a Wednesday: three days before
    ("CL", "2026-11-23", "CLF27"),
    ("CL", "2026-12-21", "CLF27"),      # 25 Dec is a holiday: four days before
    ("CL", "2026-12-22", "CLG27"),
    ("NG", "2026-12-29", "NGF27"),
    ("NG", "2026-12-30", "NGG27"),
    ("GC", "2026-11-30", "GCZ26"),
    ("GC", "2026-12-01", "GCG27"),
    ("SI", "2026-12-03", "SIH27"),
    ("PL", "2026-12-03", "PLF27"),
    ("ZS", "2026-12-03", "ZSF27"),
    ("SB", "2026-12-03", "SBH27"),
])
def test_reference_contract_follows_the_exchange_rule(root, day, code):
    assert futures.reference(root, dt.date.fromisoformat(day)) == code


def test_every_future_in_the_universe_has_a_rule():
    roots = [i.ticker[:-2] for i in all_instruments() if i.ticker.endswith("=F")]
    assert roots and all(futures.root_of(f"{r}=F") for r in roots)


# ------------------------------------------- the exchange's settlement
# ICE's replies on 4 December 2026, cut to three months and five sessions.
ICE_LIST = json.dumps([
    {"marketId": 6018424, "marketStrip": "Feb27", "lastPrice": 90.94},
    {"marketId": 6018436, "marketStrip": "Mar27", "lastPrice": 88.34},
    {"marketId": 6018416, "marketStrip": "Apr27", "lastPrice": 86.23}])
ICE_FEB = json.dumps({"bars": [
    ["Fri Nov 27 00:00:00 2026", 90.84], ["Mon Nov 30 00:00:00 2026", 90.44],
    ["Tue Dec 01 00:00:00 2026", 94.79], ["Wed Dec 02 00:00:00 2026", 95.33],
    ["Thu Dec 03 00:00:00 2026", 92.94]]})
ICE_WTI = json.dumps([{"marketId": 5869854, "marketStrip": "Jan27"}])
ICE_JAN = json.dumps({"bars": [["Wed Dec 02 00:00:00 2026", 86.99],
                               ["Thu Dec 03 00:00:00 2026", 84.36]]})


def _ice(url):
    if "contract-data" in url:
        return ICE_LIST if "productId=254" in url else ICE_WTI
    if "marketId=6018424" in url:
        return ICE_FEB
    if "marketId=5869854" in url:
        return ICE_JAN
    return json.dumps({"bars": []})


def test_ice_settlements_are_read_by_contract():
    from andra import settlements
    assert settlements.contracts(ICE_LIST, "BZ") == {
        "BZG27": 6018424, "BZH27": 6018436, "BZJ27": 6018416}
    for day, settle, prev in (("2026-12-01", 94.79, 90.44), ("2026-12-02", 95.33, 94.79),
                              ("2026-12-03", 92.94, 95.33)):
        assert settlements.parse(ICE_FEB, dt.date.fromisoformat(day)) == {
            "settle": settle, "prev": prev}
    got = settlements.fetch(dt.date(2026, 12, 3), get=_ice)
    assert got == {"BZG27": {"settle": 92.94, "prev": 95.33},
                   "CLF27": {"settle": 84.36, "prev": 86.99}}


def test_a_session_ice_has_not_published_is_left_out():
    from andra import settlements
    assert settlements.parse(ICE_FEB, dt.date(2026, 12, 4)) is None
    assert settlements.fetch(dt.date(2026, 12, 4), get=_ice) == {}

    def down(url):
        raise OSError("HTTP Error 403: Forbidden")
    assert settlements.fetch(dt.date(2026, 12, 3), get=down) is None


def _pack(last, prev, contract="BZG27"):
    row = {"key": "brent", "name": "Brent crude", "last": last, "prev": prev,
           "chg": (last / prev - 1) * 100, "contract": contract,
           "as_of": "2026-12-03", "date": "2026-12-03"}
    return {"date": "2026-12-03", "commodities": [row]}


def _settlement(facts, settled):
    from verifiers import crosscheck
    return crosscheck.settlement(facts, settled)


SETTLED = {"BZG27": {"settle": 92.94, "prev": 95.33}}


@pytest.mark.parametrize("last, prev, held", [
    (92.94, 95.33, False),              # the market's close
    (93.31, 95.70, False),              # 0.4% apart, same change
    (93.50, 95.90, True),               # 0.6% apart
    (92.94, 95.66, True),               # change 0.35 points apart
    (90.15, 92.66, True),               # what went out on 3 December
])
def test_crude_against_the_settlement(last, prev, held):
    failures, detail = _settlement(_pack(last, prev), SETTLED)
    assert bool(failures) is held
    assert all(f.severity == "suspect" for f in failures)


# 15 December 2026: ICE answered the runner with 403 Forbidden all evening
# and the note was held. Crude now goes out unchecked, with a warning.
def test_crude_goes_out_unchecked_when_the_settlement_cannot_be_read():
    failures, detail = _settlement(_pack(92.94, 95.33), None)
    assert [f.severity for f in failures] == ["warn"]
    assert detail["brent"]["status"] == "unchecked"
    failures, _ = _settlement(_pack(92.94, 95.33, contract="BZH27"), SETTLED)
    assert [f.severity for f in failures] == ["warn"]   # no settlement for that contract
    import verifiers
    assert verifiers.blocking(failures) == []           # the note goes out


# ICE published the settlements of 9 December 2026 between 18:22 and 19:02
# New York; the run of 18:13 read Brent's last trade (90.11) instead of its
# settlement (89.70).
def test_the_run_waits_for_the_sessions_settlements():
    from andra import settlements
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    day = dt.date(2026, 12, 9)
    both = {"BZG27": {"settle": 89.70, "prev": 90.75},
            "CLF27": {"settle": 82.01, "prev": 82.29}}
    replies = [{}, {"CLF27": both["CLF27"]}, both]
    clock = [dt.datetime(2026, 12, 9, 18, 13, tzinfo=ny)]
    slept = []

    def sleep(s):
        slept.append(s)
        clock[0] += dt.timedelta(seconds=s)
    got = settlements.wait(day, fetch_=lambda d: replies.pop(0),
                           now=lambda: clock[0], sleep=sleep)
    assert got == both and slept == [600, 600]


def test_the_wait_stops_at_the_deadline():
    from andra import settlements
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    clock = [dt.datetime(2026, 12, 9, 19, 45, tzinfo=ny)]

    def sleep(s):
        clock[0] += dt.timedelta(seconds=s)
    got = settlements.wait(dt.date(2026, 12, 9), fetch_=lambda d: {},
                           now=lambda: clock[0], sleep=sleep)
    assert got == {} and clock[0].hour == 20
    # ICE refusing the runner: no wait at all
    assert settlements.wait(dt.date(2026, 12, 15), fetch_=lambda d: None,
                            now=lambda: clock[0], sleep=lambda s: 1 / 0) is None
    # a past session already settled: no wait
    assert settlements.wait(dt.date(2026, 12, 3), fetch_=lambda d: {"BZG27": 1, "CLF27": 1},
                            sleep=lambda s: 1 / 0) == {"BZG27": 1, "CLF27": 1}


def test_crude_is_read_again_once_settled_and_nothing_else(monkeypatch):
    # 9 December 2026: the first read (18:08 New York) had Brent's last trade,
    # 90.11; read after ICE's settlement, 89.70. The Nikkei, read once, keeps
    # its 9 December close instead of the next session's.
    import pandas as pd
    from andra import data
    days = pd.to_datetime(["2026-12-08", "2026-12-09"])
    calls, order = [], []

    def yahoo(instrs, start, end):
        calls.append(sorted(i.key for i in instrs))
        first = len(calls) == 1
        cols = {i.key: [100.0, 101.0] for i in instrs}
        if "brent" in cols:
            cols["brent"] = [90.75, 90.11 if first else 89.70]
        if "nky" in cols:
            cols["nky"] = [60012.33, 59354.99 if first else 60500.0]
        return pd.DataFrame(cols, index=days)

    monkeypatch.setattr(data, "_yahoo", yahoo)
    monkeypatch.setattr(data, "PROVIDERS", {"yahoo": yahoo})
    monkeypatch.setattr(data, "_treasury", lambda asof: {})
    monkeypatch.setattr(data, "_ecb_fixes", lambda: (_ for _ in ()).throw(OSError("off")))
    mf = data.load(dt.date(2026, 12, 9), settle=lambda: order.append("settled"))
    assert order == ["settled"] and calls[1] == ["brent", "wti"]
    assert mf.raw.at[days[1], "brent"] == 89.70
    assert mf.raw.at[days[1], "nky"] == 59354.99


# At 19:07 New York on 11 December 2026 ICE had settled the session (WTI
# 77.20, Brent 84.77) but the vendor still gave the last trade (76.95, 84.49),
# and the cross-check held the note on a change 0.31 points away.
def test_crude_goes_out_on_the_settlement_once_ice_has_it():
    days = pd.to_datetime(["2026-12-09", "2026-12-10", "2026-12-11"])
    df = pd.DataFrame({"wti": [82.01, 81.91, 76.95], "brent": [89.70, 90.18, 84.49],
                       "gold": [1.0, 2.0, 3.0]}, index=days)
    df.attrs["contracts"] = {
        "wti": {"symbol": "CLF27", "last": 76.95, "prev": 81.91},
        "brent": {"symbol": "BZG27", "last": 84.49, "prev": 90.18}}
    settled = {"CLF27": {"settle": 77.20, "prev": 81.91},
               "BZG27": {"settle": 84.77, "prev": 90.18}}
    data._on_settlement(df, settled, dt.date(2026, 12, 11))
    assert df["wti"].tolist() == [82.01, 81.91, 77.20]
    assert df["brent"].tolist() == [89.70, 90.18, 84.77]
    assert df.attrs["contracts"]["wti"] == {"symbol": "CLF27", "last": 77.20, "prev": 81.91}
    assert df["gold"].tolist() == [1.0, 2.0, 3.0]
    _, detail = _settlement(_pack(84.77, 90.18), settled)
    assert detail["brent"]["status"] == "passed"


def test_a_close_far_from_the_settlement_is_replaced_by_it():
    # 18 December 2026: Brent read 0.51% from the settlement of BZG27 was
    # left as read and the cross-check held the note twice.
    days = pd.to_datetime(["2026-12-17", "2026-12-18"])
    df = pd.DataFrame({"brent": [89.66, 88.00]}, index=days)
    df.attrs["contracts"] = {"brent": {"symbol": "BZG27", "last": 88.00, "prev": 89.66}}
    data._on_settlement(df, {"BZG27": {"settle": 88.45, "prev": 89.66}}, dt.date(2026, 12, 18))
    assert df["brent"].tolist() == [89.66, 88.45]
    _, detail = _settlement(_pack(88.45, 89.66), {"BZG27": {"settle": 88.45, "prev": 89.66}})
    assert detail["brent"]["status"] == "passed"
    # nothing to do without a settlement, or before the session's row
    df = pd.DataFrame({"wti": [81.91, 70.00]}, index=pd.to_datetime(["2026-12-10", "2026-12-11"]))
    df.attrs["contracts"] = {"wti": {"symbol": "CLF27", "last": 70.00, "prev": 81.91}}
    data._on_settlement(df, None, dt.date(2026, 12, 11))
    data._on_settlement(df, {"CLF27": {"settle": 77.20, "prev": 81.91}}, dt.date(2026, 12, 12))
    assert df["wti"].tolist() == [81.91, 70.00]
