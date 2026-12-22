"""Ingestion and quality control.

Swappable provider layer: Yahoo and FRED cover the build with no cost;
`bloomberg` is a stub so blpapi or Refinitiv can be wired in without touching
anything downstream.

Output contract, always the same:
    MarketFrame.px    closing prices, dates x key
    MarketFrame.snap  one row per instrument: last, chg, w1, m1, m3, ytd, z,
                      and the instrument's own print: date (its session date,
                      in its exchange's time zone) and time (ISO timestamp,
                      when the provider reports it)

No module downstream ever sees a vendor symbol, only the key.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field as dc_field

import numpy as np
import pandas as pd

from . import futures
from . import raw as sources
from .universe import (BLOCKS, FX, FX_LOCAL, FX_MORE, Instrument, all_instruments,
                       fx_only_keys)

log = logging.getLogger("andra.data")
WINDOW_DAYS = 400


def _utc_now() -> str:
    """Now in UTC, ISO 8601 to the second: when a source's answer came in."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class MarketFrame:
    px: pd.DataFrame
    snap: pd.DataFrame
    asof: dt.date
    missing: list[str]
    stale: list[str] = dc_field(default_factory=list)
    # The closes as printed, before any forward fill. None for frames built
    # without one (the demo, whose closes have no gaps to fill).
    raw: pd.DataFrame | None = None

    def block(self, name: str) -> pd.DataFrame:
        keys = [i.key for i in BLOCKS[name] if i.key in self.snap.index]
        return self.snap.loc[keys]

    def rows(self, name: str) -> list[dict]:
        d = self.block(name)
        return [] if d.empty else d.reset_index().to_dict("records")

    def get(self, key: str, field: str = "chg") -> float | None:
        try:
            v = float(self.snap.at[key, field])
            return None if pd.isna(v) else v
        except Exception:
            return None

    def series(self, key: str, n: int = 120) -> pd.Series:
        return self.px[key].dropna().tail(n)

    def closes(self, key: str) -> pd.Series:
        """The instrument's own sessions only: the forward fill that joins
        markets with different holidays would add days that never traded."""
        f = self.px if self.raw is None else self.raw
        return f[key].dropna() if key in f.columns else pd.Series(dtype=float)


def _yahoo_one(ins: Instrument, start: dt.date, end: dt.date):
    """One ticker's daily closes, indexed by its own exchange's session date.

    Yahoo leaves the close of the latest daily bar empty for a while after
    many non-US markets have closed (Nikkei, Hang Seng, Euro Stoxx): the
    official close sits only in the chart metadata, as regularMarketPrice at
    regularMarketTime. Read without it, those markets look as if they had not
    printed. The metadata close fills that bar, and its timestamp is kept as
    the print time whenever it is the bar's close.

    Returns the closes, the print time and, for a future, the delivery month
    it is quoted on (andra/futures.py): its code, last, prev and where the
    prev came from.
    """
    import yfinance as yf
    t = yf.Ticker(ins.ticker)
    h = t.history(start=start, end=end + dt.timedelta(days=1), interval="1d",
                  auto_adjust=False)
    if h is None or h.empty:
        return None, None, None
    s = h["Close"].astype(float)
    if s.index.tz is not None:
        s.index = s.index.tz_localize(None)
    s.index = s.index.normalize()
    s = s[~s.index.duplicated(keep="last")]

    meta = t.history_metadata or {}
    price, when, tz = (meta.get("regularMarketPrice"), meta.get("regularMarketTime"),
                       meta.get("exchangeTimezoneName"))
    sources.capture(ins.key, "yahoo", f"{ins.ticker} 1d {start}..{end}",
                    sources.frame_body(h, {"regularMarketPrice": price,
                                           "regularMarketTime": when}),
                    h["Close"], market_price=price, market_time=when)
    stamp = None
    if price is not None and when and tz:
        ts = pd.Timestamp(when, unit="s", tz="UTC").tz_convert(tz)
        day = ts.tz_localize(None).normalize()
        if start <= day.date() <= end and pd.isna(s.get(day)):
            s.loc[day] = float(price)
            s = s.sort_index()
        last = s.dropna()
        if (not last.empty and last.index[-1] == day
                and abs(last.iloc[-1] - price) <= 1e-6 * max(1.0, abs(price))):
            stamp = ts.isoformat()
    contract = None
    if ins.ticker.endswith("=F") or ins.ticker == "DX-Y.NYB":   # trade into the evening
        s = _settled(s, meta, end)
    root = futures.root_of(ins.ticker)
    if root:
        s, contract = _on_reference(ins.key, root, s, end)
    if ((ins.ticker in HOURLY_CLOSE or ins.ticker in US_HOURLY_CLOSE
            or ins.ticker.endswith("-USD"))
            and pd.isna(s.get(pd.Timestamp(end)))):
        close = _hourly_close(t, end)
        if close is not None:
            s.loc[pd.Timestamp(end)] = close
            s = s.sort_index()
            if ins.ticker in US_HOURLY_CLOSE:
                log.warning("%s: no daily close for %s; the last hourly bar is "
                            "used (%.2f).", ins.ticker, end, close)
    return s, stamp, contract


