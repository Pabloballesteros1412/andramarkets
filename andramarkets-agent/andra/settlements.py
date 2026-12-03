"""The exchange's own settlement prices for WTI and Brent: the second source.

Every other reading of crude comes from one market data vendor. CME Group
publishes the daily settlement of each NYMEX delivery month on its own
settlements page: WTI (CL) and Brent Last Day Financial (BZ), which settles
on the ICE Brent price. The fact pack's close and change are compared with
the settlement of the same contract (verifiers/crosscheck.settlement).

On 1, 2 and 3 December 2026 the note quoted Brent on the March contract
(90.15 on 3 December) while the market's reference was February (92.94).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import urllib.request

log = logging.getLogger("andra.settlements")

URL = ("https://www.cmegroup.com/CmeWS/mvc/Settlements/Futures/Settlements/"
       "{product}/FUT?strategy=DEFAULT&tradeDate={date}&pageSize=50")
PRODUCTS = {"wti": 425, "brent": 424}
# The fact pack's close against the settlement: percent apart on the level,
# points apart on the session change. Beyond either, the note is held.
LEVEL_TOL, CHANGE_TOL = 0.5, 0.3
_MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
_CODES = "FGHJKMNQUVXZ"


def _num(text) -> float | None:
    text = str(text or "").replace(",", "").strip().rstrip("ABab'")
    if text.upper() in ("UNCH", "UNCHANGED"):
        return 0.0
    try:
        return float(text)
    except ValueError:
        return None


def _code(month: str) -> str | None:
    """'FEB 27' -> 'G27'."""
    parts = month.split()
    if len(parts) != 2 or parts[0][:3].upper() not in _MONTHS:
        return None
    return _CODES[_MONTHS.index(parts[0][:3].upper())] + parts[1][-2:]


def parse(text: str, root: str) -> dict[str, dict]:
    """{contract code: {"settle", "prev"}} from one settlements page."""
    out = {}
    for r in json.loads(text).get("settlements") or []:
        code, settle, change = _code(r.get("month") or ""), _num(r.get("settle")), _num(r.get("change"))
        if code and settle is not None and change is not None:
            out[root + code] = {"settle": settle, "prev": round(settle - change, 6)}
    return out


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0", "Accept": "application/json",
        "Referer": "https://www.cmegroup.com/"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", errors="replace")


def fetch(day: dt.date, get=_get) -> dict[str, dict] | None:
    """The settlements of `day` for WTI and Brent, by contract code (CLF27,
    BZG27). None when the page could not be read."""
    out = {}
    for key, product in PRODUCTS.items():
        root = "CL" if key == "wti" else "BZ"
        try:
            out.update(parse(get(URL.format(product=product, date=day.strftime("%m/%d/%Y"))), root))
        except Exception as e:  # noqa: BLE001
            log.warning("Exchange settlements for %s not read: %s", key, e)
            return None
    return out or None
