"""The client's review of the 3 and 4 December 2026 exports, point by point:
the correlation window, one snapshot time for markets that trade around the
clock, the calendar's prior figures, one status list, the curve's move, verbs
of a change of state, and what each source answered."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

from andra import analytics
from andra.data import MarketFrame, snapshot

DEC3 = dt.date(2026, 12, 3)


def _sessions(cal: str, start: str, end: str) -> pd.DatetimeIndex:
    s = mcal.get_calendar(cal).schedule(start_date=start, end_date=end)
    return pd.DatetimeIndex(s.index).normalize()


def _walk(days, seed):
    r = np.random.default_rng(seed).normal(0, 0.01, len(days))
    return pd.Series(100 * np.cumprod(1 + r), index=days)


def _frame():
    """The S&P 500 on NYSE sessions, the Nikkei on Tokyo's, the FTSE on
    London's and Bitcoin every day, to 3 December 2026."""
    raw = pd.DataFrame({
        "spx": _walk(_sessions("NYSE", "2026-06-01", "2026-12-03"), 1),
        "nky": _walk(_sessions("JPX", "2026-06-01", "2026-12-03"), 2),
        "ftse": _walk(_sessions("LSE", "2026-06-01", "2026-12-03"), 3),
        "btc": _walk(pd.date_range("2026-06-01", "2026-12-03"), 4),
    })
    return MarketFrame(px=raw.ffill(limit=3), snap=snapshot(raw), asof=DEC3,
                       missing=[], raw=raw)


# ------------------------------------------------- 1. the correlation window
def test_the_window_is_sixty_real_sessions_of_the_sp500():
    mf = _frame()
    # What the 3 December export did: 60 rows of a frame that runs every day
    # because Bitcoin does, from 5 October, which holds 43 NYSE sessions.
    old = mf.px[["spx"]].pct_change().tail(60).index
    assert old[0].date() == dt.date(2026, 10, 5)
    assert len(_sessions("NYSE", "2026-10-05", "2026-12-03")) == 43

    w = analytics.spx_correlation_window(mf)
    nyse = _sessions("NYSE", "2026-06-01", "2026-12-03")
    assert w["lookback_sessions"] == 60 and "sessions" not in w
    assert w["start"] == nyse[-60].date().isoformat() and w["end"] == "2026-12-03"
    assert "close-to-close" in w["return_definition"]
    assert "both markets traded" in w["alignment"]


def test_each_pair_says_what_it_was_computed_from():
    mf = _frame()
    w = analytics.spx_correlation_window(mf)
    nyse = _sessions("NYSE", "2026-06-01", "2026-12-03")[-60:]
    tokyo = _sessions("JPX", "2026-06-01", "2026-12-03")
    london = _sessions("LSE", "2026-06-01", "2026-12-03")
    nky, ftse = w["pairs"]["Nikkei 225"], w["pairs"]["FTSE 100"]
    # Japan's holidays (Respect for the Aged, the equinox, Sports Day,
    # Culture Day, Labour Thanksgiving) leave fewer pairs than sessions.
    assert nky["effective_pairs"] == nky["n_returns"] == len(nyse.intersection(tokyo))
    assert nky["effective_pairs"] < w["lookback_sessions"]
    assert ftse["effective_pairs"] == len(nyse.intersection(london))
    assert nky["first_obs"] == nyse.intersection(tokyo)[0].date().isoformat()
    assert nky["last_obs"] == "2026-12-03"
    # Each pair's return needs the market's close before it, so one more
    # close than returns at the least.
    assert nky["n_prices"] > nky["n_returns"]


def test_the_correlation_uses_only_days_both_markets_traded():
    mf = _frame()
    days = _sessions("NYSE", "2026-06-01", "2026-12-03")[-60:]
    tokyo = _sessions("JPX", "2026-06-01", "2026-12-03")
    spx = mf.raw["spx"].pct_change().reindex(days)
    nky = mf.raw["nky"].dropna().pct_change().reindex(days)
    both = pd.concat([spx, nky], axis=1).dropna()
    assert set(both.index) == set(days.intersection(tokyo))
    want = round(float(both.iloc[:, 0].corr(both.iloc[:, 1])), 2)
    assert analytics.spx_correlation(mf)["Nikkei 225"] == want


# ------------------------------------------------------------ 3. the calendar
from pathlib import Path   # noqa: E402

