"""The verifiers against the two days that went out wrong.

The fact packs and notes of 30 November and 1 December 2026 are read from
the archive (tests.yml fetches them; ANDRA_VERIFY_DAYS names the folder).
Each of the fourteen errors found in them has its own test: the verifier has
to name it, with the section, the sentence and what the pack says. Tests on
the real files are skipped where the files are not there.
"""
import datetime as dt
import json
import os
import re
import types
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import replay
import run_daily
import verifiers
from andra import narrative
from andra.analytics import fact_pack
from andra.data import MarketFrame, snapshot
from demo_fixture import demo_note, synthetic_frame
from verifiers import claims, consistency, crosscheck, freshness

ROOT = Path(__file__).resolve().parent.parent
DAYS = Path(os.getenv("ANDRA_VERIFY_DAYS") or ROOT / "replay")


def _day(date):
    folder = DAYS / date / "input"
    if not folder.is_dir():
        pytest.skip(f"archived run of {date} not fetched ({folder})")
    files = replay.load_folder(folder)
    return files["facts"], files["note"]


@pytest.fixture(scope="module")
def nov30():
    return _day("2026-11-30")


@pytest.fixture(scope="module")
def dec1():
    return _day("2026-12-01")


def _one(failures, check, series=None, section=None, text=None):
    """The failure of that check (and series, section, sentence text)."""
    got = [f for f in failures if f.check == check
           and (series is None or f.series == series)
           and (section is None or f.section == section)
           and (text is None or text in f.sentence)]
    assert got, f"no {check} failure for {series or section or text}: " \
                f"{[(f.check, f.series, f.section) for f in failures]}"
    return got[0]


# ------------------------------------------------------------ the data (1-5)
def test_01_treasury_change_of_another_day_used_as_todays(dec1):
    facts, note = dec1
    found = freshness.verify(facts)
    f = _one(found, "stale_in_day_change", "ust2y")
    assert f.section == "curve.shift.ust2y" and "2026-11-30" in f.message
    assert _one(found, "stale_in_day_change", "ust10y").key_series
    assert any(f.section == "curve.move_type" for f in found)
    assert any(f.section.endswith("UK Gilt].delta") for f in found)
    _one(found, "mixed_dates", "bund10")
    # and the note, which described Monday's curve as Tuesday's
    said = _one(claims.verify(note, facts), "bond_date", section="rates")
    assert "2026-11-30" in said.message and "Monday" in said.expected
    assert verifiers.blocking(found)


def test_01_same_error_the_day_before(nov30):
    facts, note = nov30
    assert _one(freshness.verify(facts), "stale_in_day_change", "ust10y")
    said = _one(claims.verify(note, facts), "bond_date", section="takeaways")
    assert "shifted up roughly 9bp" in said.sentence and "2026-11-27" in said.message


def test_02_brent_against_wti_and_against_a_second_source(dec1):
    facts, _ = dec1
    f = _one(crosscheck.coherence(facts), "wti_brent", "brent")
    assert f.severity == "suspect" and "-3.83%" in f.found and "+4.77%" in f.found
    # The real closes: 90.44 on 30 November, 94.79 on 1 December.
    second = {"brent": pd.Series([90.44, 94.79], index=pd.to_datetime(
        ["2026-11-30", "2026-12-01"]))}
    found, detail = crosscheck.compare(facts, second)
    f = _one(found, "second_source", "brent")
    assert detail["brent"]["status"] == "suspect" and detail["brent"]["second_chg"] == 4.81
    assert detail["spx"]["status"] == "unavailable"
    checked = verifiers.verify_facts(json.loads(json.dumps(facts)), second)
    assert checked["status"]["cross_source"] == "suspect"
    assert "brent" in {f.series for f in verifiers.blocking(checked["failures"])}


def test_02_marked_suspect_and_released_by_accept(dec1, monkeypatch):
    facts = json.loads(json.dumps(dec1[0]))
    verifiers.verify_facts(facts, None)
    assert next(r for r in facts["commodities"] if r["key"] == "brent")["suspect"] is True
    monkeypatch.setenv("ANDRA_ACCEPT_SUSPECT", "brent, wti")
    facts = json.loads(json.dumps(dec1[0]))
    checked = verifiers.verify_facts(facts, None)
    assert "suspect" not in next(r for r in facts["commodities"] if r["key"] == "brent")
    assert not [f for f in checked["failures"] if f.check == "wti_brent"]


def test_03_two_moving_averages_for_one_instrument(dec1):
    found = consistency.verify(dec1[0])
    f = next(f for f in found if f.check == "moving_average" and "ma50" in f.message)
    assert f.series == "dxy" and "102.38" in f.found and "102.7111" in f.found
    assert any(f.check == "moving_average" and "ma200" in f.message for f in found)