# Once the next bar has opened, Yahoo empties the close of the one before and
# the metadata no longer holds it: digital assets after 00:00 UTC, Sydney
# after its next open. The run of 2 December 2026, made at 18:55 New York,
# quoted Bitcoin at the 1 December close and the ASX 200 as not printed. The
# day's last hourly bar holds that close for these (within 0.04% for the
# indices and 0.2% for digital assets over three months); for Wellington,
# Seoul, Tokyo, Taipei or Singapore it does not, so they are left as they are.
HOURLY_CLOSE = {"^AXJO", "^HSI", "^JKSE", "^KLSE", "^BSESN"}

# On 15 and 16 December 2026 Yahoo had no daily bar for the S&P 500, the Dow
# or the VIX until the next morning, and even its chart metadata still gave
# the close of the day before, so the note was held both evenings. The
# day's hourly bars were there. Over the six months to December 2026 the
# last hourly bar's close was within 0.01% of the official close at the
# median and 0.06% at the 95th percentile (VIX 0.04% and 0.13%; at most
# 0.22%, VIX 0.36%, Nasdaq 100 0.55% on one day). The ETF cross-check
# (verifiers/crosscheck.py) still compares each with its fund.
US_HOURLY_CLOSE = {"^GSPC", "^DJI", "^NDX", "^RUT", "^VIX"}


def _hourly_close(t, day: dt.date) -> float | None:
    try:
        h = t.history(start=day, end=day + dt.timedelta(days=2), interval="1h",
                      auto_adjust=False)
    except Exception as e:  # noqa: BLE001
        log.warning("Hourly bars not read: %s", e)
        return None
    if h is None or h.empty:
        return None
    c = h["Close"].astype(float).dropna()
    c = c[[ts.date() == day for ts in c.index]]
    return None if c.empty else float(c.iloc[-1])


def _settled(s: pd.Series, meta: dict, end: dt.date) -> pd.Series:
    """The session's settlement for a future read after the evening reopen.

    From 18:00 New York the bar Yahoo dates today is the next trade date's
    live price, and the settlement of the session just closed moves to
    previousClose. The note of 2 December 2026, written at 18:55, gave silver
    +2.74% and gold +1.12% on sessions that settled +3.36% and +1.43%.
    Before the reopen previousClose is still the close of the day before,
    which is how the two cases are told apart.
    """
    when, prev = meta.get("regularMarketTime"), meta.get("previousClose")
    last, day = s.dropna(), pd.Timestamp(end)
    if not when or prev is None or len(last) < 2 or last.index[-1] != day:
        return s
    ts = pd.Timestamp(when, unit="s", tz="UTC").tz_convert("America/New_York")
    if ts.date() != end or ts.hour < 18 or abs(prev / last.iloc[-2] - 1) <= 1e-4:
        return s
    s.loc[day] = float(prev)
    return s


