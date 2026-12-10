# Andra Markets — daily market close agent

Builds an institutional close note every session, twenty minutes after the New
York bell, and emails it ready to publish.

Per run:

| File | Use |
|---|---|
| `AndraMarkets_Close_YYYYMMDD.pdf` | A4 research note, 8 pages, global coverage |
| `AndraMarkets_LinkedIn_YYYYMMDD.pdf` | 8-page carousel, upload as a LinkedIn **Document** post |
| `tiktok_YYYYMMDD/*.png` | 7 stills at 1080×1920, upload as a TikTok **photo** post |
| `linkedin_caption_YYYYMMDD.txt` | Caption, ready to paste |
| `tiktok_caption_YYYYMMDD.txt` | Caption plus voiceover script |
| `facts_YYYYMMDD.json` | Verified fact pack. Traceability and archive |
| `manifest_YYYYMMDD.json` | Edition, figure check result and rejected figures, writing mode, tokens, model and run time |
| `AndraMarkets_FX_YYYYMMDD.pdf` | FX analysis, A4, 800 to 1,200 words: dollar, G10 majors, EM pairs, rate differentials, levels |
| `fx_YYYYMMDD.json` | The FX analysis for the site's FX section: note sections plus its verified FX fact pack |

---

## 1 · Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env          # fill in
python run_daily.py --demo --no-mail
```

**Fonts.** The note is set in Inter, falling back to Helvetica Neue and then to
TeX Gyre Heros. On Linux: `sudo apt install fonts-texgyre fonts-liberation2`.
For the intended result, install Inter from rsms.me/inter and it will be picked
up automatically.

**Email.** With Gmail you need an app password. The account password will not
authenticate over SMTP.

---

## 2 · Schedule

```bash
mkdir -p logs && crontab deploy/crontab.txt
```

Also included: `deploy/Dockerfile` and `.github/workflows/daily-close.yml`,
which runs on its own every weekday at 20:30 and 21:30 UTC (4:30 pm ET in
summer and in winter). Actions schedules in UTC, so both DST windows are
declared. A scheduled run reports only the session that closed that day in
New York, so the firing that lands before the close (20:30 UTC in winter)
stops without reporting yesterday's session, and the one after the note
went out stops on the dedup marker. A manual run can still catch up a missed
session. Run workflow
still works by hand; tick resend to send a session again.

**Publishing on the site.** When a real run builds a note, its last archive
step starts the site's Publish close notes workflow, so the note goes live
within minutes. It needs the repository secret `SITE_DISPATCH_TOKEN`: a
fine-grained personal access token with access to
`Pabloballesteros1412/andramarkets-site` only and the repository permission
Actions: Read and write. Without it the site still picks the note up on its
own half-hourly check.

**Monitoring.** The Run monitoring workflow opens an issue titled
"Missed close note: <date>" when a scheduled run fails (with the failed step
and the end of its log), and at 22:45 UTC on any NYSE trading day whose note
is not in the archive by then. One issue per date; it is closed on its own if
the note comes out after all. No email. `python monitor.py check --date
YYYY-MM-DD --dry-run` prints what it would post.

**Cost and timing.** Each manifest records the model's input and output
tokens across every call of the note (failed attempts included), the time
spent waiting on the model, and the run's wall time. On Fridays the monitor
compares the week's runs with the median of the four weeks before and adds a
short summary to the monitoring issue when anything is over twice its median.

**Weekly review.** The Weekly review workflow runs on Friday at 23:13 UTC,
after both daily firings, and can be run by hand for any week. It reads the
week's archived daily fact packs (no new market data), works out which
session each archived run was really for, and computes each instrument's
move from the previous week's last close to this week's. It adds the week's
macro releases, earnings and next week's events from the site's economic
calendar when the calendar can be read. The review is written under the same
figure check as the daily note and printed as `AndraMarkets_Weekly_*.pdf`
plus a LinkedIn carousel. `python weekly_run.py --week-ending 2026-10-16
--no-mail` builds one locally (`GH_TOKEN` to fetch the archive, or `--from` a
folder of facts files).

---

## 3 · Layout

```
run_daily.py          orchestration and market calendar
andra/
  universe.py         what is covered, one block per asset class
  data.py             ingestion, swappable provider, quality control
  analytics.py        risk score, breadth, curve, dispersion, correlation
  narrative.py        writing with Claude plus the figure audit
  fx.py               FX analysis: FX fact pack, writer, site export
  fx_render.py        FX analysis note
  weekly.py           weekly review: archive, sessions, weekly facts, writer
  weekly_render.py    weekly note and carousel
  charts.py           eleven exhibits on the house palette
  render.py           HTML/CSS to PDF and PNG via Chromium
  social.py           captions, Unicode emphasis, pre-flight checks
  mailer.py           SMTP delivery