from andra import weekly   # noqa: E402

SITE = Path(__file__).parent / "data" / "site_calendar"


def _pages():
    return {p.stem: p.read_text(encoding="utf-8") for p in SITE.glob("*.html")}


def test_an_update_carries_the_earlier_estimate_of_its_own_quarter():
    # The 4 December export: "GDP, update, Q3 2026" (euro area, 7 December)
    # with prior +0.6% q/q, which is the second quarter. The third quarter's
    # flash was +0.4%.
    rows = weekly.daily_calendar(dt.date(2026, 12, 4), dt.date(2026, 12, 7), _pages())
    gdp = next(e for e in rows if e["event"] == "GDP, update, Q3 2026")
    assert gdp["region"] == "Euro area" and "prior" not in gdp
    assert gdp["release_date"] == "2026-12-07"
    assert gdp["reference_period"] == "Q3 2026"
    assert gdp["prior_period"] == "+0.6% q/q"
    assert gdp["previous_estimate"] == "+0.4% q/q"
    assert gdp["previous_estimate_release"] == {
        "date": "2026-11-13", "event": "GDP and employment, flash, Q3 2026"}


def test_a_first_estimate_has_no_previous_one():
    rows = weekly.daily_calendar(dt.date(2026, 10, 29), dt.date(2026, 10, 30), _pages())
    flash = next(e for e in rows if e["event"] == "GDP, preliminary flash, Q3 2026")
    assert flash["reference_period"] == "Q3 2026"
    assert flash["prior_period"] == "+0.6% q/q" and flash["previous_estimate"] is None
    # A company's column is the analysts' estimate, never a prior figure.
    assert not any("EPS" in e["prior_period"] for e in rows)


def test_an_eps_estimate_is_not_a_prior_figure():
    """9 December 2026: Costco went out with prior_period "Est. EPS 6.53,
    quarter to Aug 2026"."""
    from andra import weekly as w
    rows = w.daily_calendar(dt.date(2026, 12, 4), dt.date(2026, 12, 7), _pages())
    tol = next(e for e in rows if e["event"] == "Toll Brothers, Inc., TOL")
    assert (tol["eps_estimate"], tol["prior_period"], tol["reference_period"]) == (
        "4.84", "", None)
    assert w._EPS.search("Est. EPS 6.53, quarter to Aug 2026").group(1) == "6.53"
    assert w._QUARTER.search("Est. EPS 6.53, quarter to Aug 2026").group(0) == \
        "quarter to Aug 2026"


# ------------------------------------------------------ 4. one status list
def test_a_late_nzx50_is_excluded_as_late_never_closed():
    """3 December 2026: the NZX 50 traded (a Thursday in Wellington) and its
    close was a day late. The export listed it under its region's "closed"."""
    from verifiers import freshness
    nyse = _sessions("NYSE", "2026-06-01", "2026-12-03")
    nzx = _sessions("XNZE", "2026-06-01", "2026-12-02")     # 3 Dec not in yet
    raw = pd.DataFrame({"spx": _walk(nyse, 1), "nky": _walk(_sessions(
        "JPX", "2026-06-01", "2026-12-03"), 2), "nz50": _walk(nzx, 5)})
    mf = MarketFrame(px=raw.ffill(limit=3), snap=snapshot(raw), asof=DEC3,
                     missing=["oat10"], raw=raw)
    facts = analytics.fact_pack(mf)
    freshness.stamp_status(facts, pd.Timestamp("2026-12-03 17:30", tz="America/New_York").to_pydatetime())

    for old in ("closed", "series_not_yet_published", "series_off_session",
                "off_session_reasons", "series_without_print", "series_pending",
                "series_late"):
        assert old not in facts
    apac = next(r for r in facts["global_equities"]["regions"]
                if r["region"] == "Asia-Pacific")
    assert "closed" not in apac
    assert apac["excluded"] == [{"key": "nz50", "name": "NZX 50",
                                 "as_of": "2026-12-02", "reason": "late"}]
    st = facts["series_status"]
    assert st["nz50"] == {"market_status": "open", "data_status": "late"}
    assert st["spx"] == {"market_status": "open", "data_status": "available"}
    assert st["oat10"]["data_status"] == "missing"
    assert {"spx", "nky", "nz50", "oat10"} <= set(st)          # every series


