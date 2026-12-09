"""The reference contract of each future: the delivery month the market quotes.

Until 3 December 2026 the agent read the vendor's continuous series and took
whichever delivery month matched it. The continuous Brent series moved to
March early, so on 1, 2 and 3 December the note quoted the March contract
(90.15 on 3 December) while the market's reference, the contract the
exchange lists first, was February (92.94).

Now the contract is worked out from the exchange's own rules, before
anything is read:

    Brent (ICE, BZ)      the delivery month whose last trading day, the last
                         UK business day of the second month before it, has
                         not passed
    WTI (NYMEX, CL)      last trading day three business days before the 25th
                         of the month before delivery (four if the 25th is
                         not a business day)
    Natural gas (NG)     three business days before the first day of the
                         delivery month
    Metals, grains and   the first month of the exchange's active cycle whose
    softs                delivery has not started: it stays the reference
                         until the last day of the month before delivery

On the last trading day the expiring contract is still the reference.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from functools import lru_cache

CODES = "FGHJKMNQUVXZ"
MONTHLY = CODES


@dataclass(frozen=True)
class Rule:
    exchange: str          # the exchange suffix the vendor reads the contract by
    cycle: str             # delivery months listed as the reference
    expiry: str            # brent | wti | natgas | delivery


RULES = {
    "BZ": Rule("NYM", MONTHLY, "brent"),
    "CL": Rule("NYM", MONTHLY, "wti"),
    "NG": Rule("NYM", MONTHLY, "natgas"),
    "GC": Rule("CMX", "GJMQVZ", "delivery"),
    "SI": Rule("CMX", "HKNUZ", "delivery"),
    "HG": Rule("CMX", "HKNUZ", "delivery"),
    "ALI": Rule("CMX", MONTHLY, "delivery"),
    "PL": Rule("NYM", "FJNV", "delivery"),
    "PA": Rule("NYM", "HMUZ", "delivery"),
    "ZW": Rule("CBT", "HKNUZ", "delivery"),
    "ZC": Rule("CBT", "HKNUZ", "delivery"),
    "ZS": Rule("CBT", "FHKNQUX", "delivery"),
    "KC": Rule("NYB", "HKNUZ", "delivery"),
    "CC": Rule("NYB", "HKNUZ", "delivery"),
    "SB": Rule("NYB", "HKNV", "delivery"),
}
_MONTH_NAMES = ("January February March April May June July August September "
                "October November December").split()


@lru_cache(maxsize=None)
def _business_days(calendar: str, year: int) -> tuple[dt.date, ...]:
    import pandas_market_calendars as mcal
    days = mcal.get_calendar(calendar).valid_days(f"{year - 1}-12-01", f"{year + 1}-02-28")
    return tuple(d.date() for d in days)


def _before(calendar: str, day: dt.date, n: int) -> dt.date:
    """The n-th business day before `day`."""
    days = [d for d in _business_days(calendar, day.year) if d < day]
    return days[-n]


def _last_business_day(calendar: str, year: int, month: int) -> dt.date:
    return [d for d in _business_days(calendar, year)
            if (d.year, d.month) == (year, month)][-1]


def _shift(year: int, month: int, by: int) -> tuple[int, int]:
    y, m = divmod(year * 12 + month - 1 + by, 12)
    return y, m + 1


def last_day(root: str, year: int, month: int) -> dt.date:
    """The last day the contract for delivery in (year, month) is the
    reference."""
    rule = RULES[root]
    if rule.expiry == "brent":
        return _last_business_day("LSE", *_shift(year, month, -2))
    if rule.expiry == "wti":
        y, m = _shift(year, month, -1)
        the25 = dt.date(y, m, 25)
        open_25 = the25 in _business_days("NYSE", y)
        return _before("NYSE", the25, 3 if open_25 else 4)
    if rule.expiry == "natgas":
        return _before("NYSE", dt.date(year, month, 1), 3)
    return dt.date(year, month, 1) - dt.timedelta(days=1)


def reference(root: str, day: dt.date) -> str:
    """The reference contract on `day`, by its exchange code: BZG27."""
    rule = RULES[root]
    for n in range(0, 25):
        y, m = _shift(day.year, day.month, n)
        if CODES[m - 1] in rule.cycle and last_day(root, y, m) >= day:
            return f"{root}{CODES[m - 1]}{y % 100:02d}"
    raise ValueError(f"no reference contract for {root} on {day}")


def root_of(ticker: str) -> str | None:
    """The contract root of a continuous future ticker (BZ=F -> BZ)."""
    root = ticker[:-2] if ticker.endswith("=F") else None
    return root if root in RULES else None


def vendor_symbol(code: str) -> str:
    """BZG27 -> the symbol it is read by. Never published."""
    root = code[:-3]
    return f"{code}.{RULES[root].exchange}"


def month_name(code: str) -> str:
    """BZG27 -> February 2027."""
    return f"{_MONTH_NAMES[CODES.index(code[-3])]} 20{code[-2:]}"


def previous_session(day: dt.date) -> dt.date:
    """The NYSE session before `day`."""
    return _before("NYSE", day, 1)