verifiers/            the gate before anything is published (see below)
  freshness.py        A: every figure dated, nothing from another day as today's move
  crosscheck.py       B: key series against their ETFs, WTI against Brent, yields against ETFs
  consistency.py      C: one moving average per instrument, stored precision
  claims.py           D: every sentence of the note against the fact pack
templates/
  styles.css          design system
  report.html.j2      A4 note
  linkedin.html.j2    1200×1500 carousel
  tiktok.html.j2      1080×1920 stills
```

### The figure guardrail

An automated bulletin becomes a publishable note when it stops inventing
numbers. Three passes enforce it:

1. **Write.** The model receives only the fact pack from
   `analytics.fact_pack()`. It does not browse, recall or estimate.
2. **Audit.** Every figure in the returned text is extracted and matched
   against the permitted set with a rounding tolerance. One unsupported figure
   fails the pass.
3. **Rewrite.** The text goes back with the offending figures flagged. On a
   second failure the note ships with a warning in the email subject and a
   control note in the disclaimer.

If the API is unreachable, `write_without_model()` publishes tables and
exhibits with no prose. Short and correct beats fluent and unchecked.

### FX analysis

Every run also writes a daily FX note: the dollar index, the G10 majors
(EUR, JPY, GBP, CHF, CAD, AUD, NZD against the dollar) and the main EM pairs
(CNY, MXN, BRL, INR, KRW, ZAR, TRY), each with its daily, weekly and monthly
move, the levels that matter (1-month and 52-week range, 50- and 200-day
averages) and its central bank's rate against the Fed's. It goes through the
same figure check as the close note, must be 800 to 1,200 words and is
checked for trade language; a draft that fails goes back to the model with
the reason. Its facts are saved in `facts_*.json` under `fx_analysis`, and
the note with its facts in `fx_*.json`, which is archived with the PDF.

Policy rates come from official machine-readable sources, with no manual
step: the Fed and the ECB from FRED, every other bank from the BIS central
bank policy rates dataset (`WS_CBPOL`, read in `data.py` like any other
provider). Each rate is stored with its source, its series and the date of
its latest observation, which the note prints: BIS trails by a few days.
The last decision is read from the series itself.

A manual run of the daily workflow with **check** ticked builds every file
from live data with the model but sends no email and commits or archives
nothing; its artifact is `andramarkets-check-<run id>`.

### Voice

`narrative.py` carries an explicit blocklist: no em dashes, no "not just X but
Y", no three-item lists used for rhythm, no participle tails
("underscoring", "highlighting"), no significance padding ("pivotal",
"crucial", "testament", "landscape"), no tabloid verbs ("plunge", "soar"). The
pre-flight check in `social.py` flags any that slip through and prints them in
the email.

### Providers

| Source | Covers | Cost |
|---|---|---|
| Yahoo | global equities, FX, commodities, volatility, digital | free |
| FRED | Treasury curve, breakevens, real yields, Fed and ECB rates | free, needs a key |
| BIS | central bank policy rates for the FX analysis | free |
| `bloomberg` stub | global sovereigns, CDX, iTraxx | terminal |

`data.py` exposes one contract (`MarketFrame`), so wiring blpapi or Refinitiv
touches `_bloomberg` and the `src` field only. Nothing downstream sees a vendor
symbol. Until a terminal is connected, global sovereigns and cash credit
spreads print as n/a or as listed-vehicle proxies, with the caveat printed in
the note itself. Nothing is estimated.

---

## 4 · Design

No blue anywhere. Colour is reserved for data.

| Token | Hex | Use |
|---|---|---|
| Ink | `#0E0E0E` | headlines, rules, wordmark |
| Text | `#2B2B2B` | body |
| Muted | `#767676` | labels, secondary |
| Rule | `#D2D2D2` | hairlines |
| Panel | `#F5F5F5` | callouts |
| Gain | `#12684A` | positive data only |
| Loss | `#9C2A22` | negative data only |