def test_a_holiday_is_excluded_as_a_holiday():
    from verifiers import freshness
    nyse = _sessions("NYSE", "2026-06-01", "2026-11-23")
    jpx = _sessions("JPX", "2026-06-01", "2026-11-23")      # 23 Nov: Labour Thanksgiving
    assert jpx[-1].date() == dt.date(2026, 11, 20)
    raw = pd.DataFrame({"spx": _walk(nyse, 1), "nky": _walk(jpx, 2)})
    mf = MarketFrame(px=raw.ffill(limit=3), snap=snapshot(raw),
                     asof=dt.date(2026, 11, 23), missing=[], raw=raw)
    facts = analytics.fact_pack(mf)
    freshness.stamp_status(facts, pd.Timestamp("2026-11-23 17:30", tz="America/New_York").to_pydatetime())
    apac = next(r for r in facts["global_equities"]["regions"]
                if r["region"] == "Asia-Pacific")
    assert [(x["key"], x["reason"]) for x in apac["excluded"]] == [("nky", "holiday")]


# ------------------------------------------- 2. one time for 24-hour markets
DEC4 = dt.date(2026, 12, 4)


def _bars(values: dict[str, float], tz: str) -> pd.Series:
    """Hourly closes by New York opening time, indexed in the source's zone."""
    idx = pd.DatetimeIndex([pd.Timestamp(t, tz="America/New_York") for t in values])
    return pd.Series(list(values.values()), index=idx.tz_convert(tz))


# Yahoo's hourly bars of 3 and 4 December 2026 around the NYSE close.
EURUSD_BARS = _bars({"2026-12-03 14:00": 1.08202, "2026-12-03 15:00": 1.08155,
                     "2026-12-03 16:00": 1.08213, "2026-12-03 17:00": 1.08213,
                     "2026-12-04 14:00": 1.08331, "2026-12-04 15:00": 1.08331,
                     "2026-12-04 16:00": 1.08307, "2026-12-04 17:00": 1.08295}, "Europe/London")
BTC_BARS = _bars({"2026-12-03 15:00": 52463.07, "2026-12-03 16:00": 53632.73,
                  "2026-12-04 15:00": 48692.87, "2026-12-04 16:00": 47971.56}, "UTC")


def _fx_frame():
    nyse = _sessions("NYSE", "2026-06-01", "2026-12-04")
    raw = pd.DataFrame({"spx": _walk(nyse, 1),
                        "eurusd": _walk(pd.bdate_range("2026-06-01", "2026-12-04"), 6) / 100,
                        "btc": _walk(pd.date_range("2026-06-01", "2026-12-04"), 4) * 500})
    raw.loc["2026-12-04", "eurusd"] = 1.0830     # what the run read at 17:55
    return MarketFrame(px=raw.ffill(limit=3), snap=snapshot(raw), asof=DEC4,
                       missing=[], raw=raw)


def _fetch(ticker, start, end):
    return {"EURUSD=X": EURUSD_BARS, "BTC-USD": BTC_BARS}.get(ticker)


def test_the_snapshot_is_the_price_at_four_in_new_york():
    from andra import snapshot_time
    assert snapshot_time.at_snapshot(EURUSD_BARS, dt.date(2026, 12, 3)) == 1.08155
    assert snapshot_time.at_snapshot(BTC_BARS, DEC4) == 48692.87
    assert snapshot_time.stamp(DEC4) == "2026-12-04T16:00:00-05:00"
    assert {"eurusd", "usdjpy", "btc", "eth"} <= set(snapshot_time.keys())
    assert "dxy" not in snapshot_time.keys()


def test_prev_is_what_the_last_export_published_at_the_same_time():
    from andra import snapshot_time
    from verifiers import continuity
    before = {"date": "2026-12-03", "series": {
        "eurusd": {"last": 1.0816, "as_of": "2026-12-03",
                   "snapshot_at": "2026-12-03T16:00:00-05:00"},
        "btc": {"last": 52463.07, "as_of": "2026-12-03",
                "snapshot_at": "2026-12-03T16:00:00-05:00"}}}
    mf = _fx_frame()
    fixed = snapshot_time.fix(mf, before, fetch=_fetch)
    assert fixed["eurusd"] == {"snapshot_at": "2026-12-04T16:00:00-05:00", "prev_basis": None}
    facts = analytics.fact_pack(mf)
    eur = next(r for r in facts["fx"] if r["key"] == "eurusd")
    btc = next(r for r in facts["digital"] if r["key"] == "btc")
    assert (eur["last"], eur["prev"], eur["prev_as_of"]) == (1.0833, 1.0816, "2026-12-03")
    assert eur["time"] == eur["snapshot_at"] == "2026-12-04T16:00:00-05:00"
    assert eur["chg"] == round(100 * (1.08331 / 1.0816 - 1), 2)
    assert btc["prev"] == 52463.07 and "prev_basis" not in btc
    assert continuity.breaks(before, facts) == []