def _contract_closes(code: str, end: dt.date):
    """A delivery month's own daily closes up to `end`, read by its symbol,
    and its chart metadata. The day's close is taken from the metadata while
    the daily bar is still empty, as for every other ticker."""
    import yfinance as yf
    t = yf.Ticker(futures.vendor_symbol(code))
    h = t.history(start=end - dt.timedelta(days=12), end=end + dt.timedelta(days=1),
                  interval="1d", auto_adjust=False, raise_errors=True)
    c = h["Close"].astype(float)
    if c.index.tz is not None:
        c.index = c.index.tz_localize(None)
    c.index = c.index.normalize()
    c = c[~c.index.duplicated(keep="last")]
    meta = t.history_metadata or {}
    price, when, tz = (meta.get("regularMarketPrice"), meta.get("regularMarketTime"),
                       meta.get("exchangeTimezoneName"))
    if price is not None and when and tz:
        day = pd.Timestamp(when, unit="s", tz="UTC").tz_convert(tz).tz_localize(None).normalize()
        if day.date() <= end and pd.isna(c.get(day)):
            c.loc[day] = float(price)
    c = c.sort_index()
    return _settled(c, meta, end).dropna()


def _on_reference(key: str, root: str, s: pd.Series, end: dt.date):
    """The continuous series with its last two closes taken from the
    reference contract (andra/futures.py): the day's close is that
    contract's, and the close before it is the same contract's settlement of
    the previous session. The longer history (averages, 52-week range) stays
    the continuous series. A settlement that differs from what the last
    export published gets a prev_basis (snapshot_time.revisions).

    Returns the series and the contract: {symbol (exchange code), last,
    prev}, or None when the contract could not be read; the series is then
    left as the vendor's continuous one and the cross-check of crude holds
    the note."""
    code = futures.reference(root, end)
    c = None
    for attempt in range(2):        # the vendor drops the odd request
        try:
            c = _contract_closes(code, end)
            if len(c) >= 2:
                break
        except Exception as e:  # noqa: BLE001
            log.warning("%s: reference contract %s not read: %s", key, code, e)
        c = None
        time.sleep(2 if attempt == 0 else 0)
    if c is None:
        return s, None
    day, before = c.index[-1], c.index[-2]
    prev = float(c.iloc[-2])
    s = s[s.index <= day].copy()
    s.loc[day], s.loc[before] = float(c.iloc[-1]), prev
    s = s.sort_index()
    return s, {"symbol": code, "last": float(c.iloc[-1]), "prev": prev}


def _yahoo(instrs: list[Instrument], start: dt.date, end: dt.date) -> pd.DataFrame:
    def one(ins):
        try:
            return ins.key, (*_yahoo_one(ins, start, end), _utc_now())
        except Exception as e:  # noqa: BLE001
            log.warning("Yahoo %s failed: %s", ins.ticker, e)
            return ins.key, (None, None, None, None)

    with ThreadPoolExecutor(max_workers=8) as pool:
        got = dict(pool.map(one, instrs))
        # Yahoo drops the odd request (a 404 or a rate limit) for a ticker
        # that is fine a second later: ask once more for anything empty.
        again = [i for i in instrs if got[i.key][0] is None]
        if again:
            time.sleep(2)
            got.update(pool.map(one, again))
            still = [i.ticker for i in again if got[i.key][0] is None]
            log.info("Yahoo retry: %d of %d recovered.%s", len(again) - len(still),
                     len(again), f" Still empty: {', '.join(still)}" if still else "")
    out = pd.DataFrame({k: g[0] for k, g in got.items()
                        if g[0] is not None and g[0].notna().any()})
    out.attrs["times"] = {k: g[1] for k, g in got.items() if g[1]}
    out.attrs["contracts"] = {k: g[2] for k, g in got.items() if g[2]}
    out.attrs["retrieved"] = {k: g[3] for k, g in got.items() if g[3]}
    return out


def _fred(instrs: list[Instrument], start: dt.date, end: dt.date) -> pd.DataFrame:
    # Stripped: a leading space in the secret once dropped every rate series.
    key = os.getenv("FRED_API_KEY", "").strip()
    if not key:
        log.warning("FRED_API_KEY not set: skipping the Treasury curve block.")
        return pd.DataFrame()
    import time

    from fredapi import Fred
    fred = Fred(api_key=key)
    out, retrieved = {}, {}
    # FRED sometimes answers with an empty or HTML body for a few seconds
    # ("syntax error: line 1, column 0" on every series on 21 Oct 2026).
    # Anything that fails is asked for once more after a pause.
    todo = list(instrs)
    for attempt in (1, 2):
        failed = []
        for i in todo:
            try:
                out[i.key] = fred.get_series(i.ticker, observation_start=start,
                                             observation_end=end)
                retrieved[i.key] = _utc_now()
                sources.capture(i.key, "fred", f"{i.ticker} {start}..{end}",
                                sources.frame_body(out[i.key]), out[i.key],
                                received_at=retrieved[i.key])
            except Exception as e:  # noqa: BLE001
                log.warning("FRED %s failed (attempt %d): %s", i.ticker, attempt, e)
                failed.append(i)
        if not failed or attempt == 2:
            break
        time.sleep(5)
        todo = failed
    df = pd.DataFrame(out)
    df.attrs["retrieved"] = retrieved
    return df


