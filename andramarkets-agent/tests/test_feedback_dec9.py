"""Feedback of 9 December 2026 on the 7 December export, on top of the
client review of the 3 and 4 December exports (tests/test_feedback_dec8.py):
correlations measured on sessions, China's fixed release time, time_basis,
and the wording checks (positioning, usual relationships).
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


def test_no_weekend_enters_a_correlation():
    mf = _frame()
    # By hand, on the S&P 500's own sessions.
    spx = mf.raw["spx"].dropna().pct_change().dropna().tail(60)
    btc = mf.raw["btc"].dropna().pct_change().dropna()
    want = spx.corr(btc.reindex(spx.index))
    got = analytics.cross_correlation(mf, ["spx", "btc"]).at["spx", "btc"]
    assert got == round(want, 2)


# Points 2 (previous value) and 4 (status lists) are answered by the client
# review merged first (tests/test_feedback_dec8.py); what follows is what
# this branch adds on top.
import os                                               # noqa: E402
from pathlib import Path                                # noqa: E402

import pytest                                           # noqa: E402

import replay                                           # noqa: E402

DAYS = Path(os.getenv("ANDRA_VERIFY_DAYS") or Path(__file__).resolve().parent.parent / "replay")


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


def test_china_cpi_is_at_0930_beijing():
    events = list(_calendar().values())
    kept, _, counts = official_calendar.validate(events, END, dt.date(2026, 12, 8), readers={})
    cn = next(e for e in kept if e["region"] == "China")
    assert (cn["date"], cn["time"], cn["time_utc"]) == ("2026-12-08", "8:30 pm",
                                                        "2026-12-09T01:30:00Z")
    assert cn["corrected_from"] == {"date": "2026-12-08", "time": "9:00 pm"}
    assert cn["verified"] == "time_rule" and counts["time_rule"] == 1


# 4. Observation times.
def test_a_row_says_whether_its_time_was_observed():
    from andra.data import snapshot
    idx = pd.to_datetime(["2026-12-04", "2026-12-07"])
    raw = pd.DataFrame({"spx": [7300.0, 7222.54], "ftse": [10976.3, 10976.9]}, index=idx)
    snap = snapshot(raw, times={"spx": "2026-12-07T16:00:00-05:00"})
    mf = MarketFrame(px=raw, snap=snap, asof=END, missing=[], raw=raw)
    rows = {r["key"]: r for b in ("us_equity", "europe")
            for r in analytics.fact_pack(mf).get(b) or []}
    assert rows["spx"]["time_basis"] == "observed"
    assert rows["ftse"]["time_basis"] == "date_only" and rows["ftse"]["time"] is None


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
    assert window["Bitcoin vs S&P 500"]["effective_pairs"] == 60
    assert window["Bitcoin vs S&P 500"]["anchor"] == "spx"