def test_04_unrounded_figures(dec1, nov30):
    found = [f for f in consistency.verify(dec1[0]) if f.check == "rounding"]
    assert any(f.found == "4.999999999999982" and f.section == "curve.shift.ust2y"
               for f in found)
    found = [f for f in consistency.verify(nov30[0]) if f.check == "rounding"]
    assert any(f.found == "295.1600036621094" for f in found)


def test_05_observation_dated_after_the_session(nov30):
    found = [f for f in freshness.verify(nov30[0]) if f.check == "as_of_after_session"]
    assert any(f.section.startswith("central_banks[") and f.found == "2026-12-01"
               for f in found)
    assert any(f.series == "usdchf" for f in found)


# ----------------------------------------------------------- the note (6-14)
@pytest.fixture(scope="module")
def said(dec1):
    return claims.verify(dec1[1], dec1[0])


def test_06_franc_strengthened_with_usdchf_up(said):
    f = _one(said, "fx_direction", "usdchf")
    assert f.section == "europe" and "the franc firmed" in f.sentence
    assert "USD/CHF +1.13%" in f.expected


def test_07_lost_further_in_dollar_terms_when_it_lost_less(said):
    f = _one(said, "dollar_terms", "nifty")
    assert "lost further in dollar terms" in f.sentence
    assert "-0.45%" in f.expected and "-0.98%" in f.expected


def test_08_israeli_index_put_down_to_lira_strength(said):
    f = _one(said, "fx_direction", "usdtry")
    assert f.section == "emerging" and "TA-125" in f.sentence
    assert "fell" in f.message


def test_09_second_consecutive_decline_with_a_streak_of_one(said):
    f = _one(said, "streak", "hsi", text="second consecutive decline")
    assert f.expected == "streak_sessions = -1"
    _one(said, "streak", "hsi", text="second straight session")


def test_10_led_by_an_index_that_was_fourth_of_six(said):
    f = _one(said, "ranking", "rut")
    assert f.section == "equities" and "4th of 6" in f.message


def test_10_weakest_technical_picture_when_another_is_worse(said):
    f = _one(said, "ranking", "nky")
    assert "weakest technical picture" in f.sentence and "Hang Seng" in f.message


def test_11_lqd_placed_in_the_extremes_table(said):
    f = _one(said, "extremes", "lqd", section="desk_view")
    assert "extremes table" in f.sentence and "US investment grade" in f.message


def test_12_gilt_spread_narrowing_while_it_widened(said):
    f = _one(said, "spread_direction", "gilt10")
    assert "narrowing further" in f.sentence and "-22.6bp" in f.message


def test_12_snapped_a_streak_that_is_not_in_the_pack(said):
    f = _one(said, "streak", "ftse")
    assert "snapped" in f.sentence


def test_13_credit_third_straight_session_without_a_streak(said):
    f = _one(said, "streak", section="standfirst")
    assert "third straight session" in f.sentence and f.expected == "no streak claim"


def test_13_gold_keeps_selling_after_one_session(said):
    f = _one(said, "streak", "gold", section="headline")
    assert f.expected == "streak_sessions = -1"


def test_13_sixty_day_correlations_given_as_todays(said):
    f = _one(said, "correlation", section="correlation")
    assert "today" in f.sentence and "60" in f.expected


def test_14_calendar_time_copied_wrong(said):
    f = _one(said, "calendar_time")
    assert f.found == "4:00am" and f.expected == "5:00 am"
    assert f.series == "Unemployment rate, Oct 2026"


def test_14_november_pmi_given_as_december(said):
    f = _one(said, "calendar_period")
    assert f.found == "December" and "PMI" in f.series


def test_14_thursday_when_the_next_day_is_wednesday(said):
    f = _one(said, "weekday")
    assert f.found == "Thursday" and "Wednesday 2026-12-02" in f.expected


def test_every_claim_failure_names_its_section_and_sentence(said):
    assert len(said) >= 18
    for f in said:
        assert f.section in narrative.FIELDS and f.sentence and f.expected and f.found


# ------------------------------------------- the same sentences, put right
RIGHT = {
    "headline": "Tech rally lifts US stocks while credit and gold fall",
    "europe": ("Switzerland's SMI gained +0.77% locally but lost ground for a "
               "dollar-based holder, down -0.36%, as the franc weakened against the "
               "dollar.\n\nThe UK's FTSE 100 gained +0.84%, to within -1.15% of its "
               "52-week high."),
    "international": ("Jakarta's Composite led at +1.52%; the Nifty 50 lagged at "
                      "-0.98%, and lost less in dollar terms, -0.45%, as the rupee "
                      "gained.\n\nThe Hang Seng and Shanghai Composite both fell."),
    "equities": "All six major US benchmarks rose, led by the Nasdaq 100's +1.69%.",
    "central_banks": ("The UST trades through the Gilt, at -22.6bp, with the Gilt "
                      "yield as of 27 November and the Treasury as of 30 November."),
    "correlation": ("Over the last 60 sessions the S&P 500 has moved closely with "
                    "Canada (0.81)."),
    "watching": ["5:00am New York, euro area unemployment rate for October, prior 6.5%.",
                 "Wednesday: US GDP at 8:30am New York."],
    "rates": ("As of Monday 30 November, the latest Treasury print, the 2-year "
              "yield stood at 4.74% and the 10-year at 4.93%."),
}


