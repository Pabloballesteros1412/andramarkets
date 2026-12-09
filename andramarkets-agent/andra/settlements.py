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
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import urllib.request

log = logging.getLogger("andra.settlements")

BASE = "https://www.ice.com/marketdata/api/productguide/charting/"
PRODUCTS = {"BZ": "productId=254&hubId=403", "CL": "productId=425&hubId=619"}
STRIPS = 3                  # delivery months read per product, nearest first
# The fact pack's close against the settlement: percent apart on the level,
# points apart on the session change. Beyond either, the note is held.
LEVEL_TOL, CHANGE_TOL = 0.5, 0.3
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


def closing_quotes(text: str, root: str, day: dt.date) -> dict[str, dict]:
    """While the session's settlement is not yet in ICE's history (it was not
    at 18:13 New York on 9 December 2026), the contract list's last trade of
    the session and its change from the previous settlement: {"settle" (the
    last trade), "prev" (the previous settlement, exact), "basis"}. Only
    quotes timed on `day` (GMT)."""
    out = {}
    for r in json.loads(text):
        code = _code(root, r.get("marketStrip") or "")
        last, change, when = r.get("lastPrice"), r.get("change"), r.get("lastTime") or ""
        try:
            stamp = dt.datetime.strptime(when.replace(" GMT", ""), "%m/%d/%Y %I:%M %p").date()
        except ValueError:
            continue
        if code and last is not None and change is not None and stamp == day:
            out[code] = {"settle": float(last),
                         "prev": round(float(last) / (1 + float(change) / 100), 4),
                         "basis": "last_trade"}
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
            return {"settle": price, "prev": closes[i - 1][1], "basis": "settlement"}
    return None


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", errors="replace")


def fetch(day: dt.date, get=_get) -> dict[str, dict] | None:
    """The settlements of `day` for Brent and WTI, by contract code (BZG27,
    CLF27), each with its basis: settlement, or last_trade while ICE has not
    yet added the session's settlement to its history (closing_quotes). None
    when ICE could not be read. A contract with neither is left out, so the
    check holds it."""
    out = {}
    for root, query in PRODUCTS.items():
        try:
            text = get(BASE + "contract-data?" + query)
            listed, quotes = contracts(text, root), closing_quotes(text, root, day)
            for code, market in list(listed.items())[:STRIPS]:
                got = parse(get(f"{BASE}data/historical?marketId={market}&historicalSpan=1"), day)
                if got or code in quotes:
                    out[code] = got or quotes[code]
        except Exception as e:  # noqa: BLE001
            log.warning("Exchange settlements for %s not read: %s", root, e)
            return None
    return out or None
