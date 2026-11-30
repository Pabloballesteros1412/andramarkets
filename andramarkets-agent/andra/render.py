"""Composition and output.

Laid out in HTML/CSS and printed with headless Chromium. That is what buys
editorial-grade typographic control (half-point rules, tabular figures, a
millimetre grid) without leaving Python.

Three deliverables per session:
  - A4 research note, PDF, 8 pages
  - LinkedIn document carousel, 8 pages at 1200 x 1500
  - The research note's own pages, rasterised one PNG per page
"""
from __future__ import annotations

import base64
import datetime as dt
import os
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import charts
from .analytics import (breadth, central_banks, cross_correlation, curve,
                        factor_spreads, global_equities, horizon_matrix, movers,
                        risk_barometer, sovereign_spreads, spx_correlation,
                        technicals, usd_returns)
from .universe import BLOCKS

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "templates"

MINUS = "\u2212"


# ------------------------------------------------------------ jinja filters
def f_num(v, dec=2):
    if v is None or v != v:
        return "n/a"
    return f"{float(v):,.{int(dec)}f}"


def f_chg(v, unit="px"):
    """Session or period change. Rates in basis points, everything else in %."""
    if v is None or v != v:
        return "n/a"
    sign = "+" if v >= 0 else MINUS
    if unit == "pct":
        dec = 1 if abs(v) < 2 else 0
        return f"{sign}{f_num(abs(v), dec)} bp"
    return f"{sign}{f_num(abs(v), 2)}%"


def f_bp(v):
    if v is None or v != v:
        return "n/a"
    sign = "+" if v >= 0 else MINUS
    return f"{sign}{f_num(abs(v), 1)} bp"


def f_pp(v):
    """A difference between two returns, in percentage points."""
    if v is None or v != v:
        return "n/a"
    sign = "+" if v >= 0 else MINUS
    return f"{sign}{f_num(abs(v), 2)} pp"


def f_lvl(v, dec=2, unit="px"):
    if v is None or v != v:
        return "n/a"
    return f"{f_num(v, 2)}%" if unit == "pct" else f_num(v, dec)


def f_dir(v):
    if v is None or v != v:
        return "nil"
    return "pos" if v > 0.005 else ("neg" if v < -0.005 else "nil")


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(str(TPL)),
                      autoescape=select_autoescape(["html"]),
                      trim_blocks=True, lstrip_blocks=True)
    env.filters.update(num=f_num, chg=f_chg, bp=f_bp, pp=f_pp, lvl=f_lvl, dir=f_dir)
    return env


def _b64(path: str) -> str:
    with open(path, "rb") as fh:
        return "data:image/png;base64," + base64.b64encode(fh.read()).decode()


