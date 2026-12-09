"""The next session's events, checked against the releasing body's own schedule.

The calendar comes from the site's pages (andra/weekly.daily_calendar), which
are compiled by hand and by feed. The pack of 1 December 2026 listed "GDP" for
the United States on 2 December at 8:30 am: the BEA published county figures
that morning, and the national accounts on 23 December.

Every event gets:
    timezone         America/New_York, the zone its time is written in
    time_utc         the same instant in UTC (null when it has no clock time)
    official_source  the body's schedule it was checked against, or null
    verified         true when that schedule has the event on that date; the
                     string "unchecked" when the body is not one of those
                     below or its schedule could not be read

An event the body's schedule has at another date or time inside the window is
corrected to the official one (corrected_from keeps what the site said). An
event the schedule does not have in the window is removed and listed in
calendar_removed. A schedule that cannot be read never holds the note: the
event stays, unchecked.

Bodies read: BEA, Federal Reserve, BLS, Eurostat and the ECB. China's NBS
publishes at a fixed time (TIME_RULES): its events get that time, verified
"time_rule". Company results and every other country stay unchecked.

An event checked against a schedule gets prior_published: when the release
before it on that schedule came out, the publication of the prior figure.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import logging
import re
from zoneinfo import ZoneInfo

log = logging.getLogger("andra.calendar")

NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
TIMEZONE = "America/New_York"

SOURCES = {
    "BEA": "https://apps.bea.gov/API/signup/release_dates.json",
    "Fed": "https://www.federalreserve.gov/json/calendar.json",
    "BLS": "https://www.bls.gov/schedule/news_release/bls.ics",
    "Eurostat": "https://ec.europa.eu/eurostat/o/calendars/eventsJson",
    "ECB": "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html",
    "NBS": "https://www.stats.gov.cn/english/",
}

# Bodies whose schedule is not read but whose releases come out at one
# clock time: the event is set to that time on the local date the site's
# time falls on, and marked verified "time_rule". The site gave China's CPI
# and PPI of 9 December 2026 at 21:00 New York; the NBS publishes at 09:30
# Beijing time, 20:30 New York.
TIME_RULES = (
    ("China", r"\bCPI\b|\bPPI\b|consumer price|producer price", "NBS",
     ZoneInfo("Asia/Shanghai"), dt.time(9, 30)),
)

# (region, what the site calls the event, body, the name on the body's schedule)
RULES = (
    ("US", r"\bGDP\b|gross domestic product", "BEA", r"^Gross Domestic Product$"),
    ("US", r"\bPCE\b|personal (?:income|spending|consumption)", "BEA",
     r"^Personal Income and Outlays$"),
    ("US", r"^(?!.*\b(?:advance|goods)\b).*(?:trade balance|international trade)", "BEA",
     r"^U\.S\. International Trade in Goods and Services$"),
    ("US", r"\b(?:FOMC|Fed) minutes", "Fed", r"^FOMC Minutes$"),
    ("US", r"\b(?:FOMC|Fed|Powell)\b.*press conference", "Fed", r"^FOMC Press Conference$"),
    ("US", r"FOMC (?:rate |interest rate |policy )?(?:decision|statement|meeting)"
           r"|Fed(?:eral Reserve)? (?:interest )?rate decision"
           r"|fed(?:eral)? funds (?:rate|target)", "Fed", r"^FOMC Meeting$"),
    ("US", r"beige book", "Fed", r"^Beige Book$"),
    ("US", r"non-?farm|payrolls|unemployment rate|employment situation"
           r"|average hourly earnings", "BLS", r"Employment Situation"),
    ("US", r"\bCPI\b|consumer price", "BLS", r"Consumer Price Index"),
    ("US", r"\bPPI\b|producer price", "BLS", r"Producer Price Index"),
    ("US", r"JOLTS|job openings", "BLS", r"Job Openings and Labor Turnover"),
    ("US", r"employment cost", "BLS", r"Employment Cost Index"),
    ("US", r"productivity|unit labou?r costs", "BLS", r"Productivity and Costs"),
    ("US", r"(?:import|export) prices", "BLS", r"Import and Export Price"),
    ("Euro area", r"(?:HICP|inflation).*flash|flash.*(?:HICP|inflation)", "Eurostat",
     r"^Flash estimate inflation euro area$"),
    ("Euro area", r"unemployment", "Eurostat", r"^Unemployment$"),
    ("Euro area", r"\bGDP\b", "Eurostat", r"^GDP"),
    ("Euro area", r"retail (?:sales|trade)", "Eurostat", r"^Retail trade$"),
    ("Euro area", r"\bPPI\b|producer price", "Eurostat",
     r"^Industrial producer prices, domestic market$"),
    ("Euro area", r"industrial production", "Eurostat", r"^Industrial production"),
    ("Euro area", r"ECB.*press conference", "ECB", r"^Press conference$"),
    ("Euro area", r"ECB.*(?:rate|monetary policy) decision|ECB interest rate"
                  r"|deposit facility rate", "ECB", r"^Monetary policy decision$"),
)

_CLOCK = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*([ap])\.?m\.?", re.I)


# ------------------------------------------------------------------ times
def _instant(date: str, time: str | None) -> dt.datetime | None:
    """The event's New York date and clock time as an aware datetime."""
    m = _CLOCK.match(time or "")
    if not m or not date:
        return None
    hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return dt.datetime.combine(dt.date.fromisoformat(date),
                               dt.time(hour, int(m.group(2))), NY)