def test_a_prev_taken_another_way_says_why():
    """The 3 December export quoted EUR/USD at 18:01 New York (1.0819) and
    Bitcoin at 53,516.87; the 4 December one gave prevs of 1.0844 and
    52,760.89. The next export rebuilds prev at 16:00 and says so."""
    from andra import snapshot_time
    from verifiers import continuity
    before = {"date": "2026-12-03", "series": {
        "eurusd": {"last": 1.0819, "as_of": "2026-12-03", "snapshot_at": None},
        "btc": {"last": 53516.87, "as_of": "2026-12-03", "snapshot_at": None}}}
    mf = _fx_frame()
    snapshot_time.fix(mf, before, fetch=_fetch)
    facts = analytics.fact_pack(mf)
    eur = next(r for r in facts["fx"] if r["key"] == "eurusd")
    assert eur["prev"] == 1.0816 and eur["prev_basis"].startswith("fixing change")
    found = {b["key"]: b for b in continuity.breaks(before, facts)}
    assert set(found) == {"eurusd", "btc"}
    assert all(b["prev_basis"] for b in found.values())


def test_continuity_flags_the_breaks_of_3_and_4_december():
    """The rows as the two exports printed them."""
    from verifiers import continuity
    dec3 = {"date": "2026-12-03",
            "fx": [{"key": "eurusd", "last": 1.0819, "prev": 1.0858, "as_of": "2026-12-03"}],
            "digital": [{"key": "btc", "last": 53516.87, "prev": 58867.99,
                         "as_of": "2026-12-03"}],
            "us_equity": [{"key": "spx", "last": 7361.4, "prev": 7342.1, "as_of": "2026-12-03"}]}
    dec4 = {"date": "2026-12-04",
            "fx": [{"key": "eurusd", "last": 1.083, "prev": 1.0844, "as_of": "2026-12-04"}],
            "digital": [{"key": "btc", "last": 45981.25, "prev": 52760.89,
                         "as_of": "2026-12-04"}],
            "us_equity": [{"key": "spx", "last": 7297.07, "prev": 7361.4, "as_of": "2026-12-04"}]}
    assert [(b["key"], b["published_last"], b["prev"], b["prev_basis"])
            for b in continuity.breaks(dec3, dec4)] == [
        ("btc", 53516.87, 52760.89, None), ("eurusd", 1.0819, 1.0844, None)]


def test_a_close_revised_by_its_source_says_so():
    from andra import snapshot_time
    mf = _fx_frame()
    spx_prev = float(mf.snap.at["spx", "prev"])
    before = {"date": "2026-12-03", "series": {
        "spx": {"last": round(spx_prev + 1.25, 2), "as_of": "2026-12-03"}}}
    why = snapshot_time.revisions(mf, before)
    assert why["spx"].startswith("revision: the export of 2026-12-03 published")
    facts = analytics.fact_pack(mf)
    assert facts["us_equity"][0]["prev_basis"] == why["spx"]


# ------------------------------------------- 6. verbs of a change of state
def _labelled(rb="Defensive", two_ten=22.0, spx_vs50=-3.49, streak=-1, before=None):
    facts = {"date": "2026-12-04", "risk_barometer": {"label": rb},
             "curve": {"2s10s": {"bp": two_ten}},
             "technicals": [{"key": "spx", "name": "S&P 500", "vs_ma50_pct": spx_vs50,
                             "streak_sessions": streak}]}
    if before is not None:
        facts["previous_labels"] = {"date": "2026-12-03", "labels": before}
    return facts


def _state(facts, text):
    from verifiers import claims
    return [f for f in claims.verify({"desk_view": text}, facts) if f.check == "state_change"]


