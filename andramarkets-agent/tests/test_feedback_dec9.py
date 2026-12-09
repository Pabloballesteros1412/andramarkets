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
from andra import data                                  # noqa: E402

try:                                                    # not in the code before the fix
    from andra import futures, history
except ImportError:                                     # pragma: no cover
    futures = history = None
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


# 3. The calendar. The site's rows of the week of 7 December 2026, as its
#    page printed them (AutoZone's actual was out before the 7 December
#    export was written, at 12:12 UTC on 8 December).
from andra import official_calendar, weekly          # noqa: E402

WEEK = """<table><tbody class="cl__day-group" data-day="2026-12-08">
<tr class="cl__row" data-type="earnings" data-imp="Medium"><td class="cl__ny">Before open</td>
<th><span class="cl__ev">AutoZone, Inc., AZO</span></th><td class="cl__region">US</td>
<td class="cl__prior">Est. EPS 53.89, quarter to Aug 2026</td>
<td class="cl__actual"><a class="cl__act">EPS 56.05</a><span class="cl__react">
<span class="cl__rlabel">First session</span> -6.74%, S&amp;P 500 +0.48%</span></td></tr>
<tr class="cl__row" data-type="macro" data-imp="Medium"><td class="cl__ny">8:30 am</td>
<th><span class="cl__ev">Trade balance, Oct 2026</span></th><td class="cl__region">US</td>
<td class="cl__prior">-105.0bn dollars</td></tr>
<tr class="cl__row" data-type="macro" data-imp="High"><td class="cl__ny">9:00 pm</td>
<th><span class="cl__ev">Consumer and producer prices (CPI, PPI)</span></th>
<td class="cl__region">China</td><td class="cl__prior"></td></tr>
</tbody></table>"""


def _calendar():
    return {e["event"]: e for e in weekly.daily_calendar(
        END, dt.date(2026, 12, 8), pages={"2026-12-07": WEEK})}


def test_autozone_has_its_figures_in_their_own_fields():
    az = _calendar()["AutoZone, Inc., AZO"]
    assert az["values"] == [53.89]                  # was [53.89, 2026, 56.05]
    assert (az["eps_estimate"], az["fiscal_period"], az["eps_actual"], az["eps_prior"]) == (
        53.89, "quarter to Aug 2026", 56.05, None)
    assert az["source"].endswith("/calendar/week/2026-12-07/")


def test_the_trade_balance_prior_has_its_period():
    tb = _calendar()["Trade balance, Oct 2026"]
    assert (tb["prior_value"], tb["prior_unit"], tb["prior_period"]) == (
        -105.0, "bn dollars", "Sep 2026")


def test_china_cpi_is_at_0930_beijing():
    events = list(_calendar().values())
    kept, _, counts = official_calendar.validate(events, END, dt.date(2026, 12, 8), readers={})
    cn = next(e for e in kept if e["region"] == "China")
    assert (cn["date"], cn["time"], cn["time_utc"]) == ("2026-12-08", "8:30 pm",
                                                        "2026-12-09T01:30:00Z")
    assert cn["corrected_from"] == {"date": "2026-12-08", "time": "9:00 pm"}
    assert cn["verified"] == "time_rule" and counts["time_rule"] == 1


def test_a_revised_prior_is_shown_beside_the_exported_one(tmp_path):
    path = tmp_path / "calendar.csv"
    sent = dict(_calendar()["Trade balance, Oct 2026"],
                prior_published="2026-11-05T13:30:00Z")
    history.record_calendar([sent], END, path)
    out_now = dict(sent, prior="-104.5bn dollars", actual="-98.2bn dollars")
    got, = history.released([out_now], path)
    assert (got["prior_as_exported"], got["prior"], got["prior_revised"]) == (
        "-105.0bn dollars", "-104.5bn dollars", True)
    assert (got["prior_period"], got["prior_published"], got["prior_exported_on"]) == (
        "Sep 2026", "2026-11-05T13:30:00Z", "2026-12-07")


def test_the_prior_publication_comes_from_the_bodys_schedule():
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    bea = {"U.S. International Trade in Goods and Services": [
        dt.datetime(2026, 11, 5, 8, 30, tzinfo=ny), dt.datetime(2026, 12, 8, 8, 30, tzinfo=ny)]}
    events = [_calendar()["Trade balance, Oct 2026"]]
    kept, _, _ = official_calendar.validate(events, END, dt.date(2026, 12, 8),
                                            readers={"BEA": lambda s, e: bea})
    assert (kept[0]["verified"], kept[0]["prior_published"]) == (True, "2026-11-05T13:30:00Z")


# 4. Observation times and one status per series.
import verifiers                                        # noqa: E402


