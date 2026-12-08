"""One snapshot time for the markets that trade around the clock.

A currency or a digital asset has no close. Until 8 December 2026 each was
quoted at whatever it traded when the run happened (18:01 New York on 3
December, 17:55 on 4 December) and its prev was Yahoo's daily bar, which
closes at another hour again. So the prev of one export did not match the
last of the export before it: EUR/USD 1.0844 against 1.0819, Bitcoin
52,760.89 against 53,516.87.

Now both are taken at SNAPSHOT, 16:00 New York, the close of the NYSE session
the note reports on. (The run fires at 16:30 New York in winter, so 17:00
would not always be there yet, and 00:00 UTC would quote Bitcoin some twenty
hours before the session ends.) last is the snapshot of the session; prev is
the snapshot of the session before, read from that day's export in
data/history/ so that it is the figure published then. When that export is
not there, or quoted the series another way, prev is rebuilt from the hourly
bars at the same time and prev_basis says why. Any other series whose prev
is not the figure the last export published for the same day gets a
prev_basis too (revisions, below).
"""
from __future__ import annotations

import datetime as dt
import logging

import pandas as pd

from . import raw as sources
from .universe import BLOCKS

log = logging.getLogger("andra.snapshot_time")

NY = "America/New_York"
SNAPSHOT = dt.time(16, 0)
BLOCK_NAMES = ("fx", "fx_more", "fx_local", "digital")


def keys() -> dict[str, str]:
    """key -> Yahoo ticker of every series taken at SNAPSHOT: the currency
    pairs and the digital assets (not the dollar index, an ICE future)."""
    return {i.key: i.ticker for b in BLOCK_NAMES for i in BLOCKS[b]
            if i.ticker.endswith(("=X", "-USD"))}


def stamp(day: dt.date) -> str:
    return pd.Timestamp(dt.datetime.combine(day, SNAPSHOT), tz=NY).isoformat()


def at_snapshot(bars: pd.Series, day: dt.date) -> float | None:
    """The price at SNAPSHOT on `day`: the close of the last hourly bar that
    opened before it, on that New York day. Hourly bars carry their opening
    time."""
    if bars is None or bars.empty:
        return None
    t = bars.index.tz_convert(NY) if bars.index.tz else bars.index.tz_localize(NY)
    s = pd.Series(bars.to_numpy(dtype=float), index=t).dropna()
    cut = pd.Timestamp(dt.datetime.combine(day, SNAPSHOT), tz=NY)
    s = s[(s.index < cut) & (s.index >= cut - pd.Timedelta(hours=3))
          & (s.index.date == day)]
    return None if s.empty else float(s.iloc[-1])


def _hourly(ticker: str, start: dt.date, end: dt.date) -> pd.Series | None:
    try:
        import yfinance as yf
        h = yf.Ticker(ticker).history(start=start, end=end + dt.timedelta(days=1),
                                      interval="1h", auto_adjust=False)
    except Exception as e:  # noqa: BLE001
        log.warning("Hourly bars of %s not read: %s", ticker, e)
        return None
    return None if h is None or h.empty else h["Close"]


def prev_session(day: dt.date) -> dt.date:
    from .session import _schedule
    s = _schedule(day - dt.timedelta(days=14), day - dt.timedelta(days=1))
    return s.index[-1].date()


def fix(mf, previous: dict | None, fetch=_hourly) -> dict[str, dict]:
    """Puts every 24-hour series of `mf` on SNAPSHOT, in place: last, prev,
    chg, time and date in the snapshot table, and the two closes in the price
    frames. Returns key -> {snapshot_at, prev_basis} of the series it fixed
    (prev_basis None: prev is the figure published); a series whose hourly
    bars could not be read is left as it was."""
    day, before = mf.asof, prev_session(mf.asof)
    published = (previous or {}).get("series") or {}
    same_day = (previous or {}).get("date") == before.isoformat()
    out = {}
    for key, ticker in keys().items():
        if key not in mf.snap.index:
            continue
        bars = fetch(ticker, before, day)
        if bars is not None:
            sources.capture(key, "yahoo", f"{ticker} 1h {before}..{day}",
                            sources.frame_body(bars), bars)
        last = at_snapshot(bars, day)
        if last is None:
            log.warning("%s: no hourly bar before %s New York on %s; quoted as read.",
                        key, SNAPSHOT.strftime("%H:%M"), day)
            continue
        p = published.get(key) if same_day else None
        if p and p.get("snapshot_at") == stamp(before) and p.get("last") is not None:
            prev, basis = float(p["last"]), None
        else:
            prev = at_snapshot(bars, before)
            if prev is None:
                continue
            if not previous:
                basis = "rebuilt: no earlier export in data/history"
            elif not same_day:
                basis = (f"rebuilt: no export of {before} in data/history "
                         f"(the last is {previous.get('date')})")
            elif not p:
                basis = f"rebuilt: not in the export of {before}"
            else:
                basis = (f"fixing change: the export of {before} quoted {p.get('last')} "
                         f"taken at {p.get('snapshot_at') or 'the time of its run'}; "
                         f"prev is that day's {SNAPSHOT.strftime('%H:%M')} New York "
                         f"snapshot")
        for f in (mf.raw, mf.px):
            if f is not None and key in f.columns:
                f.loc[pd.Timestamp(day), key] = last
                f.loc[pd.Timestamp(before), key] = prev
                f.sort_index(inplace=True)
        rate = mf.snap.at[key, "unit"] == "pct"
        mf.snap.loc[key, ["last", "prev"]] = [last, prev]
        mf.snap.loc[key, "chg"] = (last - prev) * 100 if rate else 100.0 * (last / prev - 1.0)
        mf.snap.loc[key, ["date", "time", "prev_as_of"]] = [
            day.isoformat(), stamp(day), before.isoformat()]
        out[key] = {"snapshot_at": stamp(day), "prev_basis": basis}
    for col in ("snapshot_at", "prev_basis"):
        mf.snap[col] = pd.Series({k: v[col] for k, v in out.items() if v[col]},
                                 dtype=object)
    return out


def _places(x: float) -> int:
    s = repr(float(x))
    return 0 if "e" in s else len(s.split(".")[1].rstrip("0"))


def revisions(mf, previous: dict | None) -> dict[str, str]:
    """prev_basis for every other series whose prev is a close the last
    export also published (same day), at another figure: the source has
    revised it since (a settlement after a last trade, an official close
    after a provisional one, another file of the same rate). prev stays the
    source's figure; the reason is written next to it."""
    out = {}
    for key, b in ((previous or {}).get("series") or {}).items():
        if key not in mf.snap.index or b.get("last") is None:
            continue
        r = mf.snap.loc[key]
        if isinstance(r.get("prev_basis"), str) or r.get("prev_as_of") != b.get("as_of"):
            continue
        if abs(float(r["prev"]) - float(b["last"])) <= 0.5 * 10 ** -_places(b["last"]) + 1e-12:
            continue
        out[key] = (f"revision: the export of {previous['date']} published {b['last']} "
                    f"for {b['as_of']}; the source now gives {round(float(r['prev']), 6)}")
    if out:
        if "prev_basis" not in mf.snap.columns:
            mf.snap["prev_basis"] = pd.Series(dtype=object)
        for k, v in out.items():
            mf.snap.at[k, "prev_basis"] = v
    return out