# ----------------------------------------------------------------- exhibits
def build_exhibits(mf, tmp: str, facts=None) -> dict[str, str]:
    charts.house_style()
    ex: dict[str, str] = {}
    p = lambda n: os.path.join(tmp, f"{n}.png")  # noqa: E731

    picks = [("spx", "S&P 500"), ("sx5e", "EURO STOXX 50"),
             ("nky", "Nikkei 225"), ("hsi", "Hang Seng"), ("ibov", "Bovespa")]
    series, x = {}, None
    for k, label in picks:
        if k in mf.px.columns:
            s = mf.series(k, 60)
            if len(s) > 10:
                series[label] = s.values
                x = [d.strftime("%d %b") for d in s.index]
    if series:
        ex["regions"] = _b64(charts.line_rebased(series, x, p("regions"), size=(10.6, 1.36), base_label=None))

    sec = mf.block("sectors")
    if not sec.empty:
        names, vals = sec["name"].tolist(), sec["chg"].tolist()
        ex["sectors"] = _b64(charts.bars_ranked(names, vals, p("sec"), size=(3.15, 2.6)))
        ex["sectors_sq"] = _b64(charts.bars_ranked(names, vals, p("sec_sq"), size=(7.6, 5.2)))
        ex["sectors_tt"] = _b64(charts.bars_ranked(names, vals, p("sec_tt"), size=(7.2, 6.4)))

    b = (facts or {}).get("breadth") or breadth(mf)
    ex["breadth"] = _b64(charts.breadth_bar(b["advancers"], b["decliners"],
                                            b["unchanged"], p("breadth")))

    c = mf.block("curve")
    if not c.empty:
        tenors = ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]
        today = c["last"].tolist()
        prior = [t - (w or 0) / 100 for t, w in zip(today, c["w1"].fillna(0).tolist())]
        tenors = tenors[:len(today)]
        ex["curve"] = _b64(charts.yield_curve(tenors, today, prior, p("curve"), size=(3.2, 2.9)))
        ex["curve_sq"] = _b64(charts.yield_curve(tenors, today, prior, p("curve_sq"), size=(7.6, 4.3)))

    cr = mf.block("credit")
    if not cr.empty:
        start = [float(l) / (1 + (w or 0) / 100) for l, w in zip(cr["last"], cr["w1"].fillna(0))]
        ex["credit"] = _b64(charts.dumbbell(cr["name"].tolist(), start,
                                            cr["last"].tolist(), p("credit"),
                                            size=(3.15, 4.6), unit="%"))

    fx = mf.block("fx")
    if not fx.empty:
        ex["fx"] = _b64(charts.bars_ranked(fx["name"].tolist(), fx["chg"].tolist(),
                                           p("fx"), size=(3.15, 3.3)))
    cm = mf.block("commodities")
    if not cm.empty:
        ex["commodities"] = _b64(charts.bars_ranked(cm["name"].tolist(), cm["chg"].tolist(),
                                                    p("cmd"), size=(3.15, 3.6)))
    if "vix" in mf.px.columns:
        s = mf.series("vix", 120)
        lab = [d.strftime("%d %b") for d in s.index]
        ex["vix"] = _b64(charts.area_vol(lab, s.values, p("vix")))
        ex["vix_sq"] = _b64(charts.area_vol(lab, s.values, p("vix_sq"), size=(7.6, 4.2)))

    if {"real10y", "be10y"} <= set(mf.px.columns):
        a, bb = mf.series("real10y", 120), mf.series("be10y", 120)
        if len(a) > 20 and len(bb) > 20:
            ex["real"] = _b64(charts.dual_axis([d.strftime("%d %b") for d in a.index],
                                               ("10-year real yield", a.values),
                                               ("10-year breakeven", bb.values),
                                               p("real"), size=(3.15, 2.2)))

    corr = cross_correlation(mf, ["spx", "ndx", "ust10y", "dxy", "gold",
                                  "wti", "btc", "hyg"], 60)
    if not corr.empty:
        keep = [k for k in corr.columns if k in mf.snap.index]
        corr = corr.loc[keep, keep]
    if not corr.empty:
        labels = [str(mf.snap.at[k, "name"]) for k in corr.columns]
        ex["correlation"] = _b64(charts.corr_matrix(labels, corr.values, p("corr"),
                                                    size=(3.15, 1.95)))

    # --- social art: one continuous line per carousel, plus the bare curve ---
    if "spx" in mf.px.columns:
        path = mf.series("spx", 260).values
        for tag, w, h in (("tt", 7 * 1080, 600), ("li", 8 * 1200, 620)):
            ex[f"ribbon_{tag}_dark"] = _b64(charts.ribbon(
                path, p(f"rb_{tag}_d"), w, h, colour=charts.INK))
            ex[f"ribbon_{tag}_light"] = _b64(charts.ribbon(
                path, p(f"rb_{tag}_l"), w, h, colour="#FFFFFF"))

    if not c.empty:
        ex["curve_bare"] = _b64(charts.curve_bare(tenors, today, prior,
                                                  p("cb_tt"), 1080, 360,
                                                  colour="#FFFFFF", ghost="#6E6E6E"))
        ex["curve_bare_li"] = _b64(charts.curve_bare(tenors, today, prior,
                                                     p("cb_li"), 1200, 300,
                                                     colour="#FFFFFF", ghost="#6E6E6E"))

    # --- global coverage: every benchmark ranked, and the 10-year sovereigns ---
    keys = ["spx", "ndx", "rut"] + [i.key for b in ("europe", "apac", "americas", "emea")
                                    for i in BLOCKS[b]]
    world = mf.snap.loc[[k for k in keys if k in mf.snap.index]]
    live = world[world["date"] == mf.asof.isoformat()]
    if not live.empty:
        ex["world"] = _b64(charts.bars_ranked(
            live["name"].tolist(), live["chg"].tolist(), p("world"),
            size=(3.15, 0.3 + 0.145 * len(live))))
    ytd = world.dropna(subset=["ytd"])
    if not ytd.empty:
        ex["world_ytd"] = _b64(charts.bars_ranked(
            ytd["name"].tolist(), ytd["ytd"].tolist(), p("world_ytd"),
            size=(3.15, 0.3 + 0.145 * len(ytd))))
    short = {"ust10y": "US", "bund10": "Germany", "gilt10": "UK",
             "jgb10": "Japan", "cgb10": "Canada"}
    sov = [k for k in short if k in mf.px.columns]
    if len(sov) > 1:
        lv = mf.px[sov].dropna().tail(120)
        if len(lv) > 20:
            ex["sovereigns"] = _b64(charts.line_rebased(
                {short[k]: lv[k].values for k in sov},
                [d.strftime("%d %b") for d in lv.index], p("sov"),
                size=(3.15, 2.3), base_label="Percent", rebase=False))

    rows, cols, data = horizon_matrix(mf, ["spx", "ndx", "sx5e", "nky",
                                           "ust10y", "gold", "wti", "btc"])
    if rows:
        ex["heatmap"] = _b64(charts.heat_matrix(rows, cols, data, p("heat"), size=(7.6, 1.14)))
    return ex