Grotesque sans throughout, tabular figures, half-point rules, a millimetre
grid, no rounded corners. No justified text, no drop caps, no running prose
columns. Multi-series charts run on a greyscale ramp anchored by black rather
than a rainbow.

---

## 5 · Publishing

The email opens with the LinkedIn caption in plain text, then the TikTok
caption and script, then pre-flight: character count, what is visible before
the "see more" fold, hashtag count, figure-check result, style flags, risk
score, missing series.

- **LinkedIn:** Create post → Document → upload the carousel → paste the caption.
- **TikTok:** Upload → Photo → add the PNGs in order → paste the caption. The
  voiceover script is there if you record over the slides.

---

## 6 · Extensions

- **Economic calendar.** `run_daily.py` reads `calendar.json` if present. Wire
  Trading Economics or Econoday and section 13 fills itself.
- **Direct posting.** Both platforms have APIs. Left out on purpose: read the
  note before it goes out under the house name.
- **History.** Every run's report PDF, `facts_*.json`, `note_*.json` and
  `series_*.json` are kept for good as a release in this private repo, tagged
  `archive-YYYY-MM-DD`, one asset per file per run (`<file>_r<run id>`).
  `archive.py` does it after each run; the Archive backfill workflow copies
  every artifact that has not expired yet (artifacts last 90 days). After a
  few months you can feed prior sessions to the writer for narrative
  continuity.
- **Full index breadth.** The watchlist is 26 mega caps today. Expanding to the
  full S&P 500 improves breadth and dispersion at the cost of download time.

---

## 7 · Caveats

- The note is informational and carries a disclaimer. Publishing anything that
  looks like investment advice under a brand has regulatory implications that
  vary by jurisdiction. Worth checking before scaling.
- Yahoo offers no SLA and occasionally returns incomplete series. Quality
  control catches it and prints the count in the methodology section, but check
  the n/a count in the email.
- The figure audit guarantees the numbers are traceable, and the verifiers
  check the claims they can resolve (direction, streaks, rankings, spreads,
  dates, calendar). Neither guarantees the interpretation is right. Read the
  note before you post it.

## Verification

Every run passes four verifiers before anything is composed, sent or
published. A, B and C run on the fact pack before the model is called; D runs
on the note, and a sentence that contradicts the pack is sent back to the
model with the exact error, up to two times, for the affected sections only.

The note is held (no PDF, no email, no site, exit code 2) when A, B or C fail
on a key series (S&P 500, Nasdaq 100, Dow, Russell 2000, VIX, WTI, Brent,
gold, dollar index, EUR/USD, USD/JPY, Treasury 2 and 10 year) or when a claim
still fails after the two rewrites. A held run writes
`out/verification_report.json` (each failure with its section, sentence, what
the pack says and what was found), keeps the drafts under `out/held/`, and
sends an alert email. `.last_published` is not written, so the day's later
run can still publish.

A series the cross-check marks suspect can be released after a person has
looked at it: Actions > Daily market close > Run workflow, with its key in
`accept` (for example `brent`). The second source is the ETF that tracks each
series (SPY, QQQ, DIA, IWM, UUP, USO, BNO, GLD), compared on the session
change; it needs no key. Currencies, the VIX and yields have no ETF that
follows them day by day and are not covered. When it cannot be read the
manifest says `unavailable` and the checks that need no second source still
run.

Every manifest carries a `verification` block: the result of each verifier
(passed, failed, suspect, unavailable), the number of rewrites and the
seconds it added.