def test_turned_needs_another_label_yesterday():
    from andra import history
    yesterday = history.labels(_labelled(rb="Neutral", streak=2))
    assert yesterday["risk_barometer"] == "Neutral"
    assert yesterday["technicals.spx.streak"] == "up"
    ok = _labelled(before=yesterday)
    assert _state(ok, "The risk barometer turned Defensive.") == []
    assert _state(ok, "The S&P 500 turned lower after two gains.") == []

    same = _labelled(before=history.labels(_labelled()))      # Defensive both days
    bad = _state(same, "Risk appetite flipped to Defensive as Bitcoin fell.")
    assert [f.found for f in bad] == ["Defensive -> Defensive"]
    assert _state(same, "The barometer moved into Defensive territory.")
    assert _state(same, "The S&P 500 turned lower.")          # it fell the day before too


def test_a_curve_sign_or_a_moving_average_side_that_did_not_change_fails():
    from andra import history
    same = _labelled(before=history.labels(_labelled()))
    assert _state(same, "The 2s10s spread turned positive.")
    assert _state(same, "The S&P 500 flipped below its 50-day average.")
    changed = _labelled(before=history.labels(_labelled(two_ten=-3.0, spx_vs50=1.2)))
    assert _state(changed, "The 2s10s spread turned positive.") == []
    assert _state(changed, "The S&P 500 flipped below its 50-day average.") == []


def test_without_an_earlier_export_a_change_of_state_cannot_be_said():
    f = _state(_labelled(), "The risk barometer turned Defensive.")
    assert len(f) == 1 and "no earlier label" in f[0].message


def test_other_uses_of_turned_are_left_alone():
    same = _labelled(before={})
    for text in ("Attention turned to Friday's payrolls.",
                 "The dollar turned local gains into losses for a dollar investor.",
                 "Investors turned to Treasuries."):
        assert _state(same, text) == []


# ------------------------------------------- 7. what each source answered
def test_each_response_is_kept_with_its_hash_and_time(monkeypatch, tmp_path):
    import hashlib
    import json
    import sys
    import types

    from andra import data, raw
    from andra.universe import all_instruments
    raw._seen.clear()

    boc = ("\"Bank of Canada\"\n\"OBSERVATIONS\"\n\"date\",\"BD.CDN.10YR.DQ.YLD\"\n"
           "\"2026-12-02\",\"3.41\"\n\"2026-12-03\",\"3.38\"\n")
    monkeypatch.setattr(data, "_get", lambda url: boc)
    cgb = next(i for i in all_instruments() if i.key == "cgb10")
    data._official([cgb], dt.date(2026, 11, 1), DEC3)

    class Ticker:
        def __init__(self, symbol):
            self.history_metadata = {"regularMarketPrice": 7361.4,
                                     "regularMarketTime": 1764795600,
                                     "exchangeTimezoneName": "America/New_York"}

        def history(self, **kw):
            idx = pd.DatetimeIndex(["2026-12-02", "2026-12-03"], tz="America/New_York")
            return pd.DataFrame({"Close": [7342.1, 7361.4]}, index=idx)

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    spx = next(i for i in all_instruments() if i.key == "spx")
    data._yahoo_one(spx, dt.date(2026, 11, 1), DEC3)

    f = raw.write(DEC3, tmp_path)
    assert f == tmp_path / "2026-12-03" / "sources.jsonl"
    rows = {r["key"]: r for r in map(json.loads, f.read_text().splitlines())}
    c = rows["cgb10"]
    assert c["source"] == "official" and c["request"] == "boc:BD.CDN.10YR.DQ.YLD"
    assert c["sha256"] == hashlib.sha256(boc.encode()).hexdigest()
    assert c["bytes"] == len(boc.encode())
    assert c["last"] == [["2026-12-02T00:00:00", 3.41], ["2026-12-03T00:00:00", 3.38]]
    assert dt.datetime.strptime(c["received_at"], "%Y-%m-%dT%H:%M:%S.%fZ")
    s = rows["spx"]
    assert (s["source"], s["market_price"], s["market_time"]) == ("yahoo", 7361.4, 1764795600)
    assert s["last"][-1] == ["2026-12-03T00:00:00-05:00", 7361.4]
    assert raw.write(DEC3, tmp_path) is None            # nothing new to write