# ------------------------------------------------------------------ context
def _curve_note(cur: dict) -> str:
    shift = cur.get("shift") or {}
    if not shift:
        return "No computable curve shift this session."
    names = {"ust2y": "the 2-year", "ust5y": "the 5-year",
             "ust10y": "the 10-year", "ust30y": "the 30-year"}
    mx = max(shift, key=lambda k: abs(shift[k]))
    return (f"The curve saw a {cur.get('move_type', 'shift')}. "
            f"{names.get(mx, mx).capitalize()} moved most at {f_bp(shift[mx])}. "
            f"The spread between the largest and smallest move across the curve "
            f"was {f_num(max(shift.values()) - min(shift.values()), 1)} bp.")


def _hero(mf, bar: dict) -> dict:
    """The one number the social posts lead with."""
    spx = mf.get("spx", "chg")
    if spx is not None:
        return {"value": f_chg(spx), "label": "S&P 500, session close",
                "note": f"Cross-asset risk score at {bar['score']:.2f}, "
                        f"read as {bar['label'].lower()}."}
    return {"value": f"{bar['score']:.2f}", "label": "Cross-asset risk score",
            "note": bar["label"]}


def _sector_rows(mf) -> list[dict]:
    """Sector moves as full-bleed rows. The bar is the row, not a chart."""
    d = mf.block("sectors")
    if d.empty:
        return []
    d = d.sort_values("chg", ascending=False)
    span = float(max(abs(d["chg"].max()), abs(d["chg"].min())) or 1)
    return [{"name": r["name"], "value": f_chg(r["chg"]),
             "dir": f_dir(r["chg"]),
             "width": round(18 + 82 * abs(r["chg"]) / span, 1)}
            for r in d.reset_index().to_dict("records")]