def test_merval_late_without_a_row_is_in_every_list():
    """7 December: merval was in series_not_yet_published, reason late, and in
    neither series_late nor series_status."""
    facts = {"date": "2026-12-07", "americas": [], "series_without_print": [],
             "series_not_yet_published": ["merval"]}
    now = dt.datetime(2026, 12, 8, 12, 12, tzinfo=dt.timezone.utc)
    verifiers.verify_facts(facts, now=now)
    assert facts["series_status"]["merval"] == {
        "market_status": "open", "data_status": "late", "reason": "late"}
    assert "merval" in facts["series_late"]
    assert facts["off_session_reasons"]["merval"] == "late"


def test_every_listed_series_has_one_status_and_a_reason():
    folder = DAYS / "2026-12-07" / "input"
    if not folder.is_dir():
        pytest.skip("archived run of 2026-12-07 not fetched")
    facts = replay.load_folder(folder)["facts"]
    for k in ("series_status", "series_late", "series_pending", "series_off_session",
              "off_session_reasons"):
        facts.pop(k, None)
    verifiers.verify_facts(facts, now=dt.datetime(2026, 12, 8, 12, 12, tzinfo=dt.timezone.utc))
    status = facts["series_status"]
    listed = (set(facts["series_late"]) | set(facts["series_pending"])
              | set(facts["series_off_session"]) | set(facts["series_not_yet_published"]))
    assert listed <= set(status)
    assert all(facts["off_session_reasons"][k] == v["reason"] for k, v in status.items())
    assert {k for k, v in status.items() if v["data_status"] == "late"} == set(facts["series_late"])


def test_a_row_says_whether_its_time_was_observed():
    from andra.data import snapshot
    idx = pd.to_datetime(["2026-12-04", "2026-12-07"])
    raw = pd.DataFrame({"spx": [7300.0, 7222.54], "ftse": [10976.3, 10976.9]}, index=idx)
    snap = snapshot(raw, times={"spx": "2026-12-07T16:00:00-05:00"})
    assert snap.at["spx", "time_basis"] == "observed"
    assert snap.at["ftse", "time_basis"] == "date_only" and snap.at["ftse", "time"] is None


# 5. Wording: sentences of the 7 December note, each against its own pack.
from verifiers import claims                            # noqa: E402

DEC7 = [
    ("equities", "positioning",
     "We see this as a reduction of crowded positioning in high-beta and momentum "
     "names rather than a rotation into a single defensive sector, since utilities "
     "and staples also fell, albeit less, at -0.56% and -0.18% respectively.",
     "One possible explanation is a reduction of crowded positioning in high-beta "
     "and momentum names; testing it would take position or flow data."),
    ("takeaways", "positioning",
     "We read this as position unwind in crowded trades, momentum and small caps "
     "led the US declines, rather than a single macro catalyst hitting every asset "
     "the same way.",
     "Momentum and small caps led the US declines; position unwinding in crowded "
     "trades could be one explanation, which would need position or flow data to test."),
    ("digital", "usual_relationship",
     "Digital assets also broke from the standard script, with bitcoin rising +2.14% "
     "against falling equities rather than trading with its usual positive beta to risk.",
     "Bitcoin rose +2.14% while equities fell."),
    ("takeaways", "usual_relationship",
     "Gold held near flat at +0.04% even as the dollar index rose, a divergence from "
     "its usual inverse relationship with the greenback.",
     "Gold held near flat at +0.04% even as the dollar index rose."),
]


def _dec7():
    folder = DAYS / "2026-12-07" / "input"
    if not folder.is_dir():
        pytest.skip("archived run of 2026-12-07 not fetched")
    return replay.load_folder(folder)["facts"]


@pytest.mark.parametrize("section, check, published, corrected", DEC7,
                         ids=[f"{c}-{i}" for i, (_, c, _, _) in enumerate(DEC7)])
def test_published_on_7_december_now_fails(section, check, published, corrected):
    facts = _dec7()
    assert check in {f.check for f in claims.verify({section: published}, facts)}
    assert check not in {f.check for f in claims.verify({section: corrected}, facts)}


def test_a_usual_relationship_holds_with_the_correlation_in_the_pack():
    facts = dict(_dec7(), cross_asset_correlation_60d={"Bitcoin vs S&P 500": 0.46,
                                                        "Gold vs Dollar index": 0.05})
    said = ("Bitcoin rose +2.14% as equities fell, against its usual positive "
            "60-session correlation of 0.46 with the S&P 500.")
    assert "usual_relationship" not in {f.check for f in claims.verify({"digital": said}, facts)}
    gold = ("Gold held near flat at +0.04% even as the dollar index rose, a divergence "
            "from its usual inverse relationship with the greenback.")
    found = claims.verify({"takeaways": gold}, facts)
    assert "usual_relationship" in {f.check for f in found}      # +0.05: nothing usual


def test_the_pack_has_the_cross_asset_correlations():
    mf = _frame()
    values, window = analytics.cross_asset_correlation(mf)
    assert set(values) == {"Bitcoin vs S&P 500"}
    assert window["Bitcoin vs S&P 500"]["count"] == 60
    assert window["Bitcoin vs S&P 500"]["anchor"] == "spx"