def test_corrected_sentences_pass(dec1):
    assert claims.verify(RIGHT, dec1[0]) == []


def test_claim_true_of_another_instrument_in_the_sentence_passes(dec1):
    # Held the 1 December check run: "the pair" is USD/CNY, which is at its
    # low, not the dollar index named just before it.
    ok = {"fx": "USD/CNY eased 0.17% even as the broader dollar index climbed, "
                "and the pair sits at a 52-week low on the extremes list."}
    assert claims.verify(ok, dec1[0]) == []
    bad = {"fx": "The dollar index climbed and sits at a 52-week low."}
    assert [f.check for f in claims.verify(bad, dec1[0])] == ["extremes"]


def _with_tech(facts, **rows):
    out = json.loads(json.dumps(facts))
    for t in out["technicals"]:
        t.update(rows.get(t["key"], {}))
    return out


def test_the_run_before_this_one_can_be_stated(dec1):
    # Held the 2 December note three times over: the pack had the Russell on
    # +7 after a run of -2, and the sentence said exactly that.
    facts = _with_tech(dec1[0], rut={"streak_sessions": 7, "prior_streak_sessions": -2})
    for ok in ("a run that followed a prior two-session losing streak.",
               "a sharp reversal from the two-session losing streak that preceded it.",
               "a run that followed a two-session losing streak before that."):
        text = "The Russell 2000 rose for a seventh straight session, " + ok
        assert claims.verify({"takeaways": [text]}, facts) == []
    bad = {"takeaways": ["The Russell 2000 is on a two-session losing streak."]}
    assert [f.check for f in claims.verify(bad, facts)] == ["streak"]
    bad = {"takeaways": ["The Russell 2000 rose for a seventh straight session, "
                         "after a prior three-session losing streak."]}
    assert [f.check for f in claims.verify(bad, facts)] == ["streak"]


def test_the_phrase_says_which_way_its_run_went(dec1):
    # Held the 9 December note: the Russell on +1 after -4, and "higher"
    # next to the phrase was read as the four-session run's direction.
    facts = _with_tech(dec1[0], rut={"streak_sessions": 1, "prior_streak_sessions": -4})
    ok = ("US indices were mixed to flat: the Russell 2000 outperformed with +0.68%, "
          "a single session higher after a four-session losing streak.")
    assert claims.verify({"equities": ok}, facts) == []
    bad = ("US indices were mixed to flat: the Russell 2000 outperformed with +0.68%, "
           "a single session lower after a four-session winning streak.")
    assert [f.check for f in claims.verify({"equities": bad}, facts)] == ["streak"]


def test_a_broken_run_and_the_shorthand_for_an_index(dec1):
    # Held the 2 December note again: the S&P 500 and the Nasdaq 100 were on
    # -1 after +3, the Russell 2000 on +7.
    facts = _with_tech(dec1[0], rut={"streak_sessions": 7, "prior_streak_sessions": -2},
                       spx={"streak_sessions": -1, "prior_streak_sessions": 3},
                       ndx={"streak_sessions": -1, "prior_streak_sessions": 3})
    for ok in ("The S&P 500 was roughly flat and broke a three-session winning streak.",
               "The S&P barely moved, breaking a three-session winning streak.",
               "The S&P 500 was roughly flat while small caps extended a "
               "seven-session streak.",
               "But underneath, small caps extended a seven-session run while big "
               "tech ended its own three-session streak."):
        assert claims.verify({"desk_view": ok}, facts) == []
    for bad in ("The S&P 500 broke a four-session winning streak.",
                "The S&P 500 was flat while small caps extended a five-session streak.",
                "Small caps kept rising, big tech kept falling."):
        assert [f.check for f in claims.verify({"desk_view": bad}, facts)] == ["streak"]


def test_the_dollar_at_a_high_is_not_the_instrument_named_before_it(dec1):
    # Also 2 December: gold was 30.69% below its high, the dollar index at its own.
    facts = _with_tech(dec1[0], gold={"from_high52_pct": -30.69},
                       dxy={"from_high52_pct": 0.0})
    ok = {"commodities": "Gold rose even as the dollar closed at a 52-week high; "
                         "gold itself remains well below its own 52-week high."}
    assert claims.verify(ok, facts) == []
    bad = {"commodities": "Gold rose and closed at a 52-week high."}
    assert [f.check for f in claims.verify(bad, facts)] == ["extremes"]
    facts = _with_tech(facts, dxy={"from_high52_pct": -3.0})
    facts["extremes"]["highs"].remove("Dollar index")
    assert [f.series for f in claims.verify(ok, facts)] == ["dxy"]


