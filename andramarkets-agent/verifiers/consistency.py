"""C. Internal consistency of the fact pack.

  1. One instrument has one 50-session and one 200-session average, wherever
     the pack quotes them.
  2. Every figure is stored at its precision: prices to 2 decimals (currency
     pairs to 4), percentages to 2, basis points to 1.
  3. An index's dollar return is its local return compounded with its
     currency's move.
  4. Every figure shown is its unrounded value under calc, rounded by the
     rule: nothing is computed from a rounded figure.
  5. technicals and the FX analysis quote the same close as the instrument's
     row in the main sections.
  6. An instrument is in extremes only when its close of the session equals
     its 52-week high or low.
"""
from __future__ import annotations

from andra.analytics import FOUR_DECIMALS, _META, decimals

from .common import CONSISTENCY, Failure, row_date, rows_by_key

USD_TOL = 0.02     # points, on a compounded return
MA_TOL = 0.006     # one unit of the coarser rounding (2 decimals)


def _averages(o, key: str = "", path: str = ""):
    """(key, field, value, path) for every ma50 and ma200 in the pack."""
    if isinstance(o, dict):
        key = o["key"] if isinstance(o.get("key"), str) else key
        for k, v in o.items():
            p = f"{path}.{k}" if path else k
            if k in ("ma50", "ma200") and isinstance(v, (int, float)) and key:
                yield key, k, float(v), p
            else:
                yield from _averages(v, key, p)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            tag = v.get("key") if isinstance(v, dict) else None
            yield from _averages(v, key, f"{path}[{tag or i}]")


_UNSET = object()


