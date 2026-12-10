"""The next session's events against the releasing body's own schedule
(andra/official_calendar.py). The schedules below are cut from what each
body served on 3 December 2026."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from andra import official_calendar as oc

SESSION, NEXT = dt.date(2026, 12, 1), dt.date(2026, 12, 2)

BEA = json.dumps({
    "Gross Domestic Product": {"release_dates": [
        "2026-11-25T13:30:00+00:00", "2026-12-23T13:30:00+00:00"]},
    "GDP by County and Personal Income by County": {"release_dates": [
        "2026-12-02T13:30:00+00:00"]},
    "U.S. International Trade in Goods and Services": {"release_dates": [
        "2026-12-08T13:30:00+00:00"]}})
FED = json.dumps({"events": [
    {"title": "FOMC Meeting", "time": "2:00 p.m.", "month": "2026-12", "days": "8-9",
     "type": "FOMC"},
    {"title": "FOMC Press Conference", "time": "2:30 p.m.", "month": "2026-12", "days": "9",
     "type": "FOMC"},
    {"title": "Speech - Governor Cook", "time": "2:15 p.m.", "month": "2026-12", "days": "9",
     "type": "Speeches"}]})
EUROSTAT = json.dumps([
    {"start": "2026-12-02T11:00Z", "title": "Unemployment", "period": "October 2026"},
    {"start": "2026-12-01T11:00Z", "title": "Flash estimate inflation euro area"}])
ECB = ("<dt>16/12/2026 </dt><dd>Governing Council of the ECB: monetary policy meeting "
       "in Frankfurt (Day 1)</dd><dt>17/12/2026 </dt><dd>Governing Council of the ECB: "
       "monetary policy meeting in Frankfurt (Day 2), followed by press conference</dd>")
BLS = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Employment Situation for "
       "November 2026\r\nDTSTART;TZID=US-Eastern:20261204T083000\r\nEND:VEVENT\r\n"
       "BEGIN:VEVENT\r\nSUMMARY:Job Openings and Labor Turnover Survey\r\n"
       "DTSTART:20261202T150000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
PAGES = {"BEA": BEA, "Fed": FED, "BLS": BLS, "Eurostat": EUROSTAT, "ECB": ECB}


@pytest.fixture()
def served(monkeypatch):
    """Each body's schedule as served; a body set to None refuses the request."""
    pages = dict(PAGES)

    def get(url):
        body = next(b for b, u in oc.SOURCES.items() if url.startswith(u))
        if pages[body] is None:
            raise OSError("HTTP Error 403: Forbidden")
        return pages[body]

    monkeypatch.setattr(oc, "_get", get)
    return pages


def _event(event, region="US", time="8:30 am", date="2026-12-02"):
    return {"date": date, "time": time, "event": event, "region": region,
            "consensus": "", "prior": "", "importance": "High", "values": {}}


def test_every_event_carries_its_time_zone_and_utc_time():
    e = oc.annotate(_event("Macy's, Inc., M", time="Before open"))
    assert (e["timezone"], e["time_utc"], e["verified"]) == ("America/New_York", None, "unchecked")
    assert oc.annotate(_event("ISM services", time="10:00 am"))["time_utc"] == "2026-12-02T15:00:00Z"
    # Summer time: New York is four hours behind UTC.
    assert oc.annotate(_event("ISM", time="10:00 am", date="2026-07-06"))["time_utc"] == \
        "2026-07-06T14:00:00Z"


def test_gdp_listed_on_a_day_the_bea_does_not_publish_it_is_removed(served):
    # The pack of 1 December 2026: "GDP" for 2 December. The BEA published
    # county figures that morning and the national accounts on the 23rd.
    kept, removed, counts = oc.validate([_event("GDP")], SESSION, NEXT)
    assert kept == [] and counts["removed"] == 1
    assert removed[0]["verified"] is False
    assert removed[0]["official_next"] == "2026-12-23T13:30:00Z"
    assert removed[0]["official_source"] == oc.SOURCES["BEA"]