def test_vix_curve_is_not_the_treasury_curve(dec1):
    ok = {"volatility": "VIX fell -12.29% and its 9-day cousin fell too, both signaling "
                        "the front of the curve richened less than the rest."}
    assert [f.check for f in claims.verify(ok, dec1[0])] == []
    bad = {"rates": "The curve flattened, with the 2-year yield up 5bp."}
    assert [f.check for f in claims.verify(bad, dec1[0])] == ["bond_date"]


def test_best_in_its_own_region_is_not_ranked_against_the_world(dec1):
    ok = {"takeaways": ["Europe closed higher across every index, and the FTSE MIB's "
                        "+1.30% led gains among the euro-area and UK benchmarks."]}
    assert claims.verify(ok, dec1[0]) == []


def test_session_moves_put_on_the_day_before(dec1):
    bad = {"linkedin": "US equities closed broadly higher Monday, with the Nasdaq 100 up 1.69%."}
    assert [f.check for f in claims.verify(bad, dec1[0])] == ["weekday"]
    ok = {"linkedin": "The Nikkei closed below Monday's close. US equities closed "
                      "higher Tuesday."}
    assert claims.verify(ok, dec1[0]) == []


# ---------------------------------------------------- fixed at the source
def _late_treasuries(date=dt.date(2026, 12, 1)):
    """The demo frame with the day's Treasury and Gilt prints not in yet."""
    mf = synthetic_frame(date)
    raw = mf.px.copy()
    late = [c for c in raw.columns if c.startswith("ust")] + ["gilt10"]
    raw.loc[raw.index[-1], late] = np.nan
    return MarketFrame(px=raw.ffill(), snap=snapshot(raw), asof=date, missing=[], raw=raw)


def test_no_change_of_the_day_from_late_treasuries():
    facts = fact_pack(_late_treasuries())
    cur = facts["curve"]
    assert cur["shift"] == {} and "move_type" not in cur
    assert cur["2s10s"]["delta"] is None and cur["2s10s"]["as_of"] == "2026-11-30"
    spreads = {r["name"]: r for r in facts["sovereign_spreads"]}
    bund = spreads["UST 10-year over German Bund"]
    assert bund["delta"] is None and bund["mixed_dates"] is True
    row = next(r for r in facts["treasury_curve"] if r["key"] == "ust10y")
    assert row["as_of"] == "2026-11-30" and row["off_session"] is True
    checked = verifiers.verify_facts(facts)
    assert checked["status"]["freshness"] == "passed"
    assert not verifiers.blocking(checked["failures"])
    assert facts["series_status"]["ust10y"] == {"market_status": "open", "data_status": "pending"}
    assert "off_session_reasons" not in facts


def test_fact_pack_is_rounded_and_has_one_average_per_instrument():
    mf = _late_treasuries()
    facts = fact_pack(mf)
    from andra import fx
    facts["fx_analysis"] = fx.fx_facts(mf)
    found = consistency.verify(facts)
    assert [f for f in found if f.check in ("rounding", "moving_average")] == []
    assert not re.search(r"-0(?:\.0+)?(?![.\d])", json.dumps(facts))


def test_rows_after_the_session_are_dropped(monkeypatch):
    # Yahoo dates a currency's bar on the next UTC day: it must not reach the pack.
    from andra import data
    import inspect
    assert "raw.index <= pd.Timestamp(asof)" in inspect.getsource(data.load)
    facts = fact_pack(_late_treasuries())
    assert [f for f in freshness.verify(facts) if f.check == "as_of_after_session"] == []


def test_holiday_is_told_from_a_late_print():
    # 26 November 2026 is Thanksgiving: New York shut, London open.
    day = dt.date(2026, 11, 26)
    assert freshness.explain("spx", day) == "holiday"
    assert freshness.explain("ftse", day) == "late"
    assert freshness.explain("ust10y", dt.date(2026, 12, 1)) == "not_yet_published"


def test_a_fund_that_cannot_be_read_is_left_out(monkeypatch):
    def one(symbol, start, end):
        if symbol == "BNO":
            raise TimeoutError("timed out")
        return pd.Series([100.0, 101.0], index=pd.to_datetime(["2026-11-30", "2026-12-01"]))

    monkeypatch.setattr(crosscheck, "_proxy_one", one)
    got = crosscheck.fetch_second_source(dt.date(2026, 12, 1))
    assert sorted(got) == sorted(k for k in crosscheck.PROXY if k != "brent")


def test_a_fund_with_no_bar_for_the_session_is_unavailable(dec1):
    second = {"spx": pd.Series([100.0, 101.0], index=pd.to_datetime(
        ["2026-11-27", "2026-11-30"]))}
    found, detail = crosscheck.compare(dec1[0], second)
    assert found == [] and detail["spx"]["status"] == "unavailable"