BIS_URL = "https://stats.bis.org/api/v1/data/WS_CBPOL/D.{areas}/all"


def _bis(instrs: list[Instrument], start: dt.date, end: dt.date) -> pd.DataFrame:
    """Central bank policy rates from the BIS (WS_CBPOL), one request for every
    reference area, asked for once more after a pause if it fails."""
    import io
    import urllib.request
    url = (BIS_URL.format(areas="+".join(i.ticker for i in instrs))
           + f"?startPeriod={start.isoformat()}&endPeriod={end.isoformat()}"
           f"&detail=dataonly&format=csv")
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                body = r.read()
            at = _utc_now()
            table = pd.read_csv(io.BytesIO(body))
            break
        except Exception as e:  # noqa: BLE001
            log.warning("BIS policy rates failed (attempt %d): %s", attempt, e)
            if attempt == 2:
                return pd.DataFrame()
            time.sleep(5)
    wide = table.pivot_table(index="TIME_PERIOD", columns="REF_AREA", values="OBS_VALUE")
    wide.index = pd.to_datetime(wide.index)
    keys = {i.ticker: i.key for i in instrs}
    df = wide[[a for a in wide.columns if a in keys]].rename(columns=keys)
    for k in df.columns:
        sources.capture(k, "bis", url, body, df[k], received_at=at)
    df.attrs["retrieved"] = {k: at for k in df.columns}
    return df


MOF_URLS = ("https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/"
            "historical/jgbcme_all.csv",
            "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/"
            "jgbcme.csv")


BDE_MONTHS = {"ENE": "Jan", "FEB": "Feb", "MAR": "Mar", "ABR": "Apr", "MAY": "May",
              "JUN": "Jun", "JUL": "Jul", "AGO": "Aug", "SEP": "Sep", "OCT": "Oct",
              "NOV": "Nov", "DIC": "Dec"}


def _get(url: str) -> str:
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=90) as r:
        body = r.read()
    try:
        return body.decode("utf-8-sig")
    except UnicodeDecodeError:       # the Banco de Espana writes Latin-1
        return body.decode("latin-1")


def _rows(text: str, sep: str, date_re: str, fmt: str, col: int = 1,
          comma_decimal: bool = False) -> pd.Series:
    """Date and value pairs from a provider's CSV, skipping its header and
    note lines; a blank or '.' or '-' value is no print."""
    import re
    out = {}
    for ln in text.splitlines():
        f = [c.strip().strip('"') for c in ln.split(sep)]
        if len(f) <= col or not re.fullmatch(date_re, f[0]):
            continue
        v = f[col].replace(",", ".") if comma_decimal else f[col]
        try:
            out[pd.Timestamp(dt.datetime.strptime(f[0], fmt))] = float(v)
        except ValueError:
            continue
    return pd.Series(out, dtype=float).sort_index()