def _figures(o, calc=_UNSET, unit="px", fx=False, field="", parent="", key="", path=""):
    """(path, value, allowed decimals, key, unrounded value) for every figure
    of the pack. The unrounded value is the one under calc at the same path
    (_UNSET where calc has none: packs written before calc, the calendar)."""
    sub = lambda k: calc.get(k, _UNSET) if isinstance(calc, dict) else _UNSET  # noqa: E731
    if isinstance(o, dict):
        if isinstance(o.get("calc"), dict):
            calc = o["calc"]
        ins = _META.get(o.get("key")) if isinstance(o.get("key"), str) else None
        if ins:
            unit, fx, key = ins.unit, ins.key in FOUR_DECIMALS, ins.key
        for k, v in o.items():
            if k not in ("calendar", "calc", "methodology"):
                yield from _figures(v, sub(k), unit, fx, k, field,
                                    k if k in _META else key,
                                    f"{path}.{k}" if path else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            tag = v.get("key") if isinstance(v, dict) else None
            name = (str(v.get("key") or v.get("name") or v.get("region") or i)
                    if isinstance(v, dict) else str(i))
            yield from _figures(v, sub(name), unit, fx, field, parent, key,
                                f"{path}[{tag or i}]")
    elif isinstance(o, float) and o == o:
        yield path, o, decimals(field, unit, fx, parent), key, calc


def _too_precise(facts):
    """(path, value, allowed decimals, key) for every figure stored with more
    decimals than its kind takes."""
    for path, o, n, key, _ in _figures(facts):
        if o != round(o, n):
            yield path, o, n, key


def verify(facts: dict) -> list[Failure]:
    out: list[Failure] = []

    seen: dict[tuple, list] = {}
    for key, field, value, path in _averages(facts):
        seen.setdefault((key, field), []).append((value, path))
    for (key, field), got in seen.items():
        values = [v for v, _ in got]
        if max(values) - min(values) > MA_TOL:
            out.append(Failure(
                CONSISTENCY, "moving_average",
                f"{key} has {len(got)} different {field} values in one pack.",
                section=" and ".join(p for _, p in got), expected="one value",
                found=", ".join(str(v) for v in values), series=key))

    # One failure per section and instrument, with the first figure as the
    # example: an unrounded pack has hundreds.
    grouped: dict[tuple, list] = {}
    for path, value, n, key in _too_precise(facts):
        grouped.setdefault((path.split(".")[0].split("[")[0], key), []).append((path, value, n))
    for (section, key), got in grouped.items():
        path, value, n = got[0]
        out.append(Failure(
            CONSISTENCY, "rounding",
            f"{len(got)} figure(s) in {section}{' for ' + key if key else ''} carry "
            f"more decimals than they take.", section=path,
            expected=f"{n} decimals ({round(value, n)})", found=repr(value), series=key))

    # 4. What is shown is calc rounded once.
    stray: dict[str, list] = {}
    for path, shown, n, key, exact in _figures(facts):
        if isinstance(exact, float) and shown != round(exact, n) + 0.0:
            stray.setdefault(path.split(".")[0].split("[")[0], []).append(
                (path, shown, n, key, exact))
    for section, got in stray.items():
        path, shown, n, key, exact = got[0]
        out.append(Failure(
            CONSISTENCY, "calc_matches",
            f"{len(got)} figure(s) in {section} are not their unrounded value "
            f"rounded to the rule.", section=path,
            expected=f"{round(exact, n)} (calc {exact!r}, {n} decimals)",
            found=repr(shown), series=key))

    # 5. One close per instrument.
    rows = rows_by_key(facts)
    quoted = [("technicals", r) for r in facts.get("technicals") or []]
    quoted += [("fx_analysis.pairs", r)
               for r in (facts.get("fx_analysis") or {}).get("pairs") or []]
    for block, r in quoted:
        main = rows.get(r.get("key"))
        if not main or main.get("last") is None or r.get("last") is None:
            continue
        if r["last"] != main["last"] or (r.get("as_of") or row_date(main)) != row_date(main):
            out.append(Failure(
                CONSISTENCY, "same_close",
                f"{block} quotes {r['key']} at {r['last']} ({r.get('as_of')}); its "
                f"row in {main['block']} says {main['last']} ({row_date(main)}).",
                section=f"{block}[{r['key']}]",
                expected=f"{main['last']} as of {row_date(main)}",
                found=f"{r['last']} as of {r.get('as_of')}", series=r["key"]))

    # 6. In extremes only at the extreme itself.
    by_name = {r["name"]: r for r in rows.values()}
    calc = facts.get("calc") or {}
    for side, field in (("highs", "high52"), ("lows", "low52")):
        for name in (facts.get("extremes") or {}).get(side) or []:
            r = by_name.get(name)
            if not r or r.get(field) is None:
                continue          # a watchlist name, or a pack without the range
            exact = (calc.get(r["block"]) or {}).get(r["key"]) or r
            if exact["last"] != exact[field] or row_date(r) != facts["date"]:
                out.append(Failure(
                    CONSISTENCY, "extreme_exact",
                    f"{name} is listed in extremes.{side} with its close at "
                    f"{r['last']} ({row_date(r)}) and its 52-week "
                    f"{'high' if side == 'highs' else 'low'} at {r[field]}.",
                    section=f"extremes.{side}", expected=f"last == {field}, of the session",
                    found=f"last {r['last']}, {field} {r[field]}", series=r["key"]))

    for r in facts.get("usd_returns") or []:
        local, ccy, usd = r.get("chg_local"), r.get("ccy_chg"), r.get("chg_usd")
        if None in (local, ccy, usd):
            continue
        exact = ((facts.get("calc") or {}).get("usd_returns") or {}).get(r.get("key"))
        if exact:      # from the unrounded moves: no margin for rounding
            want = ((1 + exact["chg_local"] / 100) * (1 + exact["ccy_chg"] / 100) - 1) * 100
            wrong = abs(exact["chg_usd"] - want) > 1e-9
        else:
            want = ((1 + local / 100) * (1 + ccy / 100) - 1) * 100
            wrong = abs(usd - want) > USD_TOL
        if wrong:
            out.append(Failure(
                CONSISTENCY, "dollar_return",
                f"{r.get('name')}: chg_usd does not follow from chg_local and ccy_chg.",
                section=f"usd_returns[{r.get('key')}]", expected=f"{want:.2f}",
                found=str(usd), series=r.get("key", "")))
    return out
