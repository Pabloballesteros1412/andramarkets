"""Technical levels, dollar returns, factor spreads, the daily calendar and
the Banco de Espana reader."""
import datetime as dt

import pandas as pd

from andra import data, weekly
from andra.analytics import _streak, factor_spreads, technicals, usd_returns
from demo_fixture import synthetic_frame

DAY = dt.date(2026, 11, 27)


def test_streak_counts_the_last_run_only():
    assert _streak(pd.Series([1, 2, 3, 2, 3, 4, 5])) == 3
    assert _streak(pd.Series([5, 4, 5, 4, 3])) == -2
    assert _streak(pd.Series([1, 2, 2])) == 0


def test_dollar_return_compounds_the_currency_move():
    mf = synthetic_frame(DAY)
    rows = {r["key"]: r for r in usd_returns(mf)}
    # Quoted EUR/USD: the currency's move is the pair's own move.
    eur = mf.get("eurusd")
    assert rows["dax"]["ccy_chg"] == round(eur, 3)
    # Quoted USD/JPY: a rise in the pair is a fall in the yen.
    jpy = mf.get("usdjpy")
    assert rows["nky"]["ccy_chg"] == round(100 / (1 + jpy / 100) - 100, 3)
    n = mf.get("nky")
    assert abs(rows["nky"]["chg_usd"]
               - ((1 + n / 100) * (1 + rows["nky"]["ccy_chg"] / 100) - 1) * 100) < 0.002


def test_no_dollar_return_for_a_market_closed_that_day():
    mf = synthetic_frame(DAY)
    mf.snap.loc["nky", "date"] = "2026-11-26"
    assert "nky" not in {r["key"] for r in usd_returns(mf)}


def test_levels_and_spreads_come_from_the_frame():
    mf = synthetic_frame(DAY)
    spx = next(r for r in technicals(mf) if r["key"] == "spx")
    s = mf.closes("spx")
    assert spx["ma200"] == round(float(s.tail(200).mean()), 2)
    assert spx["from_high52_pct"] <= 0 <= spx["from_low52_pct"]
    ew = factor_spreads(mf)[0]
    assert ew["chg"] == round(mf.get("rsp") - mf.get("spx"), 3)


PAGE = """<table>
<tbody class="cl__day-group" data-day="{d1}">
<tr class="cl__row" data-type="macro" data-imp="High"><td class="cl__ny">8:30 am</td>
<td class="cl__ev">Payrolls</td><td class="cl__region">US</td><td class="cl__prior">119K</td></tr>
<tr class="cl__row" data-type="macro" data-imp="Low"><td class="cl__ev">Minor</td></tr>
</tbody>
<tbody class="cl__day-group" data-day="{d0}">
<tr class="cl__row" data-type="macro" data-imp="High"><td class="cl__ev">Already reported</td></tr>
</tbody></table>"""


def test_daily_calendar_keeps_the_next_session_only():
    page = PAGE.format(d0="2026-11-27", d1="2026-11-30")
    rows = weekly.daily_calendar(DAY, dt.date(2026, 11, 30),
                                 pages={"2026-11-23": page, "2026-11-30": page})
    assert [r["event"] for r in rows] == ["Payrolls", "Payrolls"]
    assert rows[0]["region"] == "US" and rows[0]["values"] == [119.0]


def test_banco_de_espana_csv_with_spanish_months(monkeypatch):
    csv = ('"CODIGO DE LA SERIE",D_X,D_G0B1F0ZP\n'
           '"30 DIC 2025",1.0,3.100\n"02 ENE 2026",1.0,"_"\n"05 ENE 2026",1.0,3.150\n'
           '"FUENTE","",""\n')
    monkeypatch.setattr(data, "_get", lambda url: csv)
    s = data._official_one("bde:ti_1_3/D_G0B1F0ZP", dt.date(2025, 12, 1), dt.date(2026, 1, 31))
    assert s.to_dict() == {pd.Timestamp("2025-12-30"): 3.1, pd.Timestamp("2026-01-05"): 3.15}