def _official_one(ticker: str, start: dt.date, end: dt.date, key: str = "") -> pd.Series:
    src, code = ticker.split(":", 1)
    if src == "bbk":      # Deutsche Bundesbank
        flow, key = code.split("/", 1)
        txt = _get(f"https://api.statistiken.bundesbank.de/rest/data/{flow}/{key}"
                   f"?format=csv&startPeriod={start.isoformat()}")
        s = _rows(txt, ";", r"\d{4}-\d{2}-\d{2}", "%Y-%m-%d", comma_decimal=True)
    elif src == "boe":    # Bank of England
        txt = _get("https://www.bankofengland.co.uk/boeapps/database/"
                   "_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom="
                   f"{start.strftime('%d/%b/%Y')}&Dateto=now&SeriesCodes={code}"
                   "&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")
        s = _rows(txt, ",", r"\d{2} \w{3} \d{4}", "%d %b %Y")
    elif src == "mof":    # Ministry of Finance Japan: history, then this month
        txt = "\n".join(_get(u) for u in MOF_URLS)
        head = next(ln for ln in txt.splitlines() if ln.startswith("Date,"))
        s = _rows(txt, ",", r"\d{4}/\d{1,2}/\d{1,2}", "%Y/%m/%d",
                  col=head.split(",").index(code))
    elif src == "bde":    # Banco de Espana, one table's CSV, Spanish months
        table, serie = code.split("/", 1)
        txt = _get("https://www.bde.es/webbe/es/estadisticas/compartido/datos/csv/"
                   f"{table}.csv")
        for es, en in BDE_MONTHS.items():
            txt = txt.replace(f" {es} ", f" {en} ")
        head = next(ln for ln in txt.splitlines() if serie in ln)
        col = [c.strip().strip('"') for c in head.split(",")].index(serie)
        s = _rows(txt, ",", r"\d{2} \w{3} \d{4}", "%d %b %Y", col=col)
    elif src == "boc":    # Bank of Canada Valet
        txt = _get(f"https://www.bankofcanada.ca/valet/observations/{code}/csv"
                   f"?start_date={start.isoformat()}")
        s = _rows(txt, ",", r"\d{4}-\d{2}-\d{2}", "%Y-%m-%d")
    else:
        raise ValueError(f"unknown official source {src!r}")
    s = s[~s.index.duplicated(keep="last")]
    s = s[(s.index >= pd.Timestamp(start)) & (s.index <= pd.Timestamp(end))]
    sources.capture(key or ticker, "official", ticker, txt, s)
    return s


def _official(instrs: list[Instrument], start: dt.date, end: dt.date) -> pd.DataFrame:
    """Sovereign yields from the issuers' own daily publications, each asked
    for once more after a pause if it fails."""
    out, retrieved = {}, {}
    for i in instrs:
        for attempt in (1, 2):
            try:
                s = _official_one(i.ticker, start, end, i.key)
                if not s.empty:
                    out[i.key] = s
                    retrieved[i.key] = _utc_now()
                break
            except Exception as e:  # noqa: BLE001
                log.warning("%s failed (attempt %d): %s", i.ticker, attempt, e)
                if attempt == 1:
                    time.sleep(5)
    df = pd.DataFrame(out)
    df.attrs["retrieved"] = retrieved
    return df


def _bloomberg(instrs: list[Instrument], start, end) -> pd.DataFrame:
    """Extension point. Wire blpapi or Refinitiv here in production.

    Return a DataFrame of dates x key. Until a terminal is connected the note
    prints n/a for these rows rather than estimating a level.
    """
    log.info("No institutional feed configured: %d series skipped.", len(instrs))
    return pd.DataFrame()


# The Treasury posts the day's par yields on its own site that evening; FRED
# carries them the next morning. Read from FRED alone, the note of 2 December
# 2026 gave the curve of 1 December (10-year 5.06%, +13bp) on a day it closed
# at 5.07%, +1bp.
TREASURY_URL = "https://home.treasury.gov/sites/default/files/interest-rates/{}.xml"
TREASURY = {"ust1m": "BC_1MONTH", "ust3m": "BC_3MONTH", "ust6m": "BC_6MONTH",
            "ust1y": "BC_1YEAR", "ust2y": "BC_2YEAR", "ust3y": "BC_3YEAR",
            "ust5y": "BC_5YEAR", "ust7y": "BC_7YEAR", "ust10y": "BC_10YEAR",
            "ust20y": "BC_20YEAR", "ust30y": "BC_30YEAR", "real10y": "TC_10YEAR"}


def _treasury(asof: dt.date) -> dict[str, float]:
    """The session's par and real yields from the Treasury's daily files, to
    two decimals as FRED carries them. Empty until the Treasury has posted."""
    out = {}
    for name, tag in (("yield", "BID_CURVE_DATE"), ("real_yield", "TIPS_CURVE_DATE")):
        body, at, found = _get(TREASURY_URL.format(name)), _utc_now(), {}
        for day in body.split("<G_NEW_DATE>")[1:]:
            m = re.search(rf"<{tag}>([^<]+)<", day)
            if not m or pd.to_datetime(m.group(1), format="%d-%b-%y").date() != asof:
                continue
            for key, col in TREASURY.items():
                v = re.search(rf"<{col}>\s*([\d.]+)\s*<", day)
                if v:
                    out[key] = found[key] = round(float(v.group(1)), 2)
        for key in found or [k for k, c in TREASURY.items()
                             if (c.startswith("TC_")) == (name == "real_yield")]:
            sources.capture(key, "treasury", TREASURY_URL.format(name), body,
                        {asof.isoformat(): found[key]} if key in found else None,
                        received_at=at)
    return out