def _social_pack(mf, note, tmp: str, hero: dict) -> dict:
    """Everything the LinkedIn carousel needs, shaped for type rather than
    for plots.

    Sector bars and the tape are handed over as widths and formatted strings
    so the template can set them in CSS. Only line art gets plotted, and it
    is untitled: the labels live in the HTML.
    """
    charts.house_style()
    p = lambda n: os.path.join(tmp, f"{n}.png")  # noqa: E731
    pack: dict = {"hero": hero}

    if "spx" in mf.px.columns:
        y = mf.series("spx", 60).values
        pack["spark_light"] = _b64(charts.social_spark(
            y, p("spark_l"), size=(13, 3.3), color="#FFFFFF", lw=5.0))
        pack["spark_dark"] = _b64(charts.social_spark(
            y, p("spark_d"), size=(13, 3.3), color=charts.INK, lw=5.0))
        # Ornament: the last twenty sessions of the S&P, used in place of a
        # rule on the pull frames. The mark is different every day because the
        # market is different every day.
        tail = y[-20:]
        pack["mark_light"] = _b64(charts.social_spark(
            tail, p("mark_l"), size=(4.2, .85), color="#FFFFFF", lw=3.4))
        pack["mark_dark"] = _b64(charts.social_spark(
            tail, p("mark_d"), size=(4.2, .85), color=charts.INK, lw=3.4))
        # Clean session line with a soft fill, to cover the empty lower half of
        # the statement slides (the number and the pull-quotes) with the day's
        # own price action rather than blank space. No axes, no labels.
        full = mf.series("spx", 60).values
        pack["sketch_light"] = _b64(charts.social_spark(
            full, p("sk_l"), size=(12, 3.0), color="#FFFFFF", lw=4.0, fill="#FFFFFF", crop=True))
        pack["sketch_dark"] = _b64(charts.social_spark(
            full, p("sk_d"), size=(12, 3.0), color=charts.INK, lw=4.0, fill=charts.INK, crop=True))

    c = mf.block("curve")
    if not c.empty:
        pack["curve_img"] = _b64(charts.social_curve(
            c["last"].tolist(), p("curve_s"), size=(11, 3.6), color=charts.INK, lw=5.5))
        pack["tenors"] = ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y",
                          "10Y", "20Y", "30Y"][:len(c)]

    sec = mf.block("sectors")
    if not sec.empty:
        peak = max(abs(float(v)) for v in sec["chg"]) or 1.0
        pack["sectors"] = [
            {"name": r["name"], "value": f_chg(r["chg"]),
             "dir": "pos" if r["chg"] >= 0 else "neg",
             "side": "left" if r["chg"] >= 0 else "right",
             "width": round(abs(float(r["chg"])) / peak * 48, 1)}
            for r in sec.sort_values("chg", ascending=False)
                       .reset_index().to_dict("records")]

    tape_keys = ["spx", "ndx", "rut", "ust10y", "dxy", "gold", "wti", "btc"]
    pack["tape"] = [
        {"name": str(mf.snap.at[k, "name"]),
         "last": f_lvl(mf.snap.at[k, "last"], int(mf.snap.at[k, "dec"]),
                       str(mf.snap.at[k, "unit"])),
         "chg": f_chg(mf.snap.at[k, "chg"], str(mf.snap.at[k, "unit"])),
         "dir": f_dir(mf.snap.at[k, "chg"])}
        for k in tape_keys if k in mf.snap.index]

    desk = (note.content.get("desk_view") or "").split("\n\n")
    pack["desk_line"] = desk[0] if desk and desk[0] else note.content.get("standfirst", "")
    return pack


