#!/usr/bin/env python3
"""Andra Markets close agent.

    python run_daily.py                live data, builds and emails
    python run_daily.py --no-mail      builds only
    python run_daily.py --demo         synthetic fixture, no API calls
    python run_daily.py --date 2026-08-19   a past session, checked against NYSE
    python run_daily.py --force        send again even if the session was sent
    python run_daily.py --replay DIR   an archived run again, no model or email
                                       (replay.py fetches the files and calls this)

Scheduling: two crons cover the summer and winter UTC offset for the 4:00 pm
ET close. Both may fire close together, and GitHub's free scheduler can also
delay a run by hours. Neither should ever produce two emails or a report
mislabelled with the wrong date, so this file makes both mistakes structurally
impossible instead of relying on hitting an exact time of day:

  1. SESSION   The date reported on is worked out from the current New York
               time, not copied from it: the last NYSE session that closed at
               least fifteen minutes ago (andra/session.py). Before 4:15 pm
               ET, on a weekend or on a holiday, that is the previous
               session. A --date that is not a finished session stops the
               run, so no note is ever dated in the future or on a day NYSE
               did not trade.
  2. DEDUP     A marker file records the last session actually emailed. Any
               run for a session already marked exits without doing anything,
               so a second cron firing minutes later, or a wildly delayed one
               firing the next morning, cannot send a duplicate.

The marker is committed back to the repository by the workflow after a
successful run, so it survives between the fresh checkouts each run starts
from.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

import verifiers
from andra import render
from andra.analytics import fact_pack
from andra.session import (SessionError, check_requested, last_completed,
                           last_completed_weekday, todays_session)

logging.basicConfig(level=logging.INFO, datefmt="%H:%M:%S",
                    format="%(asctime)s  %(levelname)-7s %(name)s | %(message)s")
log = logging.getLogger("andra")

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"


def _edition() -> int:
    f = ROOT / ".edition"
    n = int(f.read_text()) + 1 if f.exists() else 1
    f.write_text(str(n))
    return n


def _ny_now() -> dt.datetime:
    """Current time in New York, where the session Andra reports on closes."""
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/New_York"))
    except Exception:  # noqa: BLE001
        # Fallback if tz data is unavailable: assume the runner is on UTC and
        # subtract a fixed offset. Coarse, but keeps the date on the US side.
        return dt.datetime.utcnow() - dt.timedelta(hours=5)


def _marker() -> Path:
    return ROOT / ".last_published"


def _already_published(date: dt.date) -> bool:
    f = _marker()
    return f.exists() and f.read_text().strip() == date.isoformat()


def _mark_published(date: dt.date) -> None:
    _marker().write_text(date.isoformat())


def _stamp_export(facts: dict) -> dict:
    """export_at: the UTC time the fact pack is written to disk."""
    facts["export_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return facts


def _hold(out_dir: Path, date: dt.date, facts: dict, content: dict | None,
          report: dict, mail: bool) -> int:
    """The verifiers stopped the note: nothing is composed, sent or published.
    The report goes to out/verification_report.json and the drafts to
    out/held/, which neither archive.py nor the site's importer reads. No
    marker and no edition number, so a later run can still publish the day."""
    stamp = date.strftime("%Y%m%d")
    held = out_dir / "held"
    held.mkdir(parents=True, exist_ok=True)
    (held / f"facts_{stamp}.json").write_text(
        json.dumps(_stamp_export(facts), ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    if content is not None:
        (held / f"note_{stamp}.json").write_text(
            json.dumps(content, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    file = out_dir / "verification_report.json"
    file.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str),
                    encoding="utf-8")
    lines = [f"- [{f['verifier']}/{f['check']}] {f['message']}"
             for f in report["failures"] if f["severity"] != "info"]
    log.error("NOT PUBLISHED: %s", report["reason"])
    for line in lines[:40]:
        log.error("  %s", line)
    if mail:
        try:
            from andra.mailer import send_alert
            send_alert(date.isoformat(), report["reason"], lines[:40], str(file))
            log.info("Alert sent to %s", os.environ["MAIL_TO"])
        except Exception:  # noqa: BLE001
            log.exception("The alert email could not be sent.")
    return 2


def main(argv: list[str] | None = None) -> int:
    started = time.monotonic()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--no-mail", action="store_true")
    ap.add_argument("--force", action="store_true",
                    default=os.getenv("ANDRA_RESEND", "").lower() == "true",
                    help="send even if this session was already sent "
                         "(also set by ANDRA_RESEND=true)")
    # Kept so the crontab's 1:20 pm ET line still parses. Half days need no
    # flag: the session cut-off follows each day's actual close.
    ap.add_argument("--half-day", action="store_true", dest="half")
    # Scheduled runs report today's close or nothing. Set on its own for the
    # Actions schedule; the crontab can pass it.
    ap.add_argument("--today-only", action="store_true", dest="today_only",
                    default=os.getenv("GITHUB_EVENT_NAME") == "schedule")
    # Replay: an archived run's facts and note go through every step again.
    # Like demo: no model call, no email, no marker, no edition number.
    ap.add_argument("--replay", metavar="DIR")
    ap.add_argument("--replay-data", choices=("archive", "live", "history"), default="archive")
    ap.add_argument("--out", help="output folder (default out/)")
    args = ap.parse_args(argv)
    out_dir = Path(args.out) if args.out else OUT
    replay = None
    if args.replay:
        import replay as replay_mod
        replay = replay_mod.load_folder(Path(args.replay))

    ny = _ny_now()

    # The date is never today's date by default, and never one NYSE did not
    # trade on, whatever flags are given.
    try:
        if replay:
            date = dt.date.fromisoformat(replay["facts"]["date"])
        elif args.date:
            date = dt.date.fromisoformat(args.date)
            if not args.demo:
                check_requested(date, ny)
        elif args.demo:
            try:
                date = last_completed(ny)
            except SessionError:
                date = last_completed_weekday(ny)
        elif args.today_only:
            date = todays_session(ny)
            if date is None:
                log.info("No NYSE session has closed today yet (New York time "
                         "%s). Scheduled run: nothing to report.",
                         ny.strftime("%Y-%m-%d %H:%M"))
                return 0
        else:
            date = last_completed(ny)
    except SessionError as e:
        log.error("Not publishing: %s", e)
        return 1
    log.info("Reporting on the %s session (New York time %s).",
             date, ny.strftime("%Y-%m-%d %H:%M"))

    # Forced and demo runs skip only the dedup gate, and are never recorded
    # in the marker, so they can never suppress a later scheduled run.
    if not (args.force or args.demo or replay) and _already_published(date):
        log.info("Already published the %s session. Skipping to avoid "
                 "sending a second email for the same close.", date)
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)

    # 1 · Data
    settled = None
    if replay and args.replay_data == "archive":
        mf = replay_mod.archived_frame(replay["facts"])
        log.info("Replay: market data rebuilt from the archived fact pack.")
    elif args.demo:
        from demo_fixture import synthetic_frame
        mf = synthetic_frame(date)
        log.info("Demo mode: synthetic data, no external calls.")
    else:
        # Brent and WTI go out on the session's settlement: once the rest
        # has been read, wait until ICE has published it, then read crude
        # again (andra/settlements.py, data.load).
        def settle():
            nonlocal settled
            from andra import settlements
            t_s = time.monotonic()
            settled = settlements.wait(date)
            log.info("Exchange settlements: %s in %.1f s.",
                     "read" if settled else "NOT READ", time.monotonic() - t_s)
            return settled
        from andra.data import load
        mf = load(date, settle=None if replay else settle)
        if replay and args.replay_data == "history":
            mf = replay_mod.pin_to_archive(mf, replay["facts"])
        elif not replay:
            # Currencies and digital assets at one time, 16:00 New York, with
            # prev from the last export (data/history/).
            from andra import history, snapshot_time
            try:
                before = history.previous(date)
                fixed = snapshot_time.fix(mf, before)
                log.info("24-hour markets at %s New York: %d series.",
                         snapshot_time.SNAPSHOT.strftime("%H:%M"), len(fixed))
                for k, why in snapshot_time.revisions(mf, before).items():
                    log.warning("%s: %s", k, why)
            except Exception:  # noqa: BLE001
                log.exception("24-hour snapshot failed: quoted as read.")
        # What each source answered and when (data/raw/YYYY-MM-DD/).
        from andra import raw
        log.info("Source responses recorded in %s.", raw.write(date))
    log.info("Snapshot ready: %d series, %d with no print.", len(mf.snap), len(mf.missing))

    # 2 · Writing
    facts = fact_pack(mf)
    # The next session's calendar goes into the facts before the writer sees
    # them, so its catalysts can cite a prior figure. A replay keeps the
    # archived one, and only a live run reads the site.
    cal_counts = None
    if replay:
        calendar = replay["facts"].get("calendar", [])
    else:
        calendar = _calendar(date, live=not args.demo)
    # Each event against the releasing body's own schedule (live runs), and
    # its time zone and UTC time on every run.
    from andra import official_calendar
    if not (args.demo or replay) and calendar:
        try:
            calendar, dropped, cal_counts = official_calendar.validate(
                calendar, date, _next_session(date))
            if dropped:
                facts["calendar_removed"] = dropped
            log.info("Calendar check: %s", cal_counts)
        except Exception:  # noqa: BLE001
            log.exception("Calendar check failed. Events go out unchecked.")
    calendar = [official_calendar.annotate(e) if isinstance(e, dict) else e
                for e in calendar]
    # Each event's weekday, worked out from its date, so the writer never
    # has to recall one.
    for e in calendar:
        if isinstance(e, dict) and e.get("date") and "weekday" not in e:
            e["weekday"] = dt.date.fromisoformat(e["date"]).strftime("%A")
    facts["calendar"] = calendar
    # The last export's labels, for "turned", "flipped", "moved into"
    # (verifiers.claims.state_change). A replay keeps the archived ones.
    if replay:
        if replay["facts"].get("previous_labels"):
            facts["previous_labels"] = replay["facts"]["previous_labels"]
    elif not args.demo:
        from andra import history
        before = history.previous(date)
        if before:
            facts["previous_labels"] = {"date": before["date"], "labels": before["labels"]}

    # 1b. Verification of the fact pack: freshness, cross-check, consistency.
    # A failure on a key series holds the note here, before the model is
    # paid for. Demo and replay runs are checked and reported, never held,
    # and do not read the second source.
    live = not (args.demo or replay)
    v0 = time.monotonic()
    second = None
    if live:
        from verifiers.crosscheck import fetch_second_source
        second = fetch_second_source(date)
        log.info("Second source: %d of the key series read.", len(second))
    checked = verifiers.verify_facts(facts, second, dt.datetime.now(dt.timezone.utc),
                                     settled)
    v_seconds = time.monotonic() - v0
    log.info("Fact verification: %s (%d finding(s)).", checked["status"],
             len(checked["failures"]))
    stop = verifiers.blocking(checked["failures"])
    if stop and live:
        reason = (f"{len(stop)} failure(s) on key series before writing: "
                  + ", ".join(sorted({f.series for f in stop})))
        return _hold(out_dir, date, facts, None, verifiers.build_report(
            date.isoformat(), checked, [], 0, True, reason, v_seconds),
            mail=not args.no_mail)
    mode = "model"
    usage = None
    carried = []
    if replay and args.replay_data == "archive":
        carried = replay_mod.carry_over(facts, replay["facts"])
    if replay:
        note, mode = replay_mod.archived_note(replay, facts)
    elif args.demo:
        from demo_fixture import demo_note
        note = demo_note()
    else:
        from andra.narrative import write, write_without_model
        try:
            note = write(facts)
        except Exception as e:  # noqa: BLE001
            # Log the full traceback. A one-line message is not enough to
            # diagnose a writer failure from a CI log.
            log.exception("Writer unavailable. Publishing in quantitative mode.")
            note = write_without_model(facts)
            mode = "quantitative"
            usage = getattr(e, "usage", None)
        else:
            filled = sum(1 for v in note.content.values() if v)
            log.info("Note written: %d of %d sections filled.",
                     filled, len(note.content))
    if usage is None:
        usage = note.usage
    log.info("Model: %d call(s), %d input and %d output tokens, %.1f s.",
             usage["calls"], usage["input_tokens"], usage["output_tokens"],
             usage["model_seconds"])
    log.info("Figure check: %s (%d attempts)",
             "passed" if note.audit_ok else f"FAILED {note.unsupported}", note.attempts)

    # 2a. Verification of the note's claims. Up to two rewrites of the
    # sections that failed, each with the exact list of what was wrong.
    # A warning (a cause or a regime stated as fact) is rewritten like any
    # other finding; if one is still there after the two rewrites the note
    # goes out and the manifest and the email list it.
    v0 = time.monotonic()
    found = verifiers.verify_note(note.content, facts)
    retries = 0
    rounds = [[f.as_dict() for f in found]]     # what each pass found
    while found and retries < 2 and live and mode == "model":
        claim_failures = found
        retries += 1
        log.warning("Claim check: %d failure(s), rewrite %d of 2: %s", len(claim_failures),
                    retries, "; ".join(f"[{f.section}] {f.message}" for f in claim_failures[:12]))
        try:
            from andra.narrative import rewrite_sections
            note = rewrite_sections(facts, note, claim_failures)
        except Exception:  # noqa: BLE001
            log.exception("Rewrite %d failed.", retries)
        found = verifiers.verify_note(note.content, facts)
        rounds.append([f.as_dict() for f in found])
    # A sentence still failing after the rewrites is taken out of the note
    # rather than holding all of it (verifiers.drop_sentences).
    dropped = []
    for _ in range(3):
        left = [f for f in found if f.severity != "warn"]
        if not left:
            break
        content, gone = verifiers.drop_sentences(note.content, left)
        if not gone:
            break
        note.content = content
        dropped += gone
        found = verifiers.verify_note(note.content, facts)
    if dropped:
        log.warning("Claim check: %d sentence(s) taken out of the note: %s", len(dropped),
                    "; ".join(f"[{d['section']}] {d['sentence']}" for d in dropped))
    claim_failures = [f for f in found if f.severity != "warn"]
    warnings = [f for f in found if f.severity == "warn"]
    v_seconds += time.monotonic() - v0
    if warnings:
        log.warning("Claim check: %d sentence(s) state a reading as fact: %s", len(warnings),
                    "; ".join(f"[{f.section}] {f.sentence}" for f in warnings[:12]))
    log.info("Claim check: %s (%d rewrite(s)).",
             "passed" if not claim_failures else f"FAILED, {len(claim_failures)} left", retries)

    # 2b. FX analysis. Its own fact pack, writer and figure check. A failure
    # here is logged and the close note still goes out without it.
    fx_facts, fx_note, fx_mode = None, None, "model"
    try:
        from andra import fx
        if args.demo:
            from demo_fixture import demo_fx_note
            fx_facts = fx.fx_facts(mf)
            fx_note, fx_mode = demo_fx_note(fx_facts), "demo"
        else:
            # A replay from the archive has no price history to rebuild the
            # weekly, monthly and level figures from: the archived pack is used.
            archived = (replay or {}).get("facts", {}).get("fx_analysis")
            if archived and args.replay_data == "archive":
                fx_facts = archived
            else:
                fx_facts = fx.fx_facts(mf)
            if replay:
                fx_note, fx_mode = fx.write_without_model(fx_facts), "quantitative"
            else:
                try:
                    fx_note = fx.write(fx_facts)
                except Exception:  # noqa: BLE001
                    log.exception("FX writer unavailable. FX analysis in quantitative mode.")
                    fx_note, fx_mode = fx.write_without_model(fx_facts), "quantitative"
        log.info("FX analysis: %d pairs, %d words, figure check %s, trade language %s.",
                 len(fx_facts["pairs"]), fx.word_count(fx_note.content),
                 "passed" if fx_note.audit_ok else f"FAILED {fx_note.unsupported}",
                 fx.advice_flags(fx_note.content) or "none")
        # Saved with the day's verified facts, after the close note was
        # written and audited, so its writer never saw it. A replay keeps
        # the archived pack as it was: it gains no FX section it never had.
        if not replay or archived:
            facts["fx_analysis"] = fx_facts
    except Exception:  # noqa: BLE001
        log.exception("FX analysis failed. The close note goes out without it.")
        fx_facts = fx_note = None

    # 2c. The gate. The pack is checked again now that it carries the FX
    # analysis (one moving average per instrument across both). Anything
    # still failing on a key series, or any claim left, holds the note.
    v0 = time.monotonic()
    again = verifiers.verify_facts(facts, second, dt.datetime.now(dt.timezone.utc),
                                   settled)
    checked = {**again, "seconds": checked["seconds"] + again["seconds"]}
    v_seconds += time.monotonic() - v0
    stop = verifiers.blocking(checked["failures"])
    held = bool(stop or claim_failures)
    reason = "; ".join(x for x in (
        f"{len(stop)} failure(s) on key series: "
        + ", ".join(sorted({f.series for f in stop})) if stop else "",
        f"{len(claim_failures)} claim(s) in the note still contradict the fact pack "
        f"after {retries} rewrite(s)" if claim_failures else "") if x)
    v_report = verifiers.build_report(date.isoformat(), checked, claim_failures + warnings,
                                      retries, held and live, reason, v_seconds)
    v_report["claim_rounds"] = rounds
    v_report["dropped_sentences"] = dropped
    if held and live:
        return _hold(out_dir, date, facts, note.content, v_report, mail=not args.no_mail)
    if held:
        log.warning("Verification would hold this note on a live run: %s", reason)
    (out_dir / "verification_report.json").write_text(
        json.dumps(v_report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    # 3 · Composition
    stamp = date.strftime("%Y%m%d")
    if replay:
        edition = (replay.get("manifest") or {}).get("edition") or "REPLAY"
    else:
        edition = _edition()
    with tempfile.TemporaryDirectory() as tmp:
        ex = render.build_exhibits(mf, tmp, facts=facts)
        ctx = render.build_context(mf, note, ex, calendar=calendar,
                                 edition=edition, social_tmp=tmp, facts=facts)
        report = str(out_dir / f"AndraMarkets_Close_{stamp}.pdf")
        carousel = str(out_dir / f"AndraMarkets_LinkedIn_{stamp}.pdf")
        render.report_pdf(ctx, report)
        render.linkedin_pdf(ctx, carousel)
        stills = render.report_images(report, str(out_dir / f"tiktok_{stamp}"), f"andra_{stamp}")
        fx_pdf = None
        if fx_note is not None:
            try:
                from andra import fx_render
                fx_ctx = fx_render.build_context(fx_facts, fx_note,
                                                 fx_render.build_exhibits(fx_facts, tmp),
                                                 edition=edition)
                fx_pdf = str(out_dir / f"AndraMarkets_FX_{stamp}.pdf")
                fx_render.report_pdf(fx_ctx, fx_pdf)
            except Exception:  # noqa: BLE001
                log.exception("FX analysis could not be printed. The close note goes out without it.")
                fx_pdf = None
    log.info("Built %d documents and %d page stills in %s",
             3 if fx_pdf else 2, len(stills), out_dir)

    # 4 · Copy
    from andra.social import check, linkedin_caption, tiktok_caption, tiktok_script
    li = linkedin_caption(note, ctx)
    tt = tiktok_caption(note, ctx)
    script = tiktok_script(note)
    checks = check(li)
    (out_dir / f"linkedin_caption_{stamp}.txt").write_text(li, encoding="utf-8")
    (out_dir / f"tiktok_caption_{stamp}.txt").write_text(f"{tt}\n\n---\n{script}", encoding="utf-8")
    (out_dir / f"facts_{stamp}.json").write_text(
        json.dumps(_stamp_export(facts), ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    (out_dir / f"note_{stamp}.json").write_text(
        json.dumps(note.content, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    fx_check = None
    if fx_note is not None:
        site = fx.to_site(fx_facts, fx_note, fx_mode, edition,
                          Path(fx_pdf).name if fx_pdf else None)
        (out_dir / f"fx_{stamp}.json").write_text(
            json.dumps(site, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        fx_check = {"audit_ok": fx_note.audit_ok, "unsupported": fx_note.unsupported,
                    "attempts": fx_note.attempts, "mode": fx_mode,
                    "words": site["word_count"],
                    "trade_language": site["trade_language_flags"],
                    "banks_without_rate": fx_facts["banks_without_rate"],
                    "pdf": bool(fx_pdf),
                    "tokens": {"input": fx_note.usage["input_tokens"],
                               "output": fx_note.usage["output_tokens"]},
                    "model_calls": fx_note.usage["calls"],
                    "model_seconds": fx_note.usage["model_seconds"]}
    # What was only visible inside the PDF and the email subject: whether the
    # figure check passed, what it rejected, and how the note was written.
    # Cost and timing: every model call of the note (failed attempts
    # included) and the run's wall time, from start to the files being
    # written; rewritten once the email has gone. The Actions setup
    # (fonts, dependencies) is not part of it.
    manifest = {
        "date": date.isoformat(), "edition": edition,
        "audit_ok": note.audit_ok, "unsupported": note.unsupported,
        "attempts": note.attempts, "mode": mode,
        "demo": bool(args.demo or replay),
        **({"replay_of": str(args.replay), "replay_data": args.replay_data,
            "carried_from_archive": carried} if replay else {}),
        "tokens": {"input": usage["input_tokens"], "output": usage["output_tokens"]},
        "model_calls": usage["calls"],
        "model_seconds": usage["model_seconds"],
        "run_seconds": round(time.monotonic() - started, 1),
        # What each verifier found, how many rewrites the claim check asked
        # for, and the time all of it added.
        "verification": verifiers.summary(checked, claim_failures + warnings, retries,
                                          False, v_seconds),
        # Events checked against the releasing body's schedule. None when
        # the run did not check (demo, replay, no events).
        "calendar": cal_counts,
        # The FX analysis, kept apart from the close note's own tokens so the
        # monitor's cost comparison stays like for like. None if it failed.
        "fx": fx_check,
    }
    manifest_file = out_dir / f"manifest_{stamp}.json"
    manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    # 5-minute bars of the session for the video, or the last 60 daily
    # closes when they cannot be had (demo runs, a failed fetch). The interval
    # is saved so the video never draws daily closes as if they were intraday.
    _series, _prev, _interval = [], None, "5m"
    try:
        _prev = float(mf.snap.at["spx", "prev"])
    except Exception:  # noqa: BLE001
        _prev = None
    if replay and (replay.get("series") or {}).get("series"):
        _series = replay["series"]["series"]
        _prev = replay["series"].get("prev_close", _prev)
        _interval = replay["series"].get("interval", _interval)
    elif not (args.demo or replay):
        try:
            import yfinance as yf
            _tkr = str(mf.snap.at["spx", "ticker"])
            _intr = yf.download(_tkr, start=date, end=date + dt.timedelta(days=1),
                                interval="5m", auto_adjust=False, progress=False,
                                prepost=False)
            if not _intr.empty:
                _cl = _intr["Close"]
                if hasattr(_cl, "columns"):
                    _cl = _cl.iloc[:, 0]
                _series = [round(float(x), 2) for x in _cl.dropna().tolist()]
        except Exception as e:  # noqa: BLE001
            log.warning("Intraday S&P fetch failed, using daily fallback: %s", e)
    if len(_series) < 2:
        _interval = "1d"
        try:
            _series = [round(float(x), 2) for x in mf.series("spx", 60).tolist()]
        except Exception:  # noqa: BLE001
            _series = []
    (out_dir / f"series_{stamp}.json").write_text(
        json.dumps({"series": _series, "prev_close": _prev, "interval": _interval},
                   ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    log.info("Caption: %d chars | figure in hook: %s | style flags: %s",
             checks["characters"], checks["hook_has_figure"],
             checks["style_flags"] or "none")

    if args.no_mail or args.demo or replay:
        log.info("Email skipped.")
        return 0

    from andra.mailer import send
    send(li, tt, script, checks, [carousel, report, *stills, *([fx_pdf] if fx_pdf else [])],
         ctx, note.audit_ok, len(mf.missing), len(stills), fx=fx_check,
         warnings=manifest["verification"]["warnings"])
    log.info("Delivered to %s", os.environ["MAIL_TO"])
    # What went out, for the next run's prev and state checks.
    from andra import history
    history.record(facts)
    manifest["run_seconds"] = round(time.monotonic() - started, 1)
    manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                             encoding="utf-8")

    if not args.force:
        _mark_published(date)
    return 0


def _next_session(date: dt.date) -> dt.date:
    from andra.session import _schedule
    return _schedule(date + dt.timedelta(days=1), date + dt.timedelta(days=10)).index[0].date()


def _calendar(date: dt.date, live: bool = True) -> list[dict]:
    """Next-session calendar: a JSON list at calendar.json (time / event /
    consensus / prior) when one is there, otherwise, on a live run, the
    High and Medium events up to the next NYSE session from the site's
    calendar pages. [] when neither can be had: the section is left out."""
    f = ROOT / "calendar.json"
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            log.warning("calendar.json is not valid JSON. Skipping the section.")
    if not live:
        return []
    try:
        from andra.weekly import daily_calendar
        nxt = _next_session(date)
        rows = daily_calendar(date, nxt)
        log.info("Calendar: %d events up to the %s session.", len(rows), nxt)
        return rows
    except Exception:  # noqa: BLE001
        log.exception("Calendar unavailable. The note goes out without it.")
        return []


if __name__ == "__main__":
    sys.exit(main())