# Yahoo's daily bar for a currency is at times a bad print: USD/IDR fell
# 2.17% on 2 December 2026 on a day the rupiah barely moved, USD/BRL was 11%
# from its level on 27 October. The ECB's reference rates are fixed at 14:15
# Frankfurt, so a pair moves between the fix and the New York close, but not
# this far: over the two years to December 2026 the majors were within 2.2%
# of the same day's fix on all but a handful of days. The currencies read only
# to put an index in dollars move little and print badly more often, so they
# are held to a tighter band; outside it the index gets no dollar return.
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
FX_GAP, FX_LOCAL_GAP = 4.0, 1.0     # % between Yahoo's close and the ECB fix


def _ecb_fixes() -> pd.DataFrame:
    """Units of each currency per euro, by date."""
    body = _get(ECB_URL)
    sources.capture("ecb_fixes", "ecb", ECB_URL, body)
    days = re.findall(r'<Cube time="([\d-]+)">(.*?)</Cube>\s*(?=<Cube time|</Cube>)',
                      body, flags=re.S)
    df = pd.DataFrame({d: dict(re.findall(r'currency="(\w+)" rate="([\d.]+)"', b))
                       for d, b in days}).T.astype(float)
    df.index = pd.to_datetime(df.index)
    df["EUR"] = 1.0
    return df.sort_index()


def _drop_bad_fx(raw: pd.DataFrame, ecb: pd.DataFrame) -> pd.DataFrame:
    """Blank a currency's latest print when it, or the close before it, sits
    too far from that day's ECB fix: the session change cannot be trusted."""
    local = {i.key for i in FX_LOCAL}
    for ins in FX + FX_MORE + FX_LOCAL:
        base, quote = ins.key[:3].upper(), ins.key[3:].upper()
        if ins.key not in raw.columns or base not in ecb or quote not in ecb:
            continue
        s = raw[ins.key].dropna().tail(2)
        fix = (ecb[quote] / ecb[base]).reindex(s.index)
        gap = ((s / fix - 1) * 100).abs()
        bad = gap[gap > (FX_LOCAL_GAP if ins.key in local else FX_GAP)]
        if bad.empty:
            continue
        log.warning("%s: Yahoo %s against the ECB fix %s on %s, %.2f%% apart. "
                    "Print dropped.", ins.name, s[bad.index[-1]],
                    round(fix[bad.index[-1]], 4), bad.index[-1].date(), bad.iloc[-1])
        raw.loc[list({s.index[-1], *bad.index}), ins.key] = np.nan
    return raw


PROVIDERS = {"yahoo": _yahoo, "fred": _fred, "bis": _bis, "official": _official,
             "bloomberg": _bloomberg}