def test_an_index_a_point_from_its_fund_is_suspect(dec1):
    spx = next(r for r in dec1[0]["us_equity"] if r["key"] == "spx")
    second = {"spx": pd.Series([100.0, 100.0 * (1 + (spx["chg"] + 1.0) / 100)],
                               index=pd.to_datetime(["2026-11-30", "2026-12-01"]))}
    found, detail = crosscheck.compare(dec1[0], second)
    assert _one(found, "second_source", "spx").severity == "suspect"
    assert detail["spx"]["proxy"] == "SPY"


def test_second_source_within_tolerance_passes(dec1):
    spx = next(r for r in dec1[0]["us_equity"] if r["key"] == "spx")
    prev = spx["last"] / (1 + spx["chg"] / 100)
    second = {"spx": pd.Series([prev, spx["last"] * 1.0002], index=pd.to_datetime(
        ["2026-11-30", "2026-12-01"]))}
    found, detail = crosscheck.compare(dec1[0], second)
    assert found == [] and detail["spx"]["status"] == "passed"


# ------------------------------------------------- rewrite, and the hold
class FakeClient:
    """Stands in for the Anthropic client: records the call, returns text."""

    def __init__(self, text):
        self.text, self.calls = text, []
        self.messages = types.SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return types.SimpleNamespace(
            content=[types.SimpleNamespace(type="text", text=self.text)],
            stop_reason="end_turn",
            usage=types.SimpleNamespace(input_tokens=10, output_tokens=5))


def test_rewrite_returns_only_the_failed_sections(dec1):
    facts, content = dec1
    note = narrative.Note(dict(content), True, [], 1)
    failures = [f for f in claims.verify(content, facts) if f.section == "headline"]
    client = FakeClient("===headline===\nTech rally lifts US stocks while credit and gold fall\n")
    new = narrative.rewrite_sections(facts, note, failures, client=client)
    call = client.calls[0]
    assert call["thinking"] == {"type": "disabled"} and "temperature" not in call
    assert call["max_tokens"] == narrative.MAX_TOKENS
    assert "keep selling off" in call["messages"][0]["content"]
    assert "streak_sessions = -1" in call["messages"][0]["content"]
    assert new.content["headline"].startswith("Tech rally lifts")
    assert new.content["europe"] == content["europe"]
    assert not [f for f in claims.verify(new.content, facts) if f.section == "headline"]
    assert new.usage["calls"] == 1


def test_rewrite_that_brings_in_a_new_figure_is_discarded(dec1):
    facts, content = dec1
    note = narrative.Note(dict(content), True, [], 1)
    failures = [f for f in claims.verify(content, facts) if f.section == "headline"]
    client = FakeClient("===headline===\nGold falls 12.34% as credit sells off\n")
    assert narrative.rewrite_sections(facts, note, failures, client=client) is note


def _live_run(monkeypatch, tmp_path, frame, write):
    """run_daily as a live run, with the data, the second source, the
    calendar and the writer replaced. No network, no model, no email."""
    from andra import data

    from andra import settlements
    settled = {}

    def load(date, settle=None):
        if settle:
            settle()
        # As data.load leaves it: each crude future on its reference
        # contract, and the exchange settling that contract at the same close.
        mf = frame(date)
        for key, code in (("wti", "CLF27"), ("brent", "BZG27")):
            mf.snap.loc[key, ["contract", "contract_last", "contract_prev"]] = [
                code, mf.snap.at[key, "last"], mf.snap.at[key, "prev"]]
            settled[code] = {"settle": mf.snap.at[key, "last"], "prev": mf.snap.at[key, "prev"]}
        return mf

    monkeypatch.setattr(data, "load", load)
    monkeypatch.setattr(settlements, "wait", lambda date: settled)  # filled by load
    from andra import history, raw, snapshot_time
    monkeypatch.setattr(snapshot_time, "fix", lambda mf, before: {})
    monkeypatch.setattr(raw, "RAW", tmp_path / "raw")
    monkeypatch.setattr(history, "HISTORY", tmp_path / "history")
    monkeypatch.setattr(crosscheck, "fetch_second_source", lambda date: {})
    monkeypatch.setattr(run_daily, "_calendar", lambda date, live=True: [])
    monkeypatch.setattr(narrative, "write", write)
    monkeypatch.setattr(run_daily, "_edition", lambda: pytest.fail("edition consumed"))
    monkeypatch.setattr(run_daily, "_mark_published", lambda d: pytest.fail("marked"))
    rc = run_daily.main(["--no-mail", "--force", "--out", str(tmp_path)])
    return rc, json.loads((tmp_path / "verification_report.json").read_text())


