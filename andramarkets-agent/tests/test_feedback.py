"""The client's review of the 2 December 2026 fact pack, point by point:
unrounded values, dates on derived figures, timestamps, market and data
status, methodology, the crude reference contract, exact extremes, and
readings marked as readings. (The calendar is in test_calendar.py.)"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import pandas as pd
import pytest

import replay
import run_daily
import verifiers
from andra import data, fx
from andra.analytics import decimals, fact_pack, fresh_extremes, technicals
from andra.data import MarketFrame, snapshot
from andra import narrative
from andra.narrative import for_writer
from demo_fixture import synthetic_frame
from verifiers import claims, consistency, crosscheck, freshness

DAY = dt.date(2026, 12, 2)
ROOT = Path(__file__).resolve().parent.parent
DAYS = Path(os.getenv("ANDRA_VERIFY_DAYS") or ROOT / "replay")


@pytest.fixture()
def mf():
    return synthetic_frame(DAY)


@pytest.fixture()
def facts(mf):
    out = fact_pack(mf)
    out["fx_analysis"] = fx.fx_facts(mf)
    verifiers.verify_facts(out)
    return out


def _checks(failures, name):
    return [f for f in failures if f.check == name]


# ------------------------------------------------------------ 1. precision
def test_calc_holds_the_unrounded_value_of_what_is_shown(mf, facts):
    spx = next(r for r in facts["us_equity"] if r["key"] == "spx")
    exact = facts["calc"]["us_equity"]["spx"]
    assert exact["chg"] == mf.snap.at["spx", "chg"]            # as computed
    assert spx["chg"] == round(exact["chg"], 2) and spx["chg"] != exact["chg"]
    eur = facts["calc"]["fx"]["eurusd"]
    assert next(r for r in facts["fx"] if r["key"] == "eurusd")["last"] == round(eur["last"], 4)
    slope = facts["calc"]["curve"]["2s10s"]["bp"]
    assert slope == (mf.get("ust10y", "last") - mf.get("ust2y", "last")) * 100
    assert facts["curve"]["2s10s"]["bp"] == round(slope, 1)
    assert facts["calc"]["technicals"]["spx"]["ma50"] == mf.closes("spx").tail(50).mean()
    assert facts["fx_analysis"]["calc"]["pairs"]["eurusd"]["d1"] == mf.snap.at["eurusd", "chg"]
    assert not _checks(consistency.verify(facts), "calc_matches")
    assert not _checks(consistency.verify(facts), "rounding")
    assert facts["methodology"]["rounding"]["fx_decimals"] == decimals("last", fx=True) == 4


def test_a_figure_that_is_not_its_calc_rounded_fails(facts):
    next(r for r in facts["us_equity"] if r["key"] == "spx")["chg"] += 0.01
    f = _checks(consistency.verify(facts), "calc_matches")[0]
    assert f.series == "spx" and f.section == "us_equity[spx].chg"


def test_the_change_is_checked_on_the_unrounded_closes(facts):
    assert not _checks(crosscheck.coherence(facts), "change_arithmetic")
    facts["calc"]["us_equity"]["spx"]["chg"] += 0.001      # inside the old margin
    assert _checks(crosscheck.coherence(facts), "change_arithmetic")[0].series == "spx"


def test_the_writer_and_the_figure_check_never_see_calc(facts):
    seen = json.dumps(for_writer(facts))
    for field in ("calc", "methodology", "retrieved_at", "constituents", "inputs"):
        assert f'"{field}"' not in seen
    assert facts["calc"]["us_equity"]["spx"]["prev"] not in narrative._fact_values(facts)
    assert 50.0 not in narrative._fact_values({"methodology": facts["methodology"]})


def test_a_replay_is_rebuilt_from_the_unrounded_figures(facts):
    again = fact_pack(replay.archived_frame(facts))
    for key in ("spx", "eurusd", "ust10y"):
        block = next(b for b in replay.ROW_BLOCKS if key in facts["calc"].get(b, {}))
        assert again["calc"][block][key]["chg"] == pytest.approx(
            facts["calc"][block][key]["chg"], abs=1e-9)


# --------------------------------------------------------------- 2. dates
def test_every_derived_figure_carries_its_date_and_inputs(facts):
    t = next(r for r in facts["technicals"] if r["key"] == "spx")
    assert t["as_of"] == "2026-12-02"
    assert t["window"]["ma50"] == {"start": "2026-09-24", "end": "2026-12-02", "sessions": 50}
    assert t["window"]["ma200"]["sessions"] == 200 and t["window"]["range_52w"]["sessions"] == 252
    u = next(r for r in facts["usd_returns"] if r["key"] == "nky")
    assert u["as_of"] == "2026-12-02"
    assert u["inputs"] == [{"key": "nky", "as_of": "2026-12-02"},
                           {"key": "usdjpy", "as_of": "2026-12-02"}]
    s = facts["factor_spreads"][0]
    assert s["as_of"] == "2026-12-02" and [i["key"] for i in s["inputs"]] == ["rsp", "spx"]
    region = facts["global_equities"]["regions"][0]
    assert region["as_of"] == "2026-12-02"
    assert {"key": "nky", "name": "Nikkei 225", "as_of": "2026-12-02", "counted": True}.items() \
        <= region["constituents"][0].items()
    assert facts["spx_correlation_window"]["lookback_sessions"] == 60
    assert facts["extremes"]["as_of"] == "2026-12-02"
    pair = next(p for p in facts["fx_analysis"]["pairs"] if p["key"] == "usdjpy")
    assert pair["as_of"] == "2026-12-02" and pair["inputs"][0] == {"key": "usdjpy",
                                                                 "as_of": "2026-12-02"}
    assert not _checks(freshness.verify(facts), "derived_dated")


def test_a_derived_figure_dated_apart_from_its_inputs_fails(facts):
    next(r for r in facts["technicals"] if r["key"] == "spx")["as_of"] = "2026-12-01"
    del facts["usd_returns"][0]["as_of"]
    found = _checks(freshness.verify(facts), "derived_dated")
    assert {f.section for f in found} == {"technicals[spx]",
                                          f"usd_returns[{facts['usd_returns'][0]['key']}]"}
    assert all(f.severity == "error" for f in found)


def test_an_index_that_did_not_print_is_listed_and_not_counted(mf):
    raw = mf.px.copy()
    raw.loc[raw.index[-1], "nky"] = float("nan")
    late = MarketFrame(px=raw.ffill(), snap=snapshot(raw), asof=DAY, missing=[], raw=raw)
    region = fact_pack(late)["global_equities"]["regions"][0]
    nky = next(c for c in region["constituents"] if c["key"] == "nky")
    assert nky["counted"] is False and nky["as_of"] < "2026-12-02"
    assert region["indices"] == len(region["constituents"]) - 1


# ---------------------------------------------------------- 3. timestamps
def test_each_series_says_when_it_was_read():
    px = synthetic_frame(DAY).px
    snap = snapshot(px, retrieved={"spx": "2026-12-02T21:16:04Z"})
    pack = fact_pack(MarketFrame(px=px, snap=snap, asof=DAY, missing=[]))
    rows = {r["key"]: r for r in pack["us_equity"]}
    assert rows["spx"]["retrieved_at"] == "2026-12-02T21:16:04Z"
    assert rows["ndx"]["retrieved_at"] is None          # not read: no time invented
    stamped = run_daily._stamp_export(pack)["export_at"]
    assert stamped.endswith("Z") and dt.datetime.fromisoformat(stamped[:-1])


def test_yahoo_records_the_time_of_each_answer(monkeypatch):
    monkeypatch.setattr(data, "_yahoo_one", lambda ins, start, end: (
        pd.Series([1.0, 2.0], index=pd.to_datetime(["2026-12-01", "2026-12-02"])), None, None))
    monkeypatch.setattr(data, "_utc_now", lambda: "2026-12-02T21:16:04Z")
    spx = next(i for i in data.all_instruments() if i.key == "spx")
    assert data._yahoo([spx], DAY, DAY).attrs["retrieved"] == {"spx": "2026-12-02T21:16:04Z"}


# ------------------------------------------------- 4. market and data status
def test_market_status_and_data_status_are_two_things():
    day = dt.date(2026, 11, 23)                 # Labour Thanksgiving Day in Japan
    assert freshness.status_of("nky", "2026-11-20", day) == ("holiday", "available")
    assert freshness.status_of("spx", "2026-11-23", day) == ("open", "available")
    # FRED publishes the next morning: the market traded, the figure is owed.
    assert freshness.status_of("ust10y", "2026-11-20", day) == ("open", "pending")
    assert freshness.status_of("spx", "2026-11-20", day) == ("open", "late")
    assert freshness.status_of("spx", None, day) == ("open", "missing")
    # Tel Aviv does not trade on a Friday: closed, not a holiday.
    assert freshness.market_status("ta125", dt.date(2026, 11, 27)) == "closed"


def test_pending_data_is_never_off_session():
    folder = DAYS / "2026-12-02" / "input"
    if not folder.is_dir():
        pytest.skip(f"archived run of 2026-12-02 not fetched ({folder})")
    facts = replay.load_folder(folder)["facts"]
    was = {r["key"] for r in facts["treasury_curve"] if r["off_session"]}
    assert "ust10y" in was                      # as it went out: off_session
    verifiers.verify_facts(facts)
    rows = {r["key"]: r for b in replay.ROW_BLOCKS for r in facts[b]}
    assert rows["ust10y"]["off_session"] is False
    assert (rows["ust10y"]["market_status"], rows["ust10y"]["data_status"]) == ("open", "pending")
    assert rows["asx"]["data_status"] == "late" and rows["spx"]["data_status"] == "available"
    assert facts["series_status"]["ust10y"] == {"market_status": "open", "data_status": "pending"}
    assert facts["series_status"]["oat10"]["data_status"] == "missing"
    # The checks that need "not of the session" still see it.
    assert "ust10y" in verifiers.common.not_of_session(facts)


def test_a_holiday_is_the_only_off_session(facts):
    facts["date"] = "2026-11-23"                # a day Tokyo was shut
    for r in facts["apac"]:
        if r["key"] == "nky":
            r.update(date="2026-11-20", as_of="2026-11-20")
    freshness.stamp_status(facts)
    nky = next(r for r in facts["apac"] if r["key"] == "nky")
    assert nky["off_session"] is True and nky["market_status"] == "holiday"
    assert facts["series_status"]["nky"] == {"market_status": "holiday", "data_status": "available"}
    # Every other row is now a print of another day in a market that traded.
    spx = next(r for r in facts["us_equity"] if r["key"] == "spx")
    assert spx["off_session"] is False and spx["data_status"] == "late"


# ---------------------------------------------------------- 6. methodology
def test_methodology_is_in_the_pack(facts):
    m = facts["methodology"]
    assert m["moving_averages"]["windows_sessions"] == [50, 200]
    assert m["moving_averages"]["includes_session_close"] is True
    assert "simple unweighted mean" in m["regional_averages"]["formula"]
    assert "Nikkei 225" in m["regional_averages"]["constituents"]["Asia-Pacific"]
    assert m["sovereign_spreads"]["formula"] == "100 x (UST 10-year yield - local 10-year yield)"
    assert "last trading day" in m["futures"]["reference_contract"]
    assert "same contract" in m["futures"]["previous_close"]
    name, key = next(iter(freshness.SOVEREIGN_BY_NAME.items()))
    assert facts["calc"]["sovereign_spreads"][name]["bp"] == pytest.approx(
        100 * (facts["calc"]["treasury_curve"]["ust10y"]["last"]
               - facts["calc"]["global_sovereigns"][key]["last"]))


# --------------------------------------------------- 7. reference contract
# The rules and the three days of Brent are in tests/test_futures.py.
def _with_contract(mf, key, code, last, prev):
    mf.snap.loc[key, ["contract", "contract_last", "contract_prev"]] = [code, last, prev]


def _settled(mf, scale=1.0):
    return {code: {"settle": mf.snap.at[key, "last"] * scale,
                   "prev": mf.snap.at[key, "prev"] * scale}
            for key, code in (("wti", "CLF27"), ("brent", "BZG27"))}


def test_the_reference_contract_is_read_by_its_own_symbol(monkeypatch, tmp_path):
    from tests.test_prints import BRENT, EVENING, ROLLED, fake_futures
    fake_futures(monkeypatch, ROLLED, EVENING)
    _, _, contract = data._yahoo_one(BRENT, dt.date(2026, 11, 1), DAY)
    assert contract == {"symbol": "BZG27", "last": 95.81, "prev": 94.79}


def test_brent_within_half_a_percent_of_the_settlement_passes(mf):
    for key, code in (("wti", "CLF27"), ("brent", "BZG27")):
        _with_contract(mf, key, code, mf.snap.at[key, "last"], mf.snap.at[key, "prev"])
    pack = fact_pack(mf)
    brent = next(r for r in pack["commodities"] if r["key"] == "brent")
    assert (brent["contract"], brent["contract_month"]) == ("BZG27", "February 2027")
    assert pack["methodology"]["futures"]["contracts_used"]["brent"] == "BZG27 (February 2027)"
    found, detail = crosscheck.settlement(pack, _settled(mf, 1.004))
    assert not found and detail["brent"]["status"] == "passed"
    assert "contract" not in next(r for r in pack["us_equity"] if r["key"] == "spx")


def test_brent_more_than_half_a_percent_from_the_settlement_holds_the_note(mf):
    for key, code in (("wti", "CLF27"), ("brent", "BZG27")):
        _with_contract(mf, key, code, mf.snap.at[key, "last"], mf.snap.at[key, "prev"])
    pack = fact_pack(mf)
    settled = _settled(mf)
    settled["BZG27"] = {k: v * 1.006 for k, v in settled["BZG27"].items()}
    checked = verifiers.verify_facts(pack, second={}, settled=settled)
    f = _checks(checked["failures"], "settlement")[0]
    assert f.series == "brent" and f.severity == "suspect"
    assert [x.series for x in verifiers.blocking(checked["failures"])] == ["brent"]
    assert next(r for r in pack["commodities"] if r["key"] == "brent")["suspect"] is True
    assert checked["second_source"]["series"]["brent"]["settlement"]["level_gap_pct"] > 0.5


def test_crude_with_no_contract_to_compare_holds_the_note(mf):
    found, detail = crosscheck.settlement(fact_pack(mf), _settled(mf))
    assert {f.series for f in found} == {"wti", "brent"}
    assert detail["wti"]["status"] == "suspect" and detail["wti"]["contract"] is None


# ------------------------------------------------ 8. technicals and extremes
def _closing_at(mf, key, last):
    px = mf.px.copy()
    px.loc[px.index[-1], key] = last
    return MarketFrame(px=px, snap=snapshot(px), asof=mf.asof, missing=[])


def test_a_close_near_the_high_is_not_at_the_high(mf):
    high = float(mf.px["spx"].iloc[:-1].tail(251).max())
    near = _closing_at(mf, "spx", high * 0.997)             # inside the old 0.5%
    assert "S&P 500" not in fresh_extremes(near)["highs"]
    at = _closing_at(mf, "spx", high * 1.001)
    assert "S&P 500" in fresh_extremes(at)["highs"]
    pack = fact_pack(at)
    row = next(r for r in pack["us_equity"] if r["key"] == "spx")
    assert row["last"] == row["high52"]
    assert not _checks(consistency.verify(pack), "extreme_exact")
    pack["extremes"]["highs"].append("Nasdaq 100")
    assert _checks(consistency.verify(pack), "extreme_exact")[0].series == "ndx"


def test_a_stale_print_at_its_high_is_not_an_extreme(mf):
    high = float(mf.px["nky"].max()) * 1.01
    raw = mf.px.copy()
    raw.loc[raw.index[-2], "nky"] = high
    raw.loc[raw.index[-1], "nky"] = float("nan")
    late = MarketFrame(px=raw.ffill(), snap=snapshot(raw), asof=DAY, missing=[], raw=raw)
    assert "Nikkei 225" not in fresh_extremes(late)["highs"]


def test_technicals_quote_the_close_of_the_main_section(mf, facts):
    rows = {r["key"]: r for b in replay.ROW_BLOCKS for r in facts[b]}
    for t in facts["technicals"]:
        assert (t["last"], t["as_of"], t["high52"]) == (
            rows[t["key"]]["last"], rows[t["key"]]["as_of"], rows[t["key"]]["high52"])
    assert technicals(mf, exact=True)[0]["last"] == mf.snap.at["spx", "last"]
    assert not _checks(consistency.verify(facts), "same_close")
    facts["technicals"][0]["last"] += 0.01
    assert _checks(consistency.verify(facts), "same_close")[0].series == "spx"
    facts["fx_analysis"]["pairs"][1]["last"] += 0.0001
    assert _checks(consistency.verify(facts), "same_close")[-1].series == "eurusd"


def test_a_pair_is_at_its_52_week_high_only_on_that_close():
    lv = {"high_1m": 1.20004, "low_1m": 1.1, "ma50": 1.15, "ma200": None,
          "high_52w": 1.20004, "low_52w": 1.0}
    assert fx._nearest(1.20001, lv, 4)["at"] == ["high_1m"]       # rounds to it: not at it
    assert fx._nearest(1.20004, lv, 4)["at"] == ["high_1m", "high_52w"]


def test_at_a_52_week_high_means_the_close_is_the_high(facts):
    ctx = claims.context(facts)
    facts["extremes"] = {"highs": [], "lows": []}
    facts["calc"]["technicals"]["spx"]["from_high52_pct"] = -0.004     # shows as 0.00
    said = "The S&P 500 closed at a 52-week high."
    assert _checks(claims.membership("equities", said, facts, ctx), "extremes")
    facts["calc"]["technicals"]["spx"]["from_high52_pct"] = 0.0
    assert not claims.membership("equities", said, facts, ctx)


def test_an_extreme_is_read_from_the_instrument_it_is_said_of(facts):
    """The check run of 3 December 2026 held a correct note on these three."""
    ctx = claims.context(facts)
    facts["extremes"] = {"highs": ["Dollar index", "10-year TIPS"],
                         "lows": ["EUR/USD", "GBP/USD"]}
    for said in (
            "The dollar index closed at a 52-week high while the euro and sterling "
            "both printed 52-week lows against it.",
            "Gold rose with the 10-year TIPS yield, which closed at a 52-week high."):
        assert not claims.membership("fx", said, facts, ctx), said
    facts["extremes"]["lows"] = []
    assert claims.membership("fx", "The dollar index rose and the euro printed "
                                   "52-week lows against it.", facts, ctx)
    said = ("The equal-weight S&P 500 gained 0.15% against the cap-weighted index's "
            "0.06%, a spread that has lagged by 2.46% over the past month.")
    assert not claims.rankings("equities", said, facts, ctx)


# ------------------------------------------------- 9. reading, not fact
@pytest.mark.parametrize("sentence, what", [
    ("Technology fell 0.84% because yields rose.", "a cause"),
    ("The move was driven by the long end.", "a cause"),
    ("The index found support at its 200-day average.", "support or resistance"),
    ("Breadth confirmed the rotation into defensives.", "a rotation"),
    ("The session confirms a squeeze, not a regime change.", "a change of regime"),
])
def test_a_reading_written_as_fact_is_a_warning(sentence, what):
    f, = claims.interpretation("equities", sentence, {}, {})
    assert f.check == "interpretation" and f.severity == "error" and what in f.message


@pytest.mark.parametrize("sentence", [
    "We read this as rotation into defensives.",
    "In our reading the 200-day average is the support that matters.",
    "We see the move as driven by the long end.",
    "Technology fell 0.84% and utilities rose 1.20%.",
    "Consumer discretionary led at +1.79%, ahead of technology.",
])
def test_a_marked_reading_and_a_plain_fact_pass(sentence):
    assert claims.interpretation("equities", sentence, {}, {}) == []


def test_a_reading_left_as_fact_holds_the_note(facts):
    # Until 4 December 2026 it was only listed as a warning.
    found = verifiers.verify_note(
        {"equities": "Breadth confirmed the rotation into defensives."}, facts)
    assert [f.check for f in found] == ["interpretation"]
    checked = verifiers.verify_facts(facts)
    s = verifiers.summary(checked, found, 2, True, 0.0)
    assert s["verifiers"]["claims"] == "failed" and s["warnings"] == []


def test_the_writer_is_told_to_mark_readings():
    assert "we read this as" in narrative.SYSTEM and "FACT AND READING" in narrative.SYSTEM
    assert "we read this as" in fx.FX_SYSTEM            # the FX note inherits the rule


def test_a_treasury_yield_at_its_extreme_is_named_as_one(mf):
    # 16 and 21 December 2026: "1 month" went out as a 52-week high and the
    # note gave the NZX 50 "its 1-, 3- and 6-month highs".
    high = float(mf.px["ust1m"].iloc[:-1].tail(251).max())
    at = _closing_at(mf, "ust1m", high + 0.05)
    highs = fresh_extremes(at)["highs"]
    assert "US 1-month Treasury yield" in highs and "1 month" not in highs
