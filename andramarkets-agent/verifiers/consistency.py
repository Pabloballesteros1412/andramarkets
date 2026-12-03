"""C. Internal consistency of the fact pack.

  1. One instrument has one 50-session and one 200-session average, wherever
     the pack quotes them.
  2. Every figure is stored at its precision: prices to 2 decimals (currency
     pairs to 4), percentages to 2, basis points to 1.
  3. An index's dollar return is its local return compounded with its
     currency's move.
"""
from __future__ import annotations

from andra.analytics import FOUR_DECIMALS, _META, decimals

from .common import CONSISTENCY, Failure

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


def _too_precise(o, unit="px", fx=False, field="", parent="", key="", path=""):
    """(path, value, allowed decimals, key) for every figure stored with more
    decimals than its kind takes."""
    if isinstance(o, dict):
        ins = _META.get(o.get("key")) if isinstance(o.get("key"), str) else None
        if ins:
            unit, fx, key = ins.unit, ins.key in FOUR_DECIMALS, ins.key
        for k, v in o.items():
            if k != "calendar":
                yield from _too_precise(v, unit, fx, k, field, k if k in _META else key,
                                        f"{path}.{k}" if path else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            tag = v.get("key") if isinstance(v, dict) else None
            yield from _too_precise(v, unit, fx, field, parent, key, f"{path}[{tag or i}]")
    elif isinstance(o, float) and o == o:
        n = decimals(field, unit, fx, parent)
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

    for r in facts.get("usd_returns") or []:
        local, ccy, usd = r.get("chg_local"), r.get("ccy_chg"), r.get("chg_usd")
        if None in (local, ccy, usd):
            continue
        want = ((1 + local / 100) * (1 + ccy / 100) - 1) * 100
        if abs(usd - want) > USD_TOL:
            out.append(Failure(
                CONSISTENCY, "dollar_return",
                f"{r.get('name')}: chg_usd does not follow from chg_local and ccy_chg.",
                section=f"usd_returns[{r.get('key')}]", expected=f"{want:.2f}",
                found=str(usd), series=r.get("key", "")))
    return out