def test_wrong_brent_holds_the_note_before_the_model_is_called(monkeypatch, tmp_path):
    def frame(date):
        mf = synthetic_frame(date)
        px = mf.px.copy()
        px.loc[px.index[-1], "brent"] = px["brent"].iloc[-2] * 0.91
        px.loc[px.index[-1], "wti"] = px["wti"].iloc[-2] * 1.02
        return MarketFrame(px=px, snap=snapshot(px), asof=date, missing=[])

    rc, report = _live_run(monkeypatch, tmp_path, frame,
                           lambda facts: pytest.fail("model called"))
    assert rc == 2 and report["held"] is True
    assert report["verifiers"]["cross_source"] == "suspect"
    assert "brent" in report["suspect_series"] and "brent" in report["reason"]
    f = next(f for f in report["failures"] if f["check"] == "wti_brent")
    assert f["key_series"] and f["expected"] and f["found"]
    assert not list(tmp_path.glob("AndraMarkets_*.pdf"))
    assert not list(tmp_path.glob("facts_*.json"))       # nothing archive.py would keep
    assert list((tmp_path / "held").glob("facts_*.json"))


def test_claim_still_wrong_after_two_rewrites_holds_the_note(monkeypatch, tmp_path):
    rewrites = []

    def write(facts):
        chf = next(r for r in facts["fx"] if r["key"] == "usdchf")
        wrong = "firmed" if chf["chg"] > 0 else "weakened"
        content = dict(demo_note().content)
        content["fx"] = f"The franc {wrong} against the dollar on the session."
        return narrative.Note(content, True, [], 1)

    def rewrite(facts, note, failures, client=None):
        rewrites.append([f.check for f in failures])
        return note

    monkeypatch.setattr(narrative, "rewrite_sections", rewrite)
    rc, report = _live_run(monkeypatch, tmp_path, synthetic_frame, write)
    assert rc == 2 and report["held"] is True
    assert rewrites == [["fx_direction"], ["fx_direction"]] and report["retries"] == 2
    assert report["verifiers"]["claims"] == "failed"
    f = report["failures"][-1]
    assert (f["check"], f["section"], f["series"]) == ("fx_direction", "fx", "usdchf")
    assert "The franc" in f["sentence"] and f["expected"]
    assert list((tmp_path / "held").glob("note_*.json"))
    assert not list(tmp_path.glob("AndraMarkets_*.pdf"))


def test_demo_run_reports_verification_in_the_manifest():
    facts = fact_pack(synthetic_frame(dt.date(2026, 12, 1)))
    checked = verifiers.verify_facts(facts)
    left = verifiers.verify_note(demo_note().content, facts)
    block = verifiers.summary(checked, left, 0, False, 0.1)
    assert block["verifiers"] == {"freshness": "passed", "cross_source": "passed",
                                  "consistency": "passed", "claims": "passed"}
    assert block["retries"] == 0 and block["held"] is False


def test_a_date_carries_its_own_weekday(dec1):
    # The 2 December note: "as of Monday's close (1 December)", four times.
    for bad in ("Bitcoin, as of Monday's close (1 December), was roughly flat.",
                "Japan's JGB yield is as of Monday (1 December).",
                "The Gilt was last published on Tuesday 30 November."):
        assert "weekday_date" in [f.check for f in claims.verify({"digital": bad}, dec1[0])]
    ok = "Bitcoin, as of Tuesday's close (1 December), was roughly flat."
    assert claims.verify({"digital": ok}, dec1[0]) == []


def test_ahead_of_is_a_comparison_of_the_session(dec1):
    rows = {r["key"]: r for r in dec1[0]["europe"]}
    lo, hi = sorted((rows["dax"], rows["ibex"], rows["mib"]), key=lambda r: r["chg"])[::2]
    bad = {"europe": f"The {lo['name']} moved {lo['chg']:+.2f}%, ahead of the "
                     f"{hi['name']} at {hi['chg']:+.2f}%."}
    assert [f.check for f in claims.verify(bad, dec1[0])] == ["ahead_of"]
    ok = {"europe": f"The {hi['name']} moved {hi['chg']:+.2f}%, ahead of the "
                    f"{lo['name']} at {lo['chg']:+.2f}%."}
    assert claims.verify(ok, dec1[0]) == []
    # Ahead of an event, or over another horizon, is not this comparison.
    for ok in (f"The {lo['name']} was quiet ahead of the Fed.",
               f"The {lo['name']} remains ahead of the {hi['name']} this year."):
        assert claims.verify({"europe": ok}, dec1[0]) == []


def test_breakevens_of_the_session_need_no_date(dec1):
    facts = json.loads(json.dumps(dec1[0]))
    for r in facts["breakevens"]:
        stale = r["key"] == "real10y"
        r.update(date="2026-11-30" if stale else facts["date"], off_session=stale,
                 as_of="2026-11-30" if stale else facts["date"])
    st = facts.setdefault("series_status", {})
    for k in ("be5y", "be10y", "fwd5y5y"):
        st[k] = {"market_status": "open", "data_status": "available"}
    st["real10y"] = {"market_status": "open", "data_status": "pending"}
    ok = {"rates": "Breakevens softened, the 10-year breakeven down 2bp."}
    assert [f for f in claims.verify(ok, facts) if f.check == "bond_date"] == []
    bad = {"rates": "The 10-year TIPS yield rose 10bp."}
    assert [f.series for f in claims.verify(bad, facts) if f.check == "bond_date"] == ["real10y"]