def load(asof: dt.date | None = None, settle=None) -> MarketFrame:
    """Every series of `asof`. `settle`, when given, is called once the
    whole universe has been read: it waits for the exchange's settlements of
    crude (andra/settlements.wait), after which Brent and WTI are read again.
    Waiting first would cost Asia: at 19:25 New York on 9 December 2026 the
    vendor already had Tokyo and Seoul on the 10th, while Brent was still
    the last trade (90.11) until ICE settled it (89.70) around 19:00."""
    asof = asof or dt.date.today()
    start = asof - dt.timedelta(days=WINDOW_DAYS)

    frames, times, contracts, retrieved = [], {}, {}, {}
    for src, fn in PROVIDERS.items():
        instrs = [i for i in all_instruments() if i.src == src]
        if not instrs:
            continue
        try:
            df = fn(instrs, start, asof)
            if not df.empty:
                frames.append(df)
                times.update(df.attrs.get("times", {}))
                contracts.update(df.attrs.get("contracts", {}))
                retrieved.update(df.attrs.get("retrieved", {}))
        except Exception as e:  # noqa: BLE001
            log.error("Provider %s failed outright: %s", src, e)

    if settle is not None:
        settled = settle()
        crude = [i for i in all_instruments()
                 if i.src == "yahoo" and futures.root_of(i.ticker) in CRUDE_ROOTS]
        df = _yahoo(crude, start, asof)
        _on_settlement(df, settled, asof)
        frames = [f.drop(columns=list(df.columns), errors="ignore") for f in frames] + [df]
        for d, attr in ((times, "times"), (contracts, "contracts"), (retrieved, "retrieved")):
            d.update(df.attrs.get(attr, {}))
    raw = pd.concat(frames, axis=1).sort_index() if frames else pd.DataFrame()
    raw.index = pd.to_datetime(raw.index)
    try:
        for key, v in _treasury(asof).items():
            if key in raw.columns:
                raw.loc[pd.Timestamp(asof), key] = v
                retrieved[key] = _utc_now()
        raw = raw.sort_index()
    except Exception as e:  # noqa: BLE001
        log.warning("Treasury daily files not read: %s", e)
    try:
        raw = _drop_bad_fx(raw, _ecb_fixes())
    except Exception as e:  # noqa: BLE001
        log.warning("ECB reference rates not read: %s", e)
    # Nothing dated after the session reported on. Yahoo hands back the next
    # UTC day's bar for currencies once it has opened, which dated USD/CHF and
    # the Fed's rate 1 December in the 30 November 2026 fact pack.
    raw = raw[raw.index <= pd.Timestamp(asof)]

    # Two views of the same data, and the difference matters.
    #
    # Providers do not publish on the same clock: Yahoo has today's row the
    # moment a market closes, FRED posts the Treasury curve later. Union the
    # indices and every series that has not printed yet leaves a gap.
    #
    # Forward filling closes those gaps, which is what the charts need to draw
    # a continuous line. But a filled gap makes today's value identical to
    # yesterday's, and the change computes as exactly zero. That is how a note
    # ends up stating that the curve did not move when in fact it had not yet
    # been published.
    #
    # So: charts read the filled frame, every change reads the raw one.
    px = raw.ffill(limit=3)

    # The FX analysis's own series are reported by the FX analysis, not in the
    # close note's counts (BIS policy rates always trail by a few days).
    fx_only = fx_only_keys()
    missing = sorted({i.key for i in all_instruments()} - set(raw.columns) - fx_only)
    if missing:
        log.warning("No print for %d series: %s", len(missing), ", ".join(missing[:12]))

    snap = snapshot(raw, times, retrieved, contracts)
    stale = [k for k in _stale(raw, asof) if k not in fx_only]
    if stale:
        log.warning("%d series had no print for %s and are quoted at their last "
                    "close: %s", len(stale), asof, ", ".join(stale[:12]))
    return MarketFrame(px=px, snap=snap, asof=asof, missing=missing, stale=stale,
                       raw=raw)


# The futures whose settlement the run waits for (andra/settlements.py).
CRUDE_ROOTS = ("BZ", "CL")


def _on_settlement(df: pd.DataFrame, settled: dict | None, asof: dt.date) -> None:
    """Brent and WTI on the exchange's settlement once ICE has published it.

    The vendor does not always move its close to the settlement: at 19:07
    New York on 11 December 2026 it still gave the last trade (WTI 76.95,
    Brent 84.49) while ICE had settled the same contracts at 77.20 and 84.77,
    and the cross-check held the note on a change 0.31 points from the
    settlement (limit 0.3). A close within LEVEL_TOL percent of the
    settlement of the same contract is that contract's last trade, and the
    settlement replaces it, with the settlement of the session before as
    prev.

    The settlement is the exchange's own close of that contract, so it
    replaces the vendor's close however far apart they are. On 18 December
    2026 Brent was read 0.51% from the settlement of BZG27 (limit 0.5%), left
    as read, and the cross-check held the note twice."""
    from andra.settlements import LEVEL_TOL
    day = pd.Timestamp(asof)
    for key, c in (df.attrs.get("contracts") or {}).items():
        got = (settled or {}).get(c.get("symbol"))
        s = df[key].dropna() if key in df.columns else pd.Series(dtype=float)
        if not got or len(s) < 2 or s.index[-1] != day:
            continue
        if abs(s.iloc[-1] / got["settle"] - 1) * 100 > LEVEL_TOL:
            log.warning("%s: close %.2f is more than %.1f%% from the settlement of %s "
                        "(%.2f): the settlement is used.", key, s.iloc[-1], LEVEL_TOL,
                        c["symbol"], got["settle"])
        if s.iloc[-1] != got["settle"] or s.iloc[-2] != got["prev"]:
            log.info("%s: on the settlement of %s, %.2f (prev %.2f), in place of "
                     "%.2f (prev %.2f).", key, c["symbol"], got["settle"], got["prev"],
                     s.iloc[-1], s.iloc[-2])
        df.loc[day, key], df.loc[s.index[-2], key] = got["settle"], got["prev"]
        c.update(last=got["settle"], prev=got["prev"])