def test_no_key_is_ever_written_with_a_response(monkeypatch, tmp_path):
    import sys
    import types

    from andra import data, raw
    from andra.universe import all_instruments
    raw._seen.clear()
    monkeypatch.setenv("FRED_API_KEY", " secret-fred-key ")

    class Fred:
        def __init__(self, api_key):
            assert api_key == "secret-fred-key"

        def get_series(self, ticker, **kw):
            return pd.Series([4.0, 4.1], index=pd.to_datetime(["2026-12-02", "2026-12-03"]))

    monkeypatch.setitem(sys.modules, "fredapi", types.SimpleNamespace(Fred=Fred))
    fred = [i for i in all_instruments() if i.src == "fred"][:2]
    data._fred(fred, dt.date(2026, 11, 1), DEC3)
    text = raw.write(DEC3, tmp_path).read_text()
    assert "secret-fred-key" not in text and text.count("\n") == 2


# ------------------------------------------------- 9 December 2026 hold
def test_a_losing_run_before_a_single_gain_is_read_as_losing():
    """Run 223 held the 9 December note: "its single session higher follows a
    4-session losing streak" was read as a run of 4 up (the "higher" before
    it), though the Russell 2000 was +1 after -4."""
    from verifiers import claims
    facts = {"date": "2026-12-09", "technicals": [
        {"key": "rut", "name": "Russell 2000", "streak_sessions": 1,
         "prior_streak_sessions": -4}]}
    ok = ("The Russell 2000 trades 1.30% below its 50-day average, and its single "
          "session higher follows a 4-session losing streak.")
    assert [f for f in claims.verify({"equities": ok}, facts) if f.check == "streak"] == []
    bad = "The Russell 2000 extended a 4-session winning streak, its single session higher."
    assert [f.check for f in claims.verify({"equities": bad}, facts)] == ["streak"]


# ------------------------------------------------ 10 December 2026 hold
def test_a_denied_claim_is_not_the_claim():
    """Run 234 held the 10 December note on two true sentences, each saying
    the opposite of what the check looks for."""
    from verifiers import claims
    facts = {"date": "2026-12-10",
             "us_equity": [{"key": "spx", "name": "S&P 500", "chg": -2.91, "as_of": "2026-12-10"}],
             "factors": [{"key": "rsp", "name": "S&P 500 equal weight", "chg": -2.75,
                          "as_of": "2026-12-10"}],
             "cross_asset_correlation_60d": {"Gold vs Dollar index": -0.16}}
    broad = ("Breadth was poor by the headline count, but the equal-weight S&P 500 (RSP) "
             "fell -2.75% against the cap-weighted index's -2.91%, which means the decline "
             "was broad rather than concentrated in the largest names.")
    weak = ("Gold's 60-session correlation with the dollar index, at -0.16, is in our "
            "reading too weak to call the usual inverse pairing between the two.")
    found = {f.check for f in claims.verify({"equities": broad, "correlation": weak}, facts)}
    assert not found & {"breadth", "usual_relationship"}
    # Said as fact, both still fail.
    narrow = "The decline was concentrated in the largest names, a narrow market."
    usual = "Gold fell as the dollar rose, the usual inverse pairing at work."
    found = {f.check for f in claims.verify({"equities": narrow, "correlation": usual}, facts)}
    assert {"breadth", "usual_relationship"} <= found


def test_the_dollar_gaining_against_every_currency_means_they_fell():
    from verifiers import claims
    moves = {"JPY": -0.38, "CAD": -0.83, "GBP": -1.15, "EUR": -1.22, "AUD": -1.48,
             "CHF": -1.50, "NZD": -1.51}
    facts = {"date": "2026-12-10", "fx_analysis": {"strength_vs_usd": {"d1": [
        {"currency": c, "vs_usd": v} for c, v in moves.items()]}}}
    ok = ("The dollar index rose 0.97% to 105.67 and gained against every G10 currency "
          "in the pack.")
    bad = "Every G10 currency rose against the dollar."
    assert [f for f in claims.verify({"fx": ok}, facts) if f.check == "universal"] == []
    assert [f.check for f in claims.verify({"fx": bad}, facts)].count("universal") == 1