def test_a_fund_whose_bar_was_emptied_is_read_from_its_last_trade(monkeypatch):
    class Ticker:
        def __init__(self, symbol):
            self.history_metadata = {
                "regularMarketPrice": 738.75, "regularMarketTime": int(
                    pd.Timestamp("2026-12-02 16:00", tz="America/New_York").timestamp())}

        def history(self, **kw):
            idx = pd.DatetimeIndex(["2026-12-01", "2026-12-02"], tz="America/New_York")
            return pd.DataFrame({"Close": [739.05, np.nan]}, index=idx)

    monkeypatch.setitem(__import__("sys").modules, "yfinance",
                        types.SimpleNamespace(Ticker=Ticker))
    s = crosscheck._proxy_one("SPY", dt.date(2026, 11, 11), dt.date(2026, 12, 2))
    assert s.loc["2026-12-02"] == 738.75


def test_a_run_with_no_count_needs_one_in_the_pack(dec1):
    # The 2 December note: the KOSPI has no streak data in the pack.
    facts = _with_tech(dec1[0], rut={"streak_sessions": 7, "prior_streak_sessions": -2},
                       ndx={"streak_sessions": -1, "prior_streak_sessions": 3})
    for bad in ("KOSPI rose +1.22%, continuing a run of strength in Korean equities.",
                "The Nasdaq 100 fell, extending its losing streak.",
                "The Russell 2000 slipped, extending its losing streak."):
        assert [f.check for f in claims.verify({"international": bad}, facts)] == ["streak"]
    ok = "The Russell 2000 rose again, extending its winning streak."
    assert claims.verify({"equities": ok}, facts) == []


def test_a_market_that_traded_did_print(dec1):
    # The 2 December note: "The ASX 200 and NZX 50 did not print for this
    # session." Both traded; their closes were not yet available.
    facts = json.loads(json.dumps(dec1[0]))
    for r in facts["apac"]:
        if r["key"] in ("asx", "nz50"):
            r.update(date="2026-11-30", as_of="2026-11-30", off_session=True)
    st = facts.setdefault("series_status", {})
    st.update(asx={"market_status": "open", "data_status": "late"},
              nz50={"market_status": "open", "data_status": "late"})
    bad = {"international": "The ASX 200 and NZX 50 did not print for this session."}
    assert [f.series for f in claims.verify(bad, facts)
            if f.check == "closed_market"] == ["asx", "nz50"]
    st["nz50"] = {"market_status": "holiday", "data_status": "available"}
    ok = {"international": "New Zealand's NZX 50 was closed for a holiday."}
    assert [f for f in claims.verify(ok, facts) if f.check == "closed_market"] == []


def test_in_n_sessions_is_not_a_spread_coming_in():
    """4 December 2026: "its widest in 12 sessions" was read as "came in 12",
    a narrowing, and the note was held back after two rewrites."""
    facts = {"curve": {"5s30s": {"bp": 52.0, "delta": 2.0}}}
    ctx = {"spread_of": {}, "rows": {}}
    ok = "The 5s30s spread steepened 2bp to 52bp, its widest in 12 sessions."
    assert claims.spreads("rates", ok, facts, ctx) == []
    wrong = "The 5s30s spread came in 2bp to 52bp."
    assert claims.spreads("rates", wrong, facts, ctx)


# ---- 4 December 2026: the note that went out with the S&P 500 on the wrong
# side of its 200-day average. Each error has a test on the archived note
# and, where the rule is new, one on the corrected wording.
@pytest.fixture(scope="module")
def dec4():
    return _day("2026-12-04")


@pytest.fixture(scope="module")
def said4(dec4):
    return claims.verify(dec4[1], dec4[0])


def test_14_200_day_average_put_below_the_close(said4):
    f = _one(said4, "moving_average", "spx", section="linkedin")
    assert "0.95% below Friday's close" in f.sentence and "closed 0.95% below" in f.message


def test_14_holds_an_average_it_already_lost(said4):
    assert any("holds its 200-day" in f.message for f in said4
               if f.check == "moving_average" and f.section == "watching")


def test_14_a_close_below_it_would_be_the_first(said4):
    f = _one(said4, "moving_average", "spx", section="desk_view")
    assert "would be the first" in f.sentence


def test_14_had_been_trading_above_both_averages(said4):
    f = _one(said4, "moving_average", "ndx", section="desk_view")
    assert "27611" in f.message


def test_14_average_of_an_instrument_without_technicals(said4):
    assert _one(said4, "moving_average", "sensex").section == "international"
    assert _one(said4, "moving_average", "brent").section == "commodities"


def test_14_bel20_among_the_nordics(said4):
    assert _one(said4, "geography", "bel20").section == "europe"


def test_14_ftse_mib_as_a_stoxx600_constituent(said4):
    assert _one(said4, "constituent", "mib").section == "europe"


def test_14_dax_gain_turned_into_a_loss(said4):
    f = _one(said4, "gains_into_losses", "dax")
    assert "+0.27%" in f.message