def _clock(t: dt.datetime) -> str:
    """8:30 am, as the site writes it."""
    t = t.astimezone(NY)
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"


def _z(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def annotate(event: dict) -> dict:
    """timezone and time_utc on an event, and verified = "unchecked" until a
    schedule says otherwise."""
    at = _instant(event.get("date"), event.get("time"))
    event["timezone"] = TIMEZONE
    event["time_utc"] = _z(at) if at else None
    event.setdefault("official_source", None)
    event.setdefault("verified", "unchecked")
    return event


# ------------------------------------------------- the bodies' schedules
# Each reader returns {name on the schedule: [aware datetimes]}.
def _get(url: str) -> str:
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8-sig", errors="replace")


def _bea(start: dt.date, end: dt.date) -> dict:
    return {name: [dt.datetime.fromisoformat(d) for d in v.get("release_dates", [])]
            for name, v in json.loads(_get(SOURCES["BEA"])).items() if isinstance(v, dict)}


def _fed(start: dt.date, end: dt.date) -> dict:
    out: dict = {}
    for e in json.loads(_get(SOURCES["Fed"])).get("events", []):
        days = re.findall(r"\d+", str(e.get("days") or ""))
        if e.get("type") not in ("FOMC", "Beige") or not days or not e.get("month"):
            continue
        # A two-day meeting ends, and is announced, on its last day.
        date = f"{e['month']}-{int(days[-1]):02d}"
        at = _instant(date, (e.get("time") or "").replace(".", ""))
        if at:
            out.setdefault(html.unescape(e.get("title") or "").strip(), []).append(at)
    return out


def _bls(start: dt.date, end: dt.date) -> dict:
    """The BLS release calendar (iCalendar). Times without a zone are
    Washington's."""
    out: dict = {}
    text = re.sub(r"\r?\n[ \t]", "", _get(SOURCES["BLS"]))      # unfold
    for block in text.split("BEGIN:VEVENT")[1:]:
        name = re.search(r"^SUMMARY[^:\n]*:(.+)$", block, re.M)
        when = re.search(r"^DTSTART[^:\n]*:(\d{8})T(\d{4})\d{0,2}(Z?)", block, re.M)
        if not name or not when:
            continue
        at = dt.datetime.strptime(when.group(1) + when.group(2), "%Y%m%d%H%M")
        out.setdefault(name.group(1).strip(), []).append(
            at.replace(tzinfo=UTC if when.group(3) else NY))
    if not out:
        raise ValueError("no events in the BLS calendar")
    return out


def _eurostat(start: dt.date, end: dt.date) -> dict:
    """Eurostat's release calendar. Its times are Luxembourg's clock (euro
    indicators come out at 11:00 there), written with a Z that is not UTC."""
    url = (f"{SOURCES['Eurostat']}?start={start.isoformat()}T00:00:00.000Z"
           f"&end={(end + dt.timedelta(days=1)).isoformat()}T00:00:00.000Z")
    out: dict = {}
    for e in json.loads(_get(url)):
        at = dt.datetime.strptime(e["start"][:16], "%Y-%m-%dT%H:%M")
        out.setdefault(e["title"].strip(), []).append(
            at.replace(tzinfo=ZoneInfo("Europe/Luxembourg")))
    return out


def _ecb(start: dt.date, end: dt.date) -> dict:
    """The Governing Council's monetary policy meetings. The page gives the
    days; the decision is published at 14:15 Frankfurt time on the second
    and the press conference starts at 14:45."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "|", _get(SOURCES["ECB"])))
    out: dict = {"Monetary policy decision": [], "Press conference": []}
    for d, m, y in re.findall(r"(\d{2})/(\d{2})/(\d{4})[ |]*Governing Council of the ECB: "
                              r"monetary policy meeting[^|]*Day 2", text):
        day = dt.date(int(y), int(m), int(d))
        zone = ZoneInfo("Europe/Berlin")
        out["Monetary policy decision"].append(dt.datetime.combine(day, dt.time(14, 15), zone))
        out["Press conference"].append(dt.datetime.combine(day, dt.time(14, 45), zone))
    if not out["Press conference"]:
        raise ValueError("no monetary policy meeting in the ECB calendar")
    return out


READERS = {"BEA": _bea, "Fed": _fed, "BLS": _bls, "Eurostat": _eurostat, "ECB": _ecb}


# --------------------------------------------------------------- the check
def _rule(event: dict):
    for region, pattern, body, name in RULES:
        if event.get("region") == region and re.search(pattern, event.get("event") or "", re.I):
            return body, name
    return None


def _time_rule(e: dict, counts: dict) -> None:
    for region, pattern, body, zone, clock in TIME_RULES:
        if e.get("region") != region or not re.search(pattern, e.get("event") or "", re.I):
            continue
        at = _instant(e.get("date"), e.get("time"))
        if at is None:
            return
        local = at.astimezone(zone).date()
        official = dt.datetime.combine(local, clock, zone)
        e["official_source"] = SOURCES[body]
        e["verified"] = "time_rule"
        if official != at:
            e["corrected_from"] = {"date": e.get("date"), "time": e.get("time")}
            e["date"], e["time"] = official.astimezone(NY).date().isoformat(), _clock(official)
            e["time_utc"] = _z(official)
            e.pop("weekday", None)
            counts["corrected"] += 1
        return


def validate(events: list[dict], session: dt.date, nxt: dt.date,
             readers: dict | None = None) -> tuple[list[dict], list[dict], dict]:
    """The events checked against their bodies' schedules, for the window
    after `session` and up to `nxt`. Returns the events kept (annotated,
    corrected where the schedule says otherwise), the events removed, and
    the counts for the manifest."""
    readers = READERS if readers is None else readers
    schedules: dict = {}
    kept, removed = [], []
    counts = {"events": 0, "verified": 0, "corrected": 0, "removed": 0, "unchecked": 0,
              "time_rule": 0}
    for e in events:
        e = annotate(e)
        rule = _rule(e)
        if not rule:
            _time_rule(e, counts)
        if rule:
            body, name = rule
            e["official_source"] = SOURCES[body]
            if body not in schedules:
                try:
                    schedules[body] = readers[body](session, nxt)
                except Exception as ex:  # noqa: BLE001
                    log.warning("%s schedule not read: %s", body, ex)
                    schedules[body] = None
            if schedules[body] is not None:
                times = sorted(t for n, ts in schedules[body].items()
                               if re.search(name, n) for t in ts)
                window = [t for t in times
                          if session < t.astimezone(NY).date() <= nxt]
                if not window:
                    later = [t for t in times if t.astimezone(NY).date() > nxt]
                    removed.append({**e, "verified": False,
                                    "official_next": _z(later[0]) if later else None})
                    log.warning("Calendar: \"%s\" (%s) is not on the %s schedule for "
                                "%s. Removed.", e.get("event"), e.get("region"), body,
                                e.get("date"))
                    continue
                same_day = [t for t in window
                            if t.astimezone(NY).date().isoformat() == e.get("date")]
                at = (same_day or window)[0]
                official = (at.astimezone(NY).date().isoformat(), _clock(at))
                if e["time_utc"] != _z(at):
                    e["corrected_from"] = {"date": e.get("date"), "time": e.get("time")}
                    e["date"], e["time"] = official
                    e["time_utc"] = _z(at)
                    e.pop("weekday", None)
                    counts["corrected"] += 1
                e["verified"] = True
                # When the figure the site gives as prior came out: the
                # release before this one on the same schedule.
                earlier = [t for t in times if t < at]
                if "prior_value" in e or "prior_range" in e:
                    e["prior_published"] = _z(earlier[-1]) if earlier else None
        counts["verified" if e["verified"] is True else
               "time_rule" if e["verified"] == "time_rule" else "unchecked"] += 1
        kept.append(e)
    counts["events"], counts["removed"] = len(kept), len(removed)
    return kept, removed, counts
