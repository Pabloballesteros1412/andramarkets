"""The exchange's own daily settlements for Brent and WTI: the second source.

Every other reading of crude comes from one market data vendor. ICE, the
exchange that lists Brent, publishes on its public product pages the daily
settlement of every delivery month of ICE Brent and ICE WTI (which settles
on the NYMEX WTI price). The fact pack's close and change are compared with
the settlement of the same contract (verifiers/crosscheck.settlement).

On 1, 2 and 3 December 2026 the note quoted Brent on the March contract
(90.15 on 3 December) while the market's reference was February. ICE's
settlements of February 2027 Brent on those days: 94.79, 95.33, 92.94.

CME's settlements page, read before, refuses requests from GitHub Actions.

ICE adds a session's settlement to the history hours after the close: on 9
December 2026 it was not there at 18:22 New York and was at 19:02 (Brent
89.70, WTI 82.01). Until then the vendor's Brent close is the last trade
(90.11 at 18:08), not the settlement. The run waits for it (wait).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import time
import urllib.request
from zoneinfo import ZoneInfo

from andra import futures

log = logging.getLogger("andra.settlements")

BASE = "https://www.ice.com/marketdata/api/productguide/charting/"
PRODUCTS = {"BZ": "productId=254&hubId=403", "CL": "productId=425&hubId=619"}
STRIPS = 3                  # delivery months read per product, nearest first
# The fact pack's close against the settlement: percent apart on the level,
# points apart on the session change. Beyond either, the note is held.
LEVEL_TOL, CHANGE_TOL = 0.5, 0.3
# How the run waits for the session's settlements: asks every PAUSE seconds
# until both reference contracts are there or New York reaches DEADLINE.
PAUSE, DEADLINE = 600, dt.time(20, 0)
_MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
_CODES = "FGHJKMNQUVXZ"


def _code(root: str, strip: str) -> str | None:
    """('BZ', 'Feb27') -> 'BZG27'."""
    month, year = strip[:3].upper(), strip[3:]
    if month not in _MONTHS or not year.isdigit():
        return None
    return f"{root}{_CODES[_MONTHS.index(month)]}{year[-2:]}"


def contracts(text: str, root: str) -> dict[str, int]:
    """{contract code: ICE market id} from a product's contract list, in the
    exchange's order (nearest delivery first)."""
    out = {}
    for r in json.loads(text):
        code = _code(root, r.get("marketStrip") or "")
        if code and r.get("marketId"):
            out[code] = int(r["marketId"])
    return out


def parse(text: str, day: dt.date) -> dict | None:
    """{"settle", "prev"} of `day` from one contract's daily history: the
    settlement of that session and of the session before it. None when the
    session is not in the history yet."""
    data = json.loads(text)
    bars = next((v for v in data.values() if isinstance(v, list)), []) \
        if isinstance(data, dict) else data
    closes = []
    for when, price in bars:
        closes.append((dt.datetime.strptime(when, "%a %b %d %H:%M:%S %Y").date(), float(price)))
    closes.sort()
    for i, (d, price) in enumerate(closes):
        if d == day and i > 0:
            return {"settle": price, "prev": closes[i - 1][1]}
    return None


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", errors="replace")


def fetch(day: dt.date, get=_get) -> dict[str, dict] | None:
    """The settlements of `day` for Brent and WTI, by contract code (BZG27,
    CLF27). None when ICE could not be read (on 15 December 2026 it answered
    the runner with 403 Forbidden all evening). A contract whose session is
    not published yet is left out."""
    out = {}
    for root, query in PRODUCTS.items():
        try:
            listed = contracts(get(BASE + "contract-data?" + query), root)
            for code, market in list(listed.items())[:STRIPS]:
                got = parse(get(f"{BASE}data/historical?marketId={market}&historicalSpan=1"), day)
                if got:
                    out[code] = got
        except Exception as e:  # noqa: BLE001
            log.warning("Exchange settlements for %s not read: %s", root, e)
            return None
    return out


def wait(day: dt.date, fetch_=None, now=None, sleep=time.sleep) -> dict | None:
    """fetch(day), asked again every PAUSE seconds until it holds the
    settlement of both reference contracts (Brent and WTI, andra/futures.py)
    or it is DEADLINE in New York on or after `day`. Returns the last reply.
    When ICE cannot be read at all (None) it returns at once: a refusal is
    not a session that has not settled yet, and on 15 December 2026 the run
    asked a refusing ICE for 100 minutes."""
    fetch_ = fetch_ or fetch
    now = now or (lambda: dt.datetime.now(ZoneInfo("America/New_York")))
    wanted = {futures.reference(root, day) for root in PRODUCTS}
    while True:
        got = fetch_(day)
        if got is None or wanted <= set(got):
            return got
        t = now()
        if (t.date(), t.time()) >= (day, DEADLINE):
            return got
        log.info("Settlements of %s not all published yet (%s); asking again "
                 "in %d min.", day, ", ".join(sorted(wanted - set(got or {}))),
                 PAUSE // 60)
        sleep(PAUSE)