### What the fact pack says about itself

`facts_YYYYMMDD.json` is meant to be audited without the code. Fields are
only ever added to it, never renamed or removed, except where the client's
review asked for it: on 8 December 2026 the root lists `series_off_session`,
`series_not_yet_published`, `series_without_print`, `series_pending`,
`series_late` and `off_session_reasons`, each region's `closed`, the
calendar's `prior` and `spx_correlation_window.sessions` were replaced by
the fields below.

- **Precision.** Every figure is computed from unrounded values and rounded
  once, for display: prices to 2 decimals, currency pairs (and XRP) to 4,
  percentages to 2, basis points to 1. `calc` holds the unrounded value of
  every computed figure at the same path, with rows by key or name
  (`calc.us_equity.spx.chg`, `calc.curve.2s10s.bp`). The consistency check
  fails when a displayed figure is not its `calc` value rounded by the rule.
  The model never sees `calc`.
- **Dates.** Every derived figure carries `as_of` and, where it has them, the
  `inputs` it was computed from with their own dates: `technicals` (plus
  `window`, the first and last date of each moving average and of the 52-week
  range), `usd_returns`, `factor_spreads`, each region of `global_equities`
  (`constituents`, with which indices were counted), `spx_correlation_window`
  and the pairs of `fx_analysis`.
- **Timestamps.** `retrieved_at` on each row is the UTC time its source
  answered; `export_at` at the root the UTC time the file was written.
  `time` stays the exchange's own timestamp of the print.
- **Two statuses.** `market_status` says whether the row's market held a
  session on the date reported on (`open`, `holiday`, `closed`); `data_status`
  whether the session's figure is there (`available`, `pending`, `late`,
  `missing`). `off_session` is true only when the market held no session; a
  figure its source publishes later is `pending`, never off session.
  `series_status` at the root is the one list: every series with both
  statuses. Each region of `global_equities` lists the indices it leaves out
  in `excluded`, each with its `reason` (`holiday` or `closed`: the market
  did not trade; `pending`, `late`, `missing`: it traded and its close was
  not there). An NZX 50 a day late is `late`, never closed.
- **Correlations.** `spx_correlation_window` gives `lookback_sessions` (60
  NYSE sessions of the S&P 500, never 60 calendar days), `start`, `end`,
  `return_definition` (close to close, %) and `alignment` (only days both
  markets traded, never filled), and for each index `first_obs`, `last_obs`,
  `n_prices`, `n_returns` and `effective_pairs`.
- **24-hour markets.** Currencies and digital assets have no close: each is
  taken at 16:00 New York (`snapshot_at`, `andra/snapshot_time.py`). `prev`
  is the same time on the session before, read from that day's export in
  `data/history/`, so it is the figure published then. Every row has
  `prev_as_of`; where `prev` is not what the last export published for that
  day, `prev_basis` says why (`fixing change`, `rebuilt`, `revision`).
  `verifiers/continuity.py` lists every difference between two consecutive
  exports.