def build_context(mf, note, ex, calendar=None, edition=1, social_tmp=None,
                  facts=None) -> dict:
    """Template context. With `facts`, the risk score, breadth and movers are
    the fact pack's, so the note prints exactly what the writer was given (a
    replay rebuilt from the archive carries them over from the archive)."""
    d = mf.asof
    # A replay hands over its archived pack: a section it lacks (one that
    # needs price history) stays out rather than being recomputed.
    given = facts is not None
    facts = facts or {}
    bar = facts.get("risk_barometer") or risk_barometer(mf)
    cur = curve(mf)

    sec = mf.block("sectors")
    if not sec.empty:
        best, worst = sec.loc[sec["chg"].idxmax()], sec.loc[sec["chg"].idxmin()]
        rotation = (f"{best['name']} led at {f_chg(best['chg'])} and "
                    f"{worst['name']} finished last at {f_chg(worst['chg'])}, "
                    f"a spread of {f_num(best['chg'] - worst['chg'], 2)} "
                    f"percentage points between the two ends.")
    else:
        rotation = "No sector detail available in this edition."

    snap = mf.snap.reset_index().to_dict("records") if not mf.snap.empty else []
    usd = {r["key"]: r["chg_usd"] for r in
           (facts.get("usd_returns", []) if given else usd_returns(mf))}

    def rows(block: str) -> list[dict]:
        """A block's rows, each index with its session change in dollars."""
        return [{**r, "chg_usd": usd.get(r["key"])} for r in mf.rows(block)]
    fx, cmd = mf.rows("fx"), mf.rows("commodities")

    hero = _hero(mf, bar)
    hero["dir"] = f_dir(mf.get("spx", "chg"))

    return {
        "css": (TPL / "styles.css").read_text(encoding="utf-8"),
        "social_css": (TPL / "social.css").read_text(encoding="utf-8"),
        "s": _social_pack(mf, note, social_tmp or ".", hero),
        "n": note.content,
        "audit_ok": note.audit_ok,
        "date_long": d.strftime("%B %-d, %Y"),
        "date_short": d.strftime("%d %b %Y"),
        "published": dt.datetime.now().strftime("%H:%M CET"),
        "edition": edition if isinstance(edition, str) else f"{edition:04d}",
        "pages": 8,
        "barometer": bar,
        "breadth": facts.get("breadth") or breadth(mf),
        "movers": facts.get("movers") or movers(mf),
        "world": facts.get("global_equities") or global_equities(mf),
        "banks": facts.get("central_banks", []) if given else central_banks(mf),
        "spreads": facts.get("sovereign_spreads", []) if given else sovereign_spreads(mf),
        "spx_corr": facts.get("spx_correlation_60d", {}) if given else spx_correlation(mf),
        "levels": [{**r, "dec": max(int(mf.snap.at[r["key"], "dec"]), 2)
                    if r["key"] in mf.snap.index else 2}
                   for r in (facts.get("technicals", []) if given else technicals(mf))],
        "factor_spreads": facts.get("factor_spreads", []) if given else factor_spreads(mf),
        "slopes": [{"name": k, "bp": v["bp"], "delta": v["delta"]}
                   for k, v in cur.items() if isinstance(v, dict) and "bp" in v],
        "curve_note": _curve_note(cur),
        "rotation": rotation,
        "hero": hero,
        "sector_rows": _sector_rows(mf),
        "ribbon": {"dark": ex.get("ribbon_tt_dark", ""),
                   "light": ex.get("ribbon_tt_light", ""),
                   "width": 7 * 1080, "height": 600},
        "ribbon_li": {"dark": ex.get("ribbon_li_dark", ""),
                      "light": ex.get("ribbon_li_light", ""),
                      "width": 8 * 1200, "height": 620},
        "calendar": [{**c, "day": (dt.date.fromisoformat(c["date"]).strftime("%a %-d %b")
                              if c.get("date") else "")} for c in calendar or []],
        "missing_series": len(mf.missing),
        "stale_series": len(getattr(mf, "stale", [])),
        "ex": ex,
        "t": {
            "summary_equity": [r for r in snap if r.get("summary") == "equity"],
            "summary_macro": [r for r in snap if r.get("summary") == "macro"],
            "us_equity": mf.rows("us_equity"),
            "europe": rows("europe"), "apac": rows("apac"),
            "americas": rows("americas"), "emea": rows("emea"),
            "factors": mf.rows("factors"),
            "curve": mf.rows("curve"), "breakevens": mf.rows("breakevens"),
            "sovereigns": mf.rows("sovereigns"), "credit": mf.rows("credit"),
            "fx": fx, "fx_top": fx[:6],
            "commodities": cmd, "commodities_top": cmd[:6],
            "volatility": mf.rows("volatility"), "digital": mf.rows("digital"),
        },
    }


# ---------------------------------------------------------------- rendering
def _print_pdf(html: str, out: str, css_page: bool = True, **kw) -> str:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_content(html, wait_until="load")
        page.emulate_media(media="print")
        page.pdf(path=out, print_background=True, prefer_css_page_size=css_page,
                 margin={"top": "0", "bottom": "0", "left": "0", "right": "0"}, **kw)
        browser.close()
    return out


def report_pdf(ctx: dict, out: str) -> str:
    """The text flows, so the page count is known only once printed: a note
    that runs longer or shorter than ctx['pages'] is printed again with the
    true count in its folio."""
    import pymupdf
    tpl = _env().get_template("report.html.j2")
    _print_pdf(tpl.render(**ctx), out, format="A4")
    with pymupdf.open(out) as doc:
        n = len(doc)
    if n != ctx["pages"]:
        ctx["pages"] = n
        _print_pdf(tpl.render(**ctx), out, format="A4")
    return out


def linkedin_pdf(ctx: dict, out: str) -> str:
    return _print_pdf(_env().get_template("linkedin.html.j2").render(**ctx), out)


def report_images(pdf_path: str, out_dir: str, stem: str, dpi: int = 200) -> list[str]:
    """Each page of the research note PDF as its own PNG, at print quality.

    The report's pages are not fixed-size blocks like the carousel frames:
    the text flows and the PDF engine decides where each page breaks. So the
    only reliable way to get one image per page is to render the PDF first,
    the same one that already goes out as an attachment, and rasterise each
    of its finished pages afterward.
    """
    import pymupdf
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    zoom = dpi / 72
    mat = pymupdf.Matrix(zoom, zoom)
    doc = pymupdf.open(pdf_path)
    for i, page in enumerate(doc, start=1):
        pix = page.get_pixmap(matrix=mat)
        path = os.path.join(out_dir, f"{stem}_{i:02d}.png")
        pix.save(path)
        paths.append(path)
    doc.close()
    return paths