def _stale(raw: pd.DataFrame, asof: dt.date) -> list[str]:
    """Series whose most recent print predates the session being reported."""
    target = pd.Timestamp(asof)
    out = []
    for key in raw.columns:
        s = raw[key].dropna()
        if not s.empty and s.index[-1].normalize() < target.normalize():
            out.append(key)
    return sorted(out)


def _ret(s: pd.Series, n: int) -> float:
    s = s.dropna()
    return np.nan if len(s) <= n else 100.0 * (s.iloc[-1] / s.iloc[-1 - n] - 1.0)


def snapshot(px: pd.DataFrame, times: dict[str, str] | None = None,
             retrieved: dict[str, str] | None = None,
             contracts: dict[str, dict] | None = None) -> pd.DataFrame:
    """Per-instrument snapshot. `times` maps key -> ISO time of the last
    print, `retrieved` key -> UTC time its source answered, `contracts` key ->
    the delivery month a future is quoted on (symbol, last, prev)."""
    meta = {i.key: i for i in all_instruments()}
    times, retrieved, contracts = times or {}, retrieved or {}, contracts or {}
    rows = []
    for key in px.columns:
        s = px[key].dropna()
        if len(s) < 2:
            continue
        ins = meta[key]
        last, prev = float(s.iloc[-1]), float(s.iloc[-2])
        is_rate = ins.unit == "pct"

        ytd_base = s[s.index.year == s.index[-1].year]
        # Rates take their YTD in basis points below; a rate at zero (the SNB)
        # would divide by zero here.
        ytd_px = (np.nan if ytd_base.empty or is_rate
                  else 100.0 * (last / float(ytd_base.iloc[0]) - 1.0))

        r = s.pct_change().dropna().tail(252)
        z = (r.iloc[-1] - r.mean()) / r.std() if len(r) > 30 and r.std() else np.nan

        rows.append({
            "key": key, "name": ins.name, "ticker": ins.ticker,
            "dec": ins.dec, "unit": ins.unit, "summary": ins.summary,
            "last": last, "prev": prev,
            # Rates move in basis points, never in percent.
            "chg": (last - prev) * 100 if is_rate else 100.0 * (last / prev - 1.0),
            "w1": (s.iloc[-1] - s.iloc[-6]) * 100 if is_rate and len(s) > 6 else _ret(s, 5),
            "m1": (s.iloc[-1] - s.iloc[-22]) * 100 if is_rate and len(s) > 22 else _ret(s, 21),
            "m3": (s.iloc[-1] - s.iloc[-64]) * 100 if is_rate and len(s) > 64 else _ret(s, 63),
            "ytd": (last - float(ytd_base.iloc[0])) * 100 if is_rate and not ytd_base.empty else ytd_px,
            "z": z,
            "high52": float(s.tail(252).max()), "low52": float(s.tail(252).min()),
            # The instrument's own last print, never the run's date.
            "date": s.index[-1].date().isoformat(),
            "prev_as_of": s.index[-2].date().isoformat(),
            "time": times.get(key),
            "retrieved_at": retrieved.get(key),
            "contract": (contracts.get(key) or {}).get("symbol"),
            "contract_last": (contracts.get(key) or {}).get("last"),
            "contract_prev": (contracts.get(key) or {}).get("prev"),
            "prev_source": (contracts.get(key) or {}).get("prev_source"),
        })
    return pd.DataFrame(rows).set_index("key") if rows else pd.DataFrame()