- **Curve.** `curve.move_type` is "parallel rise/decline" only when every
  tenor moved the same way and within 2bp of each other; otherwise it says
  how ("broad decline, smaller at the long end", "belly higher, ends
  unchanged").
- **Calendar figures.** Each event has `release_date` and, for a macro
  release, `reference_period`; `prior_period` is the figure of the period
  before (the site's Previous), `previous_estimate` the earlier estimate of
  the same period, with `previous_estimate_release` (its date and event).
- **History and sources.** A sent note writes `data/history/YYYY-MM-DD.json`
  (each series' published `last`, `as_of`, `snapshot_at`, and the day's
  labels); every run writes `data/raw/YYYY-MM-DD/sources.jsonl`, one line per
  series and response: the request (never a key), `received_at`, the SHA-256
  and size of the response and its last observations. The workflow commits
  both back. "Turned", "flipped" and "moved into" are checked against the
  labels of the last export (`previous_labels`): unchanged, the note fails.
- **Methodology.** `methodology` at the root gives the rounding rule, the
  moving averages (window, closes used, session's close included), the
  futures contract and roll rule, the regional averages (simple mean, with
  constituents), the spreads (100 x (UST - local)) and the status values.
- **Futures.** Every future is quoted on the exchange's reference contract,
  worked out from the exchange's own rules (`andra/futures.py`): Brent, the
  month whose last trading day (last UK business day of the second month
  before delivery) has not passed; WTI, three business days before the 25th
  of the month before delivery; natural gas, three business days before
  delivery; metals, grains and softs, the first month of the active cycle
  whose delivery has not started. The row carries `contract` (exchange code,
  e.g. `BZG27`) and `contract_month`. The previous close is the same
  contract's settlement of the previous session. On 1, 2 and 3 December 2026
  Brent went out on the March contract.
- **Crude cross-check.** WTI and Brent against the exchange's own settlement
  of the same contract, read from ICE's public product pages (ICE Brent and
  ICE WTI, which settles on the NYMEX price; `andra/settlements.py`). No key
  is needed. ICE adds the session's settlement some hours after the close
  (on 9 December 2026 between 18:22 and 19:02 New York; until then the
  vendor's Brent close is the last trade, 90.11 against a settlement of
  89.70), so a live run reads the market data at the usual time, then asks
  ICE every 10 minutes until both reference contracts have settled, or until
  20:00 New York at the latest, and reads Brent and WTI again. Only crude
  waits: by 19:25 New York the vendor already has Tokyo and Seoul on the
  next session. The note therefore goes out around 19:00 to 19:30 New York.
  More than 0.5% on the close
  or 0.3 points on the change holds the note and sends the alert email; so
  does a settlement that cannot be read. The fund (USO, BNO) stays as a third
  control.
- **No vendors.** Nothing published or sent names a data vendor, a vendor's
  series code or a vendor ticker (`tests/test_no_vendors.py`).
- **Extremes.** An instrument is in `extremes` only when its close of the
  session equals its 52-week high or low (`last == high52`, unrounded, both
  on the row). `technicals` quotes the same close as the row.
- **Calendar.** Each event carries `timezone` (America/New_York), `time_utc`,
  `official_source` and `verified`. US and euro area releases are checked
  against the body's own schedule (BEA, Federal Reserve, BLS, Eurostat, ECB):
  a wrong date or time is corrected (`corrected_from`), an event the schedule
  does not have is removed and listed in `calendar_removed`, and an event
  whose schedule could not be read, or of any other body, stays as
  `"unchecked"`. The manifest's `calendar` block counts them.
- **Fact and reading.** The note marks a cause, a support or resistance, a
  rotation or a change of regime as the desk's reading ("we read this as",
  "in our reading", "we see"). A sentence that states one as fact is sent
  back with the other claim failures; if it is still there after the two
  rewrites the note is held like any other claim failure. Headlines are not
  checked.
- **Claims added on 4 December 2026.** Universals ("every", "all", "across
  the board", "uniformly") against every member of the group; "parallel"
  against the shift of every tenor; "narrow" or "mega-cap-led" against the
  equal-weight S&P 500; "in X's favor" against the factor spread; "cut" or
  "hiked" against the bank's moves; "52-week low for USD/XXX" against the
  pair; "best across any region" against every region; and no auction,
  speech or earnings that is not in the calendar. The sentences that went
  out on 1 and 3 December are tests (`tests/test_claims_real.py`).
- **Feedback of 9 December 2026** (on the 7 December export; tests in
  `tests/test_feedback_dec9.py`). Correlation windows, previous values and
  status lists are as in the client review above (`tests/test_feedback_dec8.py`).
  On top of it:
  - China's NBS publishes at 09:30 Beijing, and its events get that time
    (`verified: "time_rule"`, `corrected_from`).
  - Every row has `time_basis`: `observed` (the source's own time, or the
    24-hour snapshot's) or `date_only` (the source gives only the date).
  - Claims: positioning or flows only as one possible explanation, and a
    "usual" relationship only with `cross_asset_correlation_60d` (Bitcoin vs
    S&P 500, Gold vs Dollar index, over the anchor's last 60 sessions).