def test_an_event_on_the_official_schedule_is_verified(served):
    kept, removed, counts = oc.validate(
        [_event("Unemployment rate, Oct 2026", "Euro area", "5:00 am"),
         _event("Job openings (JOLTS), Oct 2026", time="10:00 am")], SESSION, NEXT)
    assert not removed and counts == {"events": 2, "verified": 2, "corrected": 0,
                                      "removed": 0, "unchecked": 0, "time_rule": 0}
    # Eurostat's 11:00 is Luxembourg's clock: 10:00 UTC in winter.
    assert kept[0]["verified"] is True and kept[0]["time_utc"] == "2026-12-02T10:00:00Z"
    assert kept[0]["official_source"] == oc.SOURCES["Eurostat"]
    assert "corrected_from" not in kept[0] and kept[1]["time_utc"] == "2026-12-02T15:00:00Z"


def test_a_wrong_time_is_corrected_to_the_official_one(served):
    kept, _, counts = oc.validate(
        [_event("Unemployment rate, Oct 2026", "Euro area", "4:00 am")], SESSION, NEXT)
    assert kept[0]["time"] == "5:00 am" and kept[0]["verified"] is True
    assert kept[0]["corrected_from"] == {"date": "2026-12-02", "time": "4:00 am"}
    assert counts["corrected"] == 1


def test_a_wrong_day_inside_the_window_is_corrected(served):
    # Before a long weekend the window runs to the next session.
    kept, removed, _ = oc.validate(
        [_event("FOMC rate decision", time="2:00 pm", date="2026-12-08")],
        dt.date(2026, 12, 7), dt.date(2026, 12, 9))
    assert not removed
    assert (kept[0]["date"], kept[0]["time"], kept[0]["time_utc"]) == (
        "2026-12-09", "2:00 pm", "2026-12-09T19:00:00Z")


def test_a_schedule_that_cannot_be_read_leaves_the_event_unchecked(served):
    served["BLS"] = None
    kept, removed, counts = oc.validate(
        [_event("Nonfarm payrolls, Nov 2026", date="2026-12-04")],
        dt.date(2026, 12, 3), dt.date(2026, 12, 4))
    assert not removed and kept[0]["verified"] == "unchecked"
    assert kept[0]["official_source"] == oc.SOURCES["BLS"] and counts["unchecked"] == 1


def test_events_of_other_bodies_stay_unchecked(served):
    kept, removed, counts = oc.validate(
        [_event("Salesforce, Inc., CRM", time="After close"),
         _event("RatingDog China services PMI", "China", "8:45 pm"),
         _event("Testimony by Fed Vice Chair for Supervision Michelle W. Bowman",
                time="10:00 am")], SESSION, NEXT)
    assert not removed and counts["unchecked"] == 3
    assert all(e["official_source"] is None for e in kept)


def test_each_schedule_is_read_as_its_body_writes_it(served):
    utc = lambda t: t.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M")   # noqa: E731
    assert utc(oc._fed(SESSION, NEXT)["FOMC Meeting"][0]) == "2026-12-09 19:00"
    assert "Speech - Governor Cook" not in oc._fed(SESSION, NEXT)
    assert utc(oc._ecb(SESSION, NEXT)["Monetary policy decision"][0]) == "2026-12-17 13:15"
    assert utc(oc._ecb(SESSION, NEXT)["Press conference"][0]) == "2026-12-17 13:45"
    bls = oc._bls(SESSION, NEXT)
    assert utc(bls["Employment Situation for November 2026"][0]) == "2026-12-04 13:30"
    assert utc(bls["Job Openings and Labor Turnover Survey"][0]) == "2026-12-02 15:00"
    assert utc(oc._bea(SESSION, NEXT)["Gross Domestic Product"][1]) == "2026-12-23 13:30"