def test_14_the_weeks_gains_and_worst_day_in_a_while(said4):
    assert _one(said4, "no_history", section="international")
    assert _one(said4, "no_history", section="tiktok")


def test_14_credit_spreads_from_etf_prices(said4):
    f = _one(said4, "credit_spread", section="tiktok")
    assert f.severity == "warn"


def test_14_every_measure_with_a_split_barometer(said4):
    assert "6 of 12" in _one(said4, "every_measure").message


def test_14_gilt_quoted_at_its_prior_close(said4):
    f = _one(said4, "prior_level", "gilt10")
    assert "5.22" in f.message


@pytest.mark.parametrize("sentence, held", [
    # the LinkedIn caption of the 9 December 2026 check run
    ("Equity headlines barely moved, the S&P 500 closed at 7258.07 against 7257.08 "
     "the prior session.", False),
    ("The S&P 500 closed at 7258.07, versus 7257.08 on Tuesday.", False),
    ("The S&P 500 closed at 7257.08.", True),
])
def test_a_prior_close_said_as_such(sentence, held):
    facts = {"us_equity": [{"key": "spx", "name": "S&P 500", "last": 7258.07,
                            "prev": 7257.08, "chg": 0.01, "as_of": "2026-12-09"}],
             "date": "2026-12-09"}
    got = [f for f in claims.verify({"linkedin": sentence}, facts) if f.check == "prior_level"]
    assert bool(got) is held


_TECH = {"technicals": [{"key": "spx", "name": "S&P 500", "last": 7297.07,
                         "ma50": 7560.99, "ma200": 7367.26,
                         "vs_ma50_pct": -3.49, "vs_ma200_pct": -0.95}],
         "us_equity": [{"key": "spx", "name": "S&P 500", "last": 7297.07,
                        "prev": 7405.98, "chg": -1.47, "as_of": "2026-12-04"}],
         "date": "2026-12-04"}


@pytest.mark.parametrize("sentence", [
    "Whether the S&P 500 regains its 200-day average of 7367.26, after closing 0.95% below it on Friday.",
    "The S&P 500 closed 3.49% below its 50-day average and 0.95% below its 200-day average.",
    "The number to watch: the S&P's 200-day average. The index just closed about one percent below it.",
])
def test_14_corrected_wording_passes(sentence):
    ctx = claims.context(_TECH)
    assert claims.moving_averages("watching", sentence, _TECH, ctx) == []


def test_a_sentence_still_failing_is_taken_out_not_the_note():
    """From 15 to 17 December 2026 the note was held four times on one or
    two sentences left after the rewrites."""
    import verifiers
    from verifiers.common import Failure
    content = {"headline": "Stocks rose", "takeaways": ["One.", "Two."],
               "europe": "Good one. Bad one.\n\nSecond paragraph.", "asia": "Only bad."}
    fail = lambda sec, s: Failure("claims", "ranking", "m", sec, s)  # noqa: E731
    out, gone = verifiers.drop_sentences(content, [
        fail("europe", "Bad one."), fail("takeaways", "Two."),
        fail("asia", "Only bad."), fail("headline", "Stocks rose")])
    assert out["europe"] == "Good one.\n\nSecond paragraph."
    assert out["takeaways"] == ["One."]
    assert out["asia"] == "Only bad."              # a section is never emptied
    assert out["headline"] == "Stocks rose"        # nor the headline cut
    assert [d["section"] for d in gone] == ["europe", "takeaways"]
    assert content["europe"] == "Good one. Bad one.\n\nSecond paragraph."


def test_the_dollar_index_is_checked_on_its_formula_when_uup_disagrees():
    """21 December 2026: UUP fell 2.62% on its yearly distribution, not yet
    booked as a dividend, and the fund check held the note three times on a
    dollar index that had moved -0.13%."""
    rates = {"eurusd": 0.32, "usdjpy": -0.09, "gbpusd": 0.07, "usdchf": -0.36,
             "usdcad": -0.34}

    def pack(dxy):
        fx = [{"key": "dxy", "name": "Dollar index", "chg": dxy, "last": 106.16,
               "date": "2026-12-21", "as_of": "2026-12-21"}]
        fx += [{"key": k, "name": k, "chg": v, "date": "2026-12-21", "as_of": "2026-12-21"}
               for k, v in rates.items()]
        return {"date": "2026-12-21", "fx": fx}

    uup = {"dxy": pd.Series([30.49, 29.69], index=pd.to_datetime(["2026-12-18", "2026-12-21"]))}
    found, detail = crosscheck.compare(pack(-0.13), uup)
    assert found == [] and detail["dxy"]["status"] == "passed"
    assert detail["dxy"]["formula_chg"] == -0.25
    # a dollar index the formula does not back is still held
    found, detail = crosscheck.compare(pack(2.0), uup)
    assert [f.series for f in found] == ["dxy"] and detail["dxy"]["status"] == "suspect"