def test_second_worst_is_checked_as_second():
    """Run 235 held the 10 December note: "the SMI's ... -2.87% dollar loss,
    the second worst in the group on that basis, behind Sweden's OMX
    Stockholm 30 at -2.99%, the region's worst in dollar terms" was read as
    the SMI being called the worst."""
    import json
    from pathlib import Path

    from verifiers import claims
    facts = json.loads((Path(__file__).parent / "data" / "dec10_europe.json").read_text())
    ok = ("The Swiss franc's weaker showing made the SMI's -1.39% local loss a -2.87% "
          "dollar loss, the second worst in the group on that basis, behind Sweden's "
          "OMX Stockholm 30 at -2.99%, the region's worst in dollar terms.")
    assert [f for f in claims.verify({"europe": ok}, facts) if f.check == "ranking"] == []
    for bad in ("The SMI's -2.87% dollar loss was the worst in the group on that basis.",
                "The SMI's -2.87% dollar loss was the third worst in the group."):
        assert [f.check for f in claims.verify({"europe": bad}, facts)].count("ranking") == 1


def test_false_rankings_of_17_december():
    """Run 256 held the 17 December 2026 note on a sentence that named the
    FTSE MIB as leader and the STOXX 600 in the next clause, and run 257 drew
    three more false failures from the same checks."""
    import json
    from pathlib import Path

    from verifiers import claims
    facts = json.loads((Path(__file__).parent / "data" / "dec17_rankings.json").read_text())
    ok = {
        "takeaways": "Europe closed broadly higher with all 11 tracked indices up, led by "
                     "the FTSE MIB's +2.04%, and the STOXX 600 broke a five-session losing "
                     "streak with a +1.20% gain.",
        "international": "All 11 benchmarks closed higher, led by Italy's FTSE MIB (+2.04%) "
                         "and with Belgium's BEL 20 the laggard at just +0.17%. Europe rose, "
                         "led by Italy's FTSE MIB (+2.04%), with Switzerland's SMI and "
                         "Belgium's BEL 20 the weakest at +0.17% each. All six US indices "
                         "rose, with the Nasdaq 100's +4.39% the best in any region globally "
                         "and the S&P MidCap 400's +1.66% the US's weakest print.",
        "equities": "The Russell 2000's streak turned from -4 to +2, though the small-cap "
                    "index remains 2.93% below its 50-day average.",
    }
    got = [f for f in claims.verify(ok, facts) if f.check in ("ranking", "state_change")]
    assert got == []
    bad = {"asia": "Japan's Nikkei 225 led the region with a 2.99% gain.",
           "europe": "Europe rose, led by the BEL 20 and the SMI."}
    assert [f.check for f in claims.verify(bad, facts)].count("ranking") == 3


def test_a_suspect_series_named_only_to_withhold_it_passes():
    """Run 258 held the 17 December 2026 note on "both WTI and Brent are
    marked suspect: we withhold the figures pending review"."""
    import json
    from pathlib import Path

    from verifiers import claims
    facts = json.loads((Path(__file__).parent / "data" / "dec17_rankings.json").read_text())
    facts["commodities"] = [{"key": "wti", "name": "WTI crude", "last": 81.51, "chg": 4.05,
                             "date": "2026-12-17", "as_of": "2026-12-17", "suspect": True}]
    ok = "Both WTI and Brent are marked suspect: we withhold the figures pending review."
    bad = ("WTI rose 4.05% to 81.51, withheld pending review.", "WTI rose sharply.")
    assert [f for f in claims.verify({"commodities": ok}, facts)
            if f.check == "suspect_series"] == []
    for b in bad:
        assert [f.check for f in claims.verify({"commodities": b}, facts)].count("suspect_series") == 1


def test_an_earnings_date_carries_the_quarter_reported_not_the_last_one():
    # 22 December 2026: the calendar gave Paychex, KB Home and Oracle Japan
    # the quarter to August, ended 113 days before; they report the quarter
    # to November.
    rows = weekly.daily_calendar(dt.date(2026, 12, 21), dt.date(2026, 12, 22), _pages())
    got = {e["event"]: e["reference_period"] for e in rows if e.get("eps_estimate")}
    assert got["Paychex, Inc., PAYX"] == "quarter to Nov 2026"
    assert got["KB Home, KBH"] == "quarter to Nov 2026"
    assert weekly.reported_period("quarter to Nov 2026", "2026-12-17") == "quarter to Nov 2026"
    assert weekly.reported_period("quarter to Oct 2026", "2026-11-23") == "quarter to Oct 2026"
    assert weekly.reported_period("quarter to Dec 2026", "2026-12-22") is None
    assert weekly.reported_period("quarter to Feb 2026", "2026-12-22") is None
