"""D. The note's claims, checked against the fact pack.

The figure check (narrative.audit) proves that every number in the note is
in the pack. It does not prove the sentence around the number is true. Each
function here takes one kind of claim, finds it sentence by sentence, and
compares it with the pack:

    fx_direction     "the franc firmed" against the currency's own move
    direction        "Brent fell 3.83%" against the sign of the change
    streaks          "second straight", "keep selling" against streak_sessions
    rankings         "led by", "best", "laggard", "widest" against the table
    membership       "in the extremes table", "at a 52-week high"
    dollar_terms     "lost further in dollar terms" against chg_usd, chg_local
    correlations     60-session figures described as today's
    spreads          "narrowing", "widening" against the delta and its sign
    bond_dates       a yield not from the session quoted without its date
    closed_markets   "did not trade" for a market that was open
    calendar         times, weekdays and reference months against calendar
    weekday_dates    a date given with the wrong day of the week
    ahead_of         an index "ahead of" one that rose more
    suspect          a series marked suspect is not quoted
    moving_averages  the side of a 50- or 200-day average the close is on,
                     "holds its 200-day", "had been above", and averages of
                     instruments the pack has none for
    geography        an index named among markets it is not part of (Nordics)
    constituents     an index called a constituent of another index
    gains_into_losses "turned local gains into losses" against usd_returns
    no_history       "the week's gains", "worst day in a while"
    credit_spreads   spreads said to have moved, from ETF prices (a warning)
    every_measure    "by every measure" against the risk barometer's split
    prior_level      a level quoted that is the instrument's prior close
    state_change     "turned", "flipped", "moved into" said of a label (the
                     risk barometer, a curve slope's sign, a side of a moving
                     average, a run's direction) that the last export, in
                     data/history/, already gave
    interpretation   a cause, a support, a rotation or a change of regime
                     written as fact and not as the desk's reading
    universals       "every", "all", "across the board", "uniformly"
                     against every member of the group
    curve_shape      "parallel" against the shift of every tenor
    breadth          "narrow", "concentrated", "mega-cap-led" against
                     the equal-weight S&P 500
    factor_favor     "in growth's favor" against the factor spread's sign
    policy_moves     "cut", "eased", "hiked" against the bank's moves
    events           auctions, speeches, earnings and other events that
                     are in neither the pack nor its calendar

A claim is flagged only when its subject and its figure can be identified in
the pack. A sentence that cannot be resolved is left alone: a false alarm
costs a rewrite and, after two, the day's note.
"""
from __future__ import annotations

import calendar as _cal
import datetime as dt
import re

from andra import history
from andra.analytics import INDEX_FX, LABELS
from andra.narrative import _NAMES, _TERMS
from andra.universe import BLOCKS

from .common import (CLAIMS, EQUITY_BLOCKS, Failure, not_of_session, of_session, row_date,
                     rows_by_key, session_date)
from .freshness import SOVEREIGN_BY_NAME

# ------------------------------------------------------------------ text
PROSE_FIELDS = ("headline", "standfirst", "takeaways", "desk_view", "watching",
                "international", "equities", "europe", "asia", "emerging", "rates",
                "central_banks", "credit", "fx", "commodities", "volatility",
                "digital", "correlation", "linkedin", "tiktok")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
_FIG = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?")


def paragraphs(content: dict):
    """(section, paragraph) for every paragraph and list item of the note."""
    for f in PROSE_FIELDS:
        v = content.get(f)
        if not v:
            continue
        for p in (v if isinstance(v, list) else str(v).split("\n\n")):
            if str(p).strip():
                yield f, str(p).strip()


def sentences(paragraph: str) -> list[str]:
    return [s.strip() for s in _SENT.split(paragraph) if s.strip()]


def _mask(text: str) -> str:
    """The sentence with index names and fixed terms (S&P 500, 52-week,
    200-day) blanked out, same length, so only real figures are left."""
    blank = lambda m: " " * len(m.group(0))     # noqa: E731
    return _TERMS.sub(blank, _NAMES.sub(blank, text))


def figures(sentence: str) -> list[tuple[int, float]]:
    """(position, value) of every figure in the sentence."""
    out = []
    for m in _FIG.finditer(_mask(sentence)):
        try:
            out.append((m.start(), float(m.group(0).replace(",", ""))))
        except ValueError:
            pass
    return out


# ------------------------------------------------------------ instruments
# How the note names an instrument. The longest alias wins, so "FTSE MIB" is
# not read as the FTSE 100 and "S&P/TSX" is not read as the S&P 500.
_ALIASES = {
    "spx": ["S&P 500", "S&P"],
    # "small caps extended their run while big tech broke its own": the note's
    # shorthand for the Russell 2000 and the Nasdaq 100, not the index before.
    "ndx": ["Nasdaq 100", "Nasdaq-100", "Nasdaq", "big tech"],
    "dji": ["Dow Jones Industrial", "Dow Jones", "Dow"],
    "rut": ["Russell 2000", "small caps"],
    "mid": ["S&P MidCap 400", "MidCap 400"], "nya": ["NYSE Composite"],
    "sx5e": ["EURO STOXX 50", "Euro Stoxx 50"],
    "stoxx600": ["STOXX Europe 600", "STOXX 600"],
    "dax": ["DAX 40", "DAX"], "cac": ["CAC 40", "CAC"], "ftse": ["FTSE 100"],
    "ibex": ["IBEX 35", "IBEX"], "mib": ["FTSE MIB"], "smi": ["SMI"], "aex": ["AEX"],
    "omx": ["OMX Stockholm 30", "OMX Stockholm", "OMX"], "bel20": ["BEL 20"],
    "nky": ["Nikkei 225", "Nikkei"], "hsi": ["Hang Seng"],
    "shcomp": ["Shanghai Composite", "Shanghai"], "kospi": ["KOSPI"],
    "sensex": ["SENSEX"], "nifty": ["Nifty 50", "Nifty"], "asx": ["ASX 200", "ASX"],
    "twii": ["TAIEX"], "sti": ["Straits Times"],
    "jkse": ["Jakarta Composite", "Jakarta's Composite", "Jakarta"],
    "klci": ["FTSE Bursa Malaysia KLCI", "KLCI"], "nz50": ["NZX 50"],
    "ibov": ["Bovespa"], "mexbol": ["S&P/BMV IPC", "IPC"], "merval": ["Merval"],
    "tsx": ["S&P/TSX", "TSX"], "bist": ["BIST 100", "BIST"], "ta125": ["TA-125"],
    "jse": ["JSE All Share", "JSE"],
    "lqd": ["LQD", "US investment grade", "investment grade"],
    "hyg": ["HYG", "US high yield", "high yield"], "jnk": ["JNK"],
    "emb": ["EMB", "EM sovereign USD", "EM sovereign"],
    "bkln": ["BKLN", "leveraged loans"], "tlt": ["TLT"], "ief": ["IEF"],
    "dxy": ["dollar index", "DXY"],
    "wti": ["WTI crude", "WTI"], "brent": ["Brent crude", "Brent"],
    "natgas": ["natural gas"], "gold": ["gold"], "silver": ["silver"],
    "copper": ["copper"], "platinum": ["platinum"], "palladium": ["palladium"],
    "aluminium": ["aluminium", "aluminum"], "wheat": ["wheat"], "corn": ["corn"],
    "soybean": ["soybeans"], "coffee": ["coffee"], "cocoa": ["cocoa"], "sugar": ["sugar"],
    "vix": ["VIX"], "vix9d": ["VIX9D", "VIX 9-day", "9-day VIX"],
    "vix3m": ["VIX3M", "VIX 3-month", "3-month VIX"], "vvix": ["VVIX"],
    "btc": ["Bitcoin"], "eth": ["Ether"], "sol": ["Solana"], "xrp": ["XRP"],
    "bund10": ["Bund"], "gilt10": ["Gilts", "Gilt"], "jgb10": ["JGBs", "JGB"],
    "bono10": ["Bono"], "oat10": ["OAT"], "btp10": ["BTP"],
    "cgb10": ["Canada's 10-year", "Canadian 10-year"],
    # Named in the note, with no row of their own: a claim about them cannot
    # be checked, which for a streak means it cannot be made.
    "credit": ["credit"],
}
for _i in BLOCKS["fx"] + BLOCKS["fx_more"] + BLOCKS["fx_local"]:
    if "/" in _i.name:
        _ALIASES[_i.key] = [_i.name]
_CASED = {"SMI", "AEX", "IPC", "OMX", "CAC", "DAX", "JSE", "TSX", "ASX", "BIST",
          "OAT", "BTP", "Dow", "Ether", "Bono", "Bund", "IEF", "TLT", "LQD", "HYG",
          "JNK", "EMB", "VIX", "WTI"}
_ALIAS_RE = re.compile("|".join(
    "(?P<k%d>%s)" % (n, r"(?<![\w/&])" + (re.escape(a) if a in _CASED
                                          else "(?i:" + re.escape(a) + ")") + r"(?![\w/])")
    for n, (a, _) in enumerate(sorted(
        ((a, k) for k, al in _ALIASES.items() for a in al),
        key=lambda x: -len(x[0])))))
_ALIAS_KEY = [k for _, k in sorted(((a, k) for k, al in _ALIASES.items() for a in al),
                                   key=lambda x: -len(x[0]))]
_BLOCK_OF = {i.key: b for b, rows in BLOCKS.items() for i in rows}


def instruments(sentence: str) -> list[tuple[int, int, str]]:
    """(start, end, key) of every instrument named in the sentence."""
    return [(m.start(), m.end(), _ALIAS_KEY[int(m.lastgroup[1:])])
            for m in _ALIAS_RE.finditer(sentence)]


def _before(found: list, pos: int, floor: int = 0):
    """The instrument named last before pos (and not before floor)."""
    got = [x for x in found if floor <= x[0] < pos]
    return got[-1] if got else None


def _clause_start(sentence: str, pos: int) -> int:
    """Where the clause holding pos begins: after the last ; or : before it."""
    return max(sentence.rfind(";", 0, pos), sentence.rfind(":", 0, pos)) + 1


# -------------------------------------------------------------- currencies
# currency name -> the pair it is read from. A rise in USD/XXX is a fall in
# XXX: the sign is turned for every pair quoted that way.
CURRENCIES = {
    r"(?:Swiss )?franc": "usdchf", r"yen": "usdjpy",
    r"euro(?![- ]?(?:area|zone|stoxx))": "eurusd", r"sterling|pound": "gbpusd",
    r"lira": "usdtry", r"shekel": "usdils", r"rand": "usdzar",
    r"(?<=Brazilian )real|(?<=[Tt]he )real(?! (?:yield|rate|economy|drawdown|"
    r"read|money|test|estate|reduction|10-year|terms))": "usdbrl",
    r"peso": "usdmxn", r"yuan|renminbi": "usdcny",
    r"(?<=Korean )won|(?<=[Tt]he )won": "usdkrw", r"rupee": "usdinr",
    r"krona": "usdsek", r"rupiah": "usdidr", r"ringgit": "usdmyr",
    r"Taiwan dollar": "usdtwd", r"Australian dollar|Aussie": "audusd",
    r"Canadian dollar|loonie": "usdcad", r"New Zealand dollar|kiwi": "nzdusd",
    r"Singapore dollar": "usdsgd", r"Hong Kong dollar": "usdhkd",
}
_CCY = re.compile("|".join(f"(?P<c{n}>\\b(?:{p})\\b)" for n, p in enumerate(CURRENCIES)))
_CCY_KEY = list(CURRENCIES.values())
_UP = (r"firmed|firming|firmer|strengthened|strengthening|strength|stronger|gained|"
       r"rose|rallied|appreciated|advanced|climbed")
_DOWN = (r"weakened|weakening|weakness|weaker|fell|slipped|slid|lost|depreciated|"
         r"declined|dropped|eased|gave back|softened")
# The currency, at most three more words, then what it did; or the adjective
# before it ("a weaker euro"). "lira and shekel strength" reads both.
_CCY_AFTER = re.compile(
    rf"^(?:'s)?(?:\s+and\s+(?:the\s+)?\w+(?:\s+\w+)?)?(?:\s+(?!and\b|but\b|while\b)[\w-]+){{0,3}}?"
    rf"\s+(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\b")
_CCY_PRE = re.compile(r"\b(?:(?P<up>stronger|firmer)|(?P<down>weaker|softer))\s+"
                      r"(?:\w+\s+)?$")


def currency_moves(facts: dict) -> dict[str, float]:
    """fx key -> the currency's own move against the dollar, in percent."""
    out = {}
    for r in facts.get("usd_returns") or []:
        fx = INDEX_FX.get(r.get("key"))
        if fx and r.get("ccy_chg") is not None:
            out[fx[0]] = r["ccy_chg"]
    for r in (facts.get("fx_analysis") or {}).get("pairs") or []:
        if r.get("ccy_vs_usd") and r["ccy_vs_usd"].get("d1") is not None and of_session(r, facts):
            out[r["key"]] = r["ccy_vs_usd"]["d1"]
    for r in facts.get("fx") or []:
        if r.get("chg") is None or not of_session(r, facts) or "/" not in r.get("name", ""):
            continue
        usd_base = r["name"].startswith("USD/")
        out[r["key"]] = (100 / (1 + r["chg"] / 100) - 100) if usd_base else r["chg"]
    return out


def fx_direction(section, sentence, facts, ctx) -> list[Failure]:
    out = []
    for m in _CCY.finditer(sentence):
        key = _CCY_KEY[int(m.lastgroup[1:])]
        move = ctx["ccy"].get(key)
        if move is None or abs(move) < 0.01:
            continue
        hit = _CCY_AFTER.match(sentence[m.end():]) or _CCY_PRE.search(sentence[:m.start()])
        if not hit:
            continue
        said = 1 if hit.group("up") else -1
        if said * move < 0:
            pair = ctx["rows"].get(key, {})
            out.append(Failure(
                CLAIMS, "fx_direction",
                f"The note says the {m.group(0)} "
                f"{'strengthened' if said > 0 else 'weakened'}; it "
                f"{'fell' if move < 0 else 'rose'} {abs(move):.2f}% against the dollar.",
                section, sentence,
                expected=f"{m.group(0)} {move:+.2f}% against the dollar"
                         + (f" ({pair['name']} {pair['chg']:+.2f}%)" if pair.get("chg") is not None else ""),
                found=hit.group(0).strip(), series=key))
    return out


# ------------------------------------------------- direction with a figure
_VERB_UP = r"rose|gained|added|climbed|advanced|rallied|jumped|up"
_VERB_DOWN = r"fell|lost|slipped|dropped|declined|shed|eased|slid|down|off"
_MOVED = re.compile(rf"^(?:'s)?(?:\s+\([A-Z]+\))?(?:\s+(?:index|also|itself|then|yield))?"
                    rf"\s+(?:(?P<up>{_VERB_UP})|(?P<down>{_VERB_DOWN}))\s+"
                    rf"(?:a |an |by |just |only |another |roughly |about |nearly )?"
                    rf"(?:\w+ )?(?P<n>\d[\d,]*(?:\.\d+)?)\s*(?P<u>%|bp)")


def direction(section, sentence, facts, ctx) -> list[Failure]:
    """"X fell 3.83%" when 3.83 is X's own change and X rose."""
    out = []
    for s, e, key in instruments(sentence):
        r = ctx["rows"].get(key)
        m = _MOVED.match(sentence[e:])
        if not r or not m or r.get("chg") is None or key in ctx["stale"]:
            continue
        n = float(m.group("n").replace(",", ""))
        if abs(abs(r["chg"]) - n) > 0.011 or abs(r["chg"]) < 0.01:
            continue
        said = 1 if m.group("up") else -1
        if said * r["chg"] < 0:
            out.append(Failure(
                CLAIMS, "direction",
                f"The note says {r['name']} {'rose' if said > 0 else 'fell'} {n:g}; "
                f"its change is {r['chg']:+.2f}.", section, sentence,
                expected=f"{r['name']} {r['chg']:+.2f}", found=m.group(0).strip(),
                series=key))
    return out


# ------------------------------------------------------------------ streaks
_ORD = {"second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
        "eighth": 8, "ninth": 9, "tenth": 10}
_CARD = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
         "eight": 8, "nine": 9, "ten": 10}
_N = "|".join(_CARD) + r"|\d{1,2}"
_STREAK = re.compile(
    rf"\b(?P<ord>{'|'.join(_ORD)}|\d{{1,2}}(?:st|nd|rd|th))\s+"
    rf"(?:straight|consecutive|successive|session in a row|day in a row|"
    rf"session running|day running)\b"
    rf"|\b(?P<card>{_N})[- ](?:straight|consecutive|successive)\b"
    rf"|\b(?P<card2>{_N})[- ](?:session|day)\s+(?:(?:winning|losing|up|down)\s+)?"
    rf"(?:streak|run)\b"
    rf"|\b(?P<card3>{_N})\s+(?:up |down )?(?:sessions|days)\s+"
    rf"(?:higher |lower )?(?:in a row|running|into an? (?:up|down|winning|losing) "
    rf"(?:streak|run))", re.I)
_CONTINUES = re.compile(
    r"\b(?:keeps?|kept|still|continue[sd]?(?: to)?)\s+"
    r"(?:(?P<down>selling(?: off)?|falling|sliding|declining|losing|dropping)|"
    r"(?P<up>rising|climbing|rallying|gaining|advancing))\b", re.I)
# A run with no count: "continuing a run of strength", "extending its winning
# streak". The 2 December 2026 note said it of the KOSPI, which has no
# streak data in the pack.
_RUN_ON = re.compile(
    r"\b(?:extend\w*|continu\w*|prolong\w*)\s+(?:its|their|a|the)\s+"
    r"(?:(?P<up>winning|rising)\s+|(?P<down>losing|falling)\s+)?(?:streak|run)"
    r"(?:\s+of\s+(?:(?P<up2>strength|gains)|(?P<down2>weakness|losses|declines)))?\b",
    re.I)
_SNAPPED = re.compile(r"\b(?:snapp?ed|broke|ended|halted)\b[^.;]{0,50}?\b(?:streak|run)\b", re.I)
_PRIOR_RUN = re.compile(r"\b(?:prior|previous|preceding|preceded|follow(?:s|ed|ing)|"
                        r"after|before|"
                        r"earlier|snapp?ed|snapping|broke|breaking|ended|ending|"
                        r"halted|halting)\b", re.I)
_GAIN = re.compile(r"\b(?:gains?|rises?|advances?|up|higher|winning|positive|rally|"
                   r"rallies|increases?)\b", re.I)
_LOSS = re.compile(r"\b(?:declines?|falls?|loss(?:es)?|losing|down|lower|drops?|"
                   r"negative|slides?|fell|selling)\b", re.I)


def _count(m) -> int:
    word = (m.group("ord") or m.group("card") or m.group("card2") or m.group("card3")).lower()
    return _ORD.get(word) or _CARD.get(word) or int(re.sub(r"\D", "", word))


def _subject(sentence: str, pos: int, earlier: list[str]):
    """The instrument a phrase at pos is about: the one named last before it
    ("the former" and "the latter" pick the first and the last of the
    sentence), else the last one named earlier in the paragraph."""
    found = instruments(sentence)
    lead = sentence[:pos]
    if found and re.search(r"\bthe former\b[^,;.]*$", lead):
        return found[0][2]
    got = _before(found, pos)
    if got:
        return got[2]
    for prev in reversed(earlier):
        f = instruments(prev)
        if f:
            return f[-1][2]
    return None


def streaks(section, sentence, facts, ctx) -> list[Failure]:
    out, tech = [], ctx["tech"]

    def fail(key, message, expected, found):
        out.append(Failure(CLAIMS, "streak", message, section, sentence,
                           expected=expected, found=found, series=key or ""))

    def name(key):
        return (tech.get(key) or ctx["rows"].get(key) or {}).get("name", key)

    for m in _STREAK.finditer(sentence):
        key = _subject(sentence, m.start(), ctx["earlier"])
        if key is None:
            continue
        n = _count(m)
        if key not in tech:
            fail(key, f"The pack has no streak_sessions for {name(key)}: a run of "
                 f"{n} sessions cannot be stated.", "no streak claim", m.group(0))
            continue
        run = tech[key]["streak_sessions"]
        # The run's own words first ("a 4-session losing streak"): the words
        # around it may be another move's. On 9 December 2026 "its single
        # session higher follows a 4-session losing streak" was read as a
        # run of 4 up, and the note was held after two rewrites.
        near = sentence[max(0, m.start() - 30):m.end() + 30]
        said = (1 if _GAIN.search(m.group(0)) else -1 if _LOSS.search(m.group(0))
                else 1 if _GAIN.search(near) else -1 if _LOSS.search(near) else 0)
        # True of another instrument named before it: the nearest name is
        # not always the subject, so the claim stands.
        others = [tech[k]["streak_sessions"] for _, _, k in instruments(sentence)
                  if _ < m.start() and k in tech and k != key]
        if any(abs(r) == n and not (said and said * r < 0) for r in others):
            continue
        # "a seventh straight gain that followed a two-session losing streak":
        # the run before this one, which the pack carries too.
        prior = tech[key].get("prior_streak_sessions")
        if (prior is not None and abs(prior) == n and not (said and said * prior < 0)
                and _PRIOR_RUN.search(sentence[max(0, m.start() - 40):m.end() + 40])):
            continue
        if abs(run) != n or (said and said * run < 0):
            fail(key, f"The note gives {name(key)} a run of {n} sessions"
                 f"{' up' if said > 0 else ' down' if said < 0 else ''}; "
                 f"streak_sessions is {run:+d}.", f"streak_sessions = {run:+d}", m.group(0))
    for m in _CONTINUES.finditer(sentence):
        key = _subject(sentence, m.start(), ctx["earlier"])
        # "if credit keeps falling", "a session where the VIX keeps falling
        # would be": a condition, not a report.
        if key is None or re.search(r"\b(?:if|whether|unless|should|would)\b", sentence, re.I):
            continue
        said = 1 if m.group("up") else -1
        if key not in tech:
            fail(key, f"The pack has no streak_sessions for {name(key)}: "
                 f"\"{m.group(0)}\" cannot be stated.", "no streak claim", m.group(0))
        elif tech[key]["streak_sessions"] * said < 2:
            run = tech[key]["streak_sessions"]
            fail(key, f"\"{m.group(0)}\" needs at least two sessions the same way; "
                 f"{name(key)} has streak_sessions = {run:+d}.",
                 f"streak_sessions = {run:+d}", m.group(0))
    for m in _RUN_ON.finditer(sentence):
        key = _subject(sentence, m.start(), ctx["earlier"])
        if key is None:
            continue
        said = 1 if m["up"] or m["up2"] else -1 if m["down"] or m["down2"] else 0
        run = (tech.get(key) or {}).get("streak_sessions")
        if run is None:
            fail(key, f"The pack has no streak_sessions for {name(key)}: "
                 f"\"{m.group(0)}\" cannot be stated.", "no streak claim", m.group(0))
        elif abs(run) < 2 or (said and said * run < 0):
            fail(key, f"\"{m.group(0)}\" needs a run of at least two sessions"
                 f"{' up' if said > 0 else ' down' if said < 0 else ''}; "
                 f"{name(key)} has streak_sessions = {run:+d}.",
                 f"streak_sessions = {run:+d}", m.group(0))
    for m in _SNAPPED.finditer(sentence):
        key = _subject(sentence, m.start(), ctx["earlier"])
        if key is None:
            continue
        t = tech.get(key) or {}
        run, prior = t.get("streak_sessions"), t.get("prior_streak_sessions")
        if run is None or prior is None:
            fail(key, f"The pack does not say what run {name(key)} had before this "
                 f"session: a broken streak cannot be stated.",
                 f"streak_sessions = {run:+d}" if run is not None else "no streak data",
                 m.group(0))
        elif abs(run) != 1 or abs(prior) < 2 or run * prior > 0:
            fail(key, f"{name(key)} did not break a streak: the run before this "
                 f"session was {prior:+d} and the current one is {run:+d}.",
                 f"prior_streak_sessions = {prior:+d}, streak_sessions = {run:+d}",
                 m.group(0))
    return out


# ----------------------------------------------------------------- rankings
_GLOBAL = re.compile(r"\b(?:anywhere|in the world|worldwide|global set|"
                     r"of any (?:market|index|region)|(?:across|in) (?:all|every|any) (?:regions?|markets?)|"
                     r"any region)\b",
                     re.I)
_REGIONAL = re.compile(r"\b(?:regional|region|regionwide|in Asia|in Europe|Asian|"
                       r"European|hemisphere)\b", re.I)
_LED_BY = re.compile(r"\bled by\b", re.I)
_LOCAL_SCOPE = re.compile(r"(?:\bthe US's|\bamong (?:the )?US\b|\bin the US\b|"
                          r"\bUS (?:indices|benchmarks|print)|\bEurope's|\bAsia's|"
                          r"\bregion's|\bin (?:Europe|Asia)\b)", re.I)
_LED = re.compile(r"^(?:'s)?(?:\s+\w+)?\s+led\b")
_SUPER = re.compile(
    r"\b(?:(?P<max>best|strongest|standout|top performer|biggest gain(?:er)?|largest gain(?:er)?|"
    r"sharpest|highest)"
    r"|(?P<min>worst|weakest|laggard|lagged|biggest (?:decline|loss|loser)|lowest)"
    r"|(?P<wide>widest|largest|biggest|deepest)"
    r"|(?P<tight>tightest|narrowest|closest|smallest))\b", re.I)
_OVER_TIME = re.compile(
    r"\b(?:since|in recent|in (?:\w+ )?(?:days|weeks|months|years)|this (?:year|month|"
    r"quarter|week)|of the (?:year|month|quarter|week)|year to date|on record|"
    r"so far)\b", re.I)
_RANKED_NOUN = (r"(?:premium|discount|spread|gap|moves?|gains?|declines?|loss(?:es)?|"
                r"drops?|rises?|advances?|falls?|correlation)\b")
_TOP_N = re.compile(rf"\b(?:the )?(?P<n>{'|'.join(_CARD)})\s+$", re.I)
_TECH_FIELDS = ("vs_ma50_pct", "vs_ma200_pct", "from_high52_pct", "from_low52_pct")


def _equity_rows(facts: dict, blocks=EQUITY_BLOCKS) -> dict[str, dict]:
    return {r["key"]: r for b in blocks for r in facts.get(b) or []
            if r.get("chg") is not None and of_session(r, facts)}


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _rank(values: dict[str, float], key: str, largest: bool) -> int:
    """1 + the number of strictly better values: indices tied on the figure
    share a rank. The 17 December 2026 note called the SMI and the BEL 20
    (+0.17% each) the weakest in Europe and was told the BEL 20 was 2nd."""
    v = values[key]
    return 1 + sum(1 for x in values.values() if (x > v if largest else x < v))


def _fields(key: str, facts: dict, ctx) -> list[tuple[str, float, dict[str, float]]]:
    """(field, the instrument's value, {key: value} for its table) for every
    figure of the instrument a superlative could be about."""
    out = []
    block = _BLOCK_OF.get(key)
    if block in EQUITY_BLOCKS and key in ctx["equity"]:
        out.append(("chg", ctx["equity"][key]["chg"], {"block": block}))
    usd = ctx["usd"]
    if key in usd:
        out.append(("chg_usd", usd[key]["chg_usd"], {"block": block}))
    if key in ctx["tech"]:
        out += [(f, ctx["tech"][key][f], {"block": block}) for f in _TECH_FIELDS
                if ctx["tech"][key].get(f) is not None]
    name = ctx["rows"].get(key, {}).get("name")
    corr = facts.get("spx_correlation_60d") or {}
    if name in corr:
        out.append(("spx_correlation_60d", corr[name], {}))
    return out


def _table(field: str, key: str, facts: dict, ctx, world: bool, regional: bool,
           indices: bool = False) -> dict[str, float]:
    block = _BLOCK_OF.get(key)
    same = lambda k: world or _BLOCK_OF.get(k) == block     # noqa: E731
    if field == "chg":
        return {k: r["chg"] for k, r in ctx["equity"].items() if same(k)}
    if field == "chg_usd":
        return {k: r["chg_usd"] for k, r in ctx["usd"].items() if same(k)}
    if field == "spx_correlation_60d":
        names = {r.get("name"): k for k, r in ctx["rows"].items()}
        return {names.get(n, n): v for n, v in (facts.get("spx_correlation_60d") or {}).items()}
    return {k: t[field] for k, t in ctx["tech"].items() if t.get(field) is not None
            and (not regional or _BLOCK_OF.get(k) == block)
            and (not indices or _BLOCK_OF.get(k) in EQUITY_BLOCKS)}


_ORDINAL_BEFORE = re.compile(r"\b(second|third|fourth|fifth|2nd|3rd|4th|5th)[- ]+$", re.I)


def rankings(section, sentence, facts, ctx) -> list[Failure]:
    out, found, figs = [], instruments(sentence), figures(sentence)
    world, regional = bool(_GLOBAL.search(sentence)), bool(_REGIONAL.search(sentence))

    def fail(key, message, expected, found_):
        out.append(Failure(CLAIMS, "ranking", message, section, sentence,
                           expected=expected, found=found_, series=key))

    def check_leaders(keys, phrase):
        keys = [k for k in dict.fromkeys(keys) if k in ctx["equity"]]
        if not keys or len({_BLOCK_OF[k] for k in keys}) > 1 and not world:
            return
        table = {k: r["chg"] for k, r in ctx["equity"].items()
                 if world or _BLOCK_OF.get(k) == _BLOCK_OF[keys[0]]}
        falling = all(ctx["equity"][k]["chg"] < 0 for k in keys)
        for k in keys:
            rank = _rank(table, k, largest=not falling)
            if rank > len(keys):
                fail(k, f"{ctx['equity'][k]['name']} is named as leading; it was "
                     f"{_ordinal(rank)} of {len(table)} by session change.",
                     f"{_ordinal(rank)} of {len(table)} ({ctx['equity'][k]['chg']:+.2f}%)",
                     phrase)

    for m in _LED_BY.finditer(sentence):
        # "led by the FTSE MIB's +2.04%, and the STOXX 600 broke a losing
        # streak": the list of leaders ends where a new clause starts
        # (17 December 2026).
        stop = re.search(r";|\.(?!\d)|, with | and with |, and | while | whereas | but | trailing ",
                         sentence[m.end():])
        end = m.end() + (stop.start() if stop else len(sentence))
        named = [k for s, e, k in found if m.end() <= s < end]
        # Only a list made of equity indices alone is a ranking of indices.
        if named and all(_BLOCK_OF.get(k) in EQUITY_BLOCKS for k in named):
            check_leaders(named, sentence[m.start():end].strip())
    for s, e, key in found:
        if _LED.match(sentence[e:]) and _BLOCK_OF.get(key) in EQUITY_BLOCKS:
            check_leaders([key], sentence[s:e] + " led")

    for m in _SUPER.finditer(sentence):
        # "lagged the index by 0.4 points" and "has lagged by 2.46%" compare
        # two things, they rank none.
        # "the sharpest bounce in recent memory" ranks days, not instruments.
        # "its largest components" is about something else.
        after = sentence[m.end():]
        if (re.match(r"lagged\s+(?:the|its|behind|a|by)\b", sentence[m.start():], re.I)
                or _OVER_TIME.search(after)
                or ((m.group("wide") or m.group("tight"))
                    and not re.match(r"(?:\s+[\w-]+){0,2}?\s+" + _RANKED_NOUN, after, re.I))):
            continue
        floor = _clause_start(sentence, m.start())
        top = _TOP_N.search(sentence[:m.start()])
        named = [k for s, e, k in found if floor <= s < m.start()
                 and k in ctx["equity"]]
        plural = re.match(r"\s+(?:\w+\s+)?(?:moves|gains|declines|losses|performers|"
                          r"gainers|losers|advances|rallies|falls)\b", sentence[m.end():])
        if not top and plural and len(named) > 1:
            if not m.group("min"):
                check_leaders(named, m.group(0) + plural.group(0))
            continue
        if top:         # "the two largest moves": every index named before it
            table = {k: abs(r["chg"]) for k, r in ctx["equity"].items()
                     if world or _BLOCK_OF.get(k) == _BLOCK_OF.get(named[0] if named else "")}
            for k in named:
                rank = _rank(table, k, largest=True)
                if len(named) == _CARD[top.group("n").lower()] and rank > len(named):
                    fail(k, f"{ctx['equity'][k]['name']} is named among the "
                         f"{top.group('n')} {m.group(0)}; it was {_ordinal(rank)} of "
                         f"{len(table)}.", f"{_ordinal(rank)} of {len(table)}",
                         f"{top.group('n')} {m.group(0)}")
            continue
        # "the Nordics led, OMX up 0.81%, while the periphery lagged": a new
        # clause after "while", "whereas" or "but" has its own subject, and
        # when no instrument is named in it the superlative is not about one
        # named before (check run of 3 December 2026).
        turn = [t.end() for t in re.finditer(
            r"\b(?:while|whereas|but)\s+(?=(?:the|a|an|its|their|most|many|some|other)\b)",
            sentence[:m.start()], re.I)]
        subject = _before(found, m.start(), max([floor] + turn)) or (
            None if turn else _before(found, m.start()))
        if not subject:
            continue
        key = subject[2]
        # A superlative on the spread over a sovereign is read from the
        # spreads table.
        if key in ctx["spread_of"] and re.search(r"\bspread\b", sentence, re.I):
            table = {k: abs(v["bp"]) for k, v in ctx["spread_of"].items()}
            largest = bool(m.group("wide") or m.group("max"))
            rank = _rank(table, key, largest)
            if rank != 1:
                fail(key, f"The spread over {ctx['rows'].get(key, {}).get('name', key)} "
                     f"is called the {m.group(0)}; it is {_ordinal(rank)} of {len(table)}.",
                     f"{_ordinal(rank)} of {len(table)} ({ctx['spread_of'][key]['bp']}bp)",
                     m.group(0))
            continue
        fields = _fields(key, facts, ctx)
        # "the Nasdaq 100's +4.39% the best in any region globally and the
        # S&P MidCap 400's +1.66% the US's weakest print": the global scope
        # of one clause is not the scope of a superlative qualified as its
        # own market's (17 December 2026).
        local = _LOCAL_SCOPE.search(sentence[max(floor, m.start() - 30):m.end() + 30])
        world = bool(_GLOBAL.search(sentence)) and not local
        picture = bool(re.match(r"\s+technical picture", sentence[m.end():], re.I))
        if picture:
            # "The weakest technical picture": the worst on every technical
            # figure the sentence quotes for it.
            for f, value, _ in fields:
                if f not in _TECH_FIELDS or not any(abs(abs(v) - abs(value)) < 0.011 for _, v in figs):
                    continue
                table = _table(f, key, facts, ctx, world, regional)
                rank = _rank(table, key, largest=bool(m.group("max")))
                if rank != 1:
                    worse = sorted(table, key=lambda k: table[k], reverse=bool(m.group("max")))[0]
                    fail(key, f"{ctx['tech'][key]['name']} is called the {m.group(0)} "
                         f"technical picture; on {f} {ctx['tech'][worse]['name']} is "
                         f"{'better' if m.group('max') else 'worse'}.",
                         f"{ctx['tech'][worse]['name']} {f} = {table[worse]}, "
                         f"{ctx['tech'][key]['name']} = {value}", m.group(0) + " technical picture")
            continue
        # The figure the superlative is about: the nearest one in the
        # sentence that is one of the instrument's own.
        near = sorted(figs, key=lambda x: (abs(x[0] - m.start()) + (0 if x[0] < m.start() else 40)))
        hit = next(((f, value) for _, v in near for f, value, _ in fields
                    if abs(abs(v) - abs(value)) < 0.011), None)
        if not hit:
            continue
        field, value = hit
        indices = (_BLOCK_OF.get(key) in EQUITY_BLOCKS
                   and bool(re.search(r"\bind(?:ex|ices)\b", sentence, re.I)))
        table = _table(field, key, facts, ctx, world, regional, indices)
        if key not in table or len(table) < 2:
            continue
        gap = bool(m.group("wide") or m.group("tight")) and field != "spx_correlation_60d"
        ranked = {k: abs(v) for k, v in table.items()} if gap else table
        largest = bool(m.group("max") or m.group("wide")
                       or (m.group("tight") and field == "spx_correlation_60d"))
        if field == "spx_correlation_60d" and m.group("min"):
            largest = False
        rank = _rank(ranked, key, largest)
        # "the second worst in the group": the rank the sentence gives it.
        # The 10 December 2026 note was held on "the SMI ... the second worst,
        # behind OMX Stockholm 30", which was true.
        said = _ORDINAL_BEFORE.search(sentence[:m.start()])
        want = (_ORD.get(said.group(1).lower()) or int(re.sub(r"\D", "", said.group(1)))
                if said else 1)
        if rank != want:
            first = sorted(ranked, key=lambda k: ranked[k], reverse=largest)[0]
            label = lambda k: ctx["rows"].get(k, {}).get("name") or ctx["tech"].get(k, {}).get("name", k)  # noqa: E731
            called = f"{said.group(0).strip()} {m.group(0)}" if said else m.group(0)
            fail(key, f"{label(key)} is called the {called} on {field}; it is "
                 f"{_ordinal(rank)} of {len(table)}, behind {label(first)}.",
                 f"{label(first)} {field} = {table[first]}, {label(key)} = {value}",
                 m.group(0))
    return out


# --------------------------------------------------------------- membership
_EXTREMES = re.compile(r"\bextremes?\s+(?:table|list)\b", re.I)
_AT_EXTREME = re.compile(
    r"\b(?:at|to|hit|hits|hitting|printed|printing|made|making|set|setting|reached|"
    r"touched|pushed to)\s+(?:a |an |its |another |their )?(?:fresh |new )?"
    r"(?:52-week|one-year|1-year|12-month)\s+(?P<side>high|low)s?\b"
    r"|\ba (?:fresh|new) (?:52-week|one-year|1-year|12-month)\s+(?P<side2>high|low)\b"
    r"|\ba (?:fresh|new) (?P<side3>high|low)\b(?! for the (?:day|session|week|month))"
    r"|\b(?P<series>highest|lowest) (?:close |level |print |reading )?(?:in|of) the series\b",
    re.I)
_FOR_PAIR = re.compile(r"^\s+(?:for|in|on) (?:the )?(?P<pair>[A-Z]{3}/[A-Z]{3})\b")
# An instrument is at its 52-week high or low only when its close is that
# close: no distance is allowed (it was 0.5% until 2 December 2026).
EXTREME_TOL = 0.0
# "Gold rose even as the dollar closed at a 52-week high": the dollar on its
# own is the dollar index, not the instrument named before it.
_THE_DOLLAR = re.compile(r"\b(?:the|US) dollar\b(?! index)", re.I)


def membership(section, sentence, facts, ctx) -> list[Failure]:
    out = []
    ext = facts.get("extremes") or {}
    highs, lows = set(ext.get("highs") or []), set(ext.get("lows") or [])
    found = instruments(sentence)
    if _EXTREMES.search(sentence):
        for key in dict.fromkeys(k for _, _, k in found):
            name = ctx["rows"].get(key, {}).get("name")
            if name and name not in highs | lows:
                out.append(Failure(
                    CLAIMS, "extremes",
                    f"{name} is placed in the extremes table; it is not in it.",
                    section, sentence,
                    expected=f"highs: {sorted(highs)}; lows: {sorted(lows)}",
                    found=name, series=key))
    found = sorted(found + [(m.start(), m.end(), "dxy")
                            for m in _THE_DOLLAR.finditer(sentence)])
    for m in _AT_EXTREME.finditer(sentence):
        side = (m.group("side") or m.group("side2") or m.group("side3") or "").lower()
        if m.group("series"):
            side = "high" if m.group("series").lower() == "highest" else "low"
        # "a 52-week low for USD/CHF": the pair named right after is the
        # subject, and its own high or low is meant, not its currency's.
        pair = _FOR_PAIR.match(sentence[m.end():])
        if pair:
            key = next((k for s_, e_, k in instruments(sentence[m.end():])
                        if s_ == pair.start("pair")), None)
            name = ctx["rows"].get(key, {}).get("name")
            if name and name not in (highs if side == "high" else lows):
                out.append(Failure(
                    CLAIMS, "extremes",
                    f"{name} is said to be at a 52-week {side}; the pack does not "
                    f"have the pair there.", section, sentence,
                    expected=f"extremes.{side}s: {sorted(highs if side == 'high' else lows)}",
                    found=m.group(0) + sentence[m.end():m.end() + pair.end()], series=key))
            continue
        subject = _before(found, m.start())
        if not subject:
            continue
        key = subject[2]
        name = ctx["rows"].get(key, {}).get("name")
        t = ctx["tech"].get(key) or {}
        dist = t.get("from_high52_pct" if side == "high" else "from_low52_pct")

        def there(k):
            f = "from_high52_pct" if side == "high" else "from_low52_pct"
            # The unrounded distance where the pack has it: -0.004% shows as
            # 0.00 and is not the high.
            d = (((facts.get("calc") or {}).get("technicals") or {}).get(k)
                 or ctx["tech"].get(k) or {}).get(f)
            return (ctx["rows"].get(k, {}).get("name") in (highs if side == "high" else lows)
                    or (d is not None and abs(d) <= EXTREME_TOL))

        # "USD/CNY eased even as the dollar index climbed, and the pair sits
        # at a 52-week low": the nearest name is not always the subject. The
        # claim stands if it is true of any instrument named before it.
        ok = any(there(k) for _, _, k in found if _ < m.start())
        # "the 10-year TIPS yield, which closed at a 52-week high": a row
        # with no alias, named as the extremes list names it. "The euro and
        # sterling printed 52-week lows": a currency is read from its pair,
        # and its low is the high of a pair quoted as USD/XXX.
        at = highs if side == "high" else lows
        other = lows if side == "high" else highs
        ok = ok or any(n.lower() in sentence.lower() for n in at)
        for c in _CCY.finditer(sentence[:m.start()]):
            pair = _CCY_KEY[int(c.lastgroup[1:])]
            ok = ok or (ctx["rows"].get(pair, {}).get("name")
                        in (other if pair.startswith("usd") else at))
        if name and not ok:
            out.append(Failure(
                CLAIMS, "extremes",
                f"{name} is said to be at a 52-week {side}; the pack does not have it there.",
                section, sentence,
                expected=(f"{dist:+.2f}% from its 52-week {side}" if dist is not None
                          else f"not in extremes.{side}s"),
                found=m.group(0), series=key))
    return out


# ------------------------------------------------------------- dollar terms
_IN_DOLLARS = re.compile(r"\bdollar terms\b|\bin dollars\b|\bdollar-based\b|"
                         r"\bdollar (?:investor|holder|return)\b|\bfor a dollar\b", re.I)
_WORSE = re.compile(r"\blost (?:further|more)\b|\bfell (?:further|more)\b|"
                    r"\b(?:worse|deeper|bigger loss|larger loss) in dollar|"
                    r"\bturned negative\b|\blost ground for a dollar\b|"
                    r"\binto a dollar loss\b", re.I)
_BETTER = re.compile(r"\bfurther ahead\b|\bamplified\b|\badding to local gains\b|"
                     r"\b(?:bigger|better|more|higher) in dollar|"
                     r"\blifted (?:its|their) dollar return\b", re.I)


def dollar_terms(section, sentence, facts, ctx) -> list[Failure]:
    out = []
    if not _IN_DOLLARS.search(sentence):
        return out
    found = [x for x in instruments(sentence) if x[2] in ctx["usd"]]
    for rx, worse in ((_WORSE, True), (_BETTER, False)):
        for m in rx.finditer(sentence):
            subject = _before(found, m.start())
            if not subject:
                continue
            r = ctx["usd"][subject[2]]
            if (r["chg_usd"] < r["chg_local"]) != worse and r["chg_usd"] != r["chg_local"]:
                out.append(Failure(
                    CLAIMS, "dollar_terms",
                    f"The note says {r['name']} did {'worse' if worse else 'better'} "
                    f"in dollars than locally; chg_usd is {r['chg_usd']:+.2f}% against "
                    f"chg_local {r['chg_local']:+.2f}%.", section, sentence,
                    expected=f"chg_usd {r['chg_usd']:+.2f}% "
                             f"{'>' if r['chg_usd'] > r['chg_local'] else '<'} "
                             f"chg_local {r['chg_local']:+.2f}%",
                    found=m.group(0), series=subject[2]))
    return out


# ------------------------------------------------------------- correlations
_TODAY = re.compile(r"\b(?:today|on the day|this session|the session's|intraday)\b", re.I)


def correlations(section, sentence, facts, ctx) -> list[Failure]:
    if not re.search(r"correlat", sentence, re.I):
        return []
    values = {round(v, 2) for v in (facts.get("spx_correlation_60d") or {}).values()}
    cited = [v for _, v in figures(sentence) if round(v, 2) in values and "." in f"{v}"]
    if not cited or re.search(r"\b60\b|60-", sentence):
        return []
    window_stated = any(re.search(r"correlat", s, re.I) and re.search(r"\b60\b|60-", s)
                        for s in ctx["earlier"])
    if _TODAY.search(sentence) or not window_stated:
        return [Failure(
            CLAIMS, "correlation",
            "A correlation is quoted without its window"
            + (" and tied to today" if _TODAY.search(sentence) else "")
            + ": the pack only has correlations over the trailing 60 sessions.",
            section, sentence, expected="described as a 60-session correlation",
            found=", ".join(f"{v:g}" for v in cited))]
    return []


# ------------------------------------------------------------------ spreads
_SPREAD_MOVE = re.compile(
    r"\b(?:(?P<narrow>narrow(?:ed|ing|s)|compress(?:ed|ing|es)|flatten(?:ed|ing|s))"
    r"|(?P<widen>widen(?:ed|ing|s)|steepen(?:ed|ing|s))"
    r"|(?P<in>in (?:by )?(?=\d+(?:\.\d+)?\s*(?:bp|basis)))"
    r"|(?P<out>out (?:by )?(?=\d+(?:\.\d+)?\s*(?:bp|basis))))", re.I)
_SLOPE = re.compile(r"\b(?P<s>2s10s|5s30s|3m10y)\b|(?P<m>3-month to 10-year)", re.I)


def spreads(section, sentence, facts, ctx) -> list[Failure]:
    """"Narrowing" is the spread moving toward zero: for a negative spread, a
    negative delta is a widening."""
    out = []
    subjects = [(s, k, ctx["spread_of"][k]) for s, _, k in instruments(sentence)
                if k in ctx["spread_of"]]
    cur = facts.get("curve") or {}
    for m in _SLOPE.finditer(sentence):
        name = (m.group("s") or "3m10y").lower()
        if isinstance(cur.get(name), dict):
            subjects.append((m.start(), name, cur[name]))
    if not subjects or not re.search(r"\bspread|\bover\b|\bthrough\b|2s10s|5s30s|3m10y|3-month to", sentence, re.I):
        return out
    for m in _SPREAD_MOVE.finditer(sentence):
        before = [x for x in subjects if x[0] < m.start()]
        if not before:
            continue
        _, key, row = max(before, key=lambda x: x[0])
        if key in ("2s10s", "5s30s", "3m10y"):
            label = key
        else:
            label = f"the Treasury's spread over {ctx['rows'].get(key, {}).get('name', key)}"
            if re.search(r"flatten|steepen", m.group(0), re.I):
                continue
        said_narrow = bool(m.group("narrow") or m.group("in"))
        delta, bp = row.get("delta"), row.get("bp")
        if delta is None:
            out.append(Failure(
                CLAIMS, "spread_direction",
                f"The note gives a direction to {label}; the pack has no change for "
                f"it on the session (its yields are dated {row.get('as_of', 'another day')}).",
                section, sentence, expected="no direction stated", found=m.group(0).strip(),
                series=key))
        elif delta and bp and (delta * bp < 0) != said_narrow:
            was = bp - delta
            out.append(Failure(
                CLAIMS, "spread_direction",
                f"The note says {label} {'narrowed' if said_narrow else 'widened'}; it "
                f"went from {was:.1f}bp to {bp:.1f}bp, which is "
                f"{'wider' if abs(bp) > abs(was) else 'narrower'}.", section, sentence,
                expected=f"delta {delta:+.1f}bp on a spread of {bp:.1f}bp: "
                         f"{'narrowing' if delta * bp < 0 else 'widening'}",
                found=m.group(0).strip(), series=key))
    return out


# ------------------------------------------------- bonds not of the session
_MONTHS = list(_cal.month_name)[1:]
_BOND_GROUPS = {
    "treasury": re.compile(
        r"Treasury curve|Treasury yields?|\bthe curve\b|\bcurve (?:shift|twist)|"
        r"2s10s|5s30s|3m10y|\b(?:1|2|3|5|7|10|20|30)-year (?:Treasury )?yields?\b|"
        r"\b(?:2|5|10|30)-year (?:rose|fell|sits|sat|is|at|up|down|holding|held)\b|"
        r"\b(?:2|5|10|30)-year Treasury\b|twist-(?:flatten|steepen)\w*|"
        r"(?:bull|bear) (?:flatten|steepen)\w*", re.I),
    "breakevens": re.compile(r"breakevens?\b|5y5y", re.I),
    # Its own group: on 2 December 2026 the breakevens were of the session and
    # the TIPS yield of the day before, and the note dated all four 1 December.
    "real": re.compile(r"\bTIPS\b|\breal (?:10-year )?yields?\b", re.I),
}
_BOND_MOVE = re.compile(
    r"\b(?:rose|fell|rising|falling|shift\w*|flatten\w*|steepen\w*|higher|lower|eased|"
    r"climb\w*|widen\w*|narrow\w*|compress\w*|up|down|slipped|jumped|backed up)\b", re.I)
_BOND_KEYS = {"treasury": ("ust2y", "ust5y", "ust10y", "ust30y", "ust3m"),
              "breakevens": ("be5y", "be10y", "fwd5y5y"), "real": ("real10y",)}
_BOND_LABEL = {"treasury": "Treasury yields", "breakevens": "breakevens",
               "real": "real yields"}


def date_stated(text: str, day: dt.date) -> bool:
    """Does the text name the day: its date in any usual form, or its weekday."""
    month = _MONTHS[day.month - 1]
    forms = (rf"\b{day.day}(?:st|nd|rd|th)? (?:of )?{month[:3]}\w*\b",
             rf"\b{month[:3]}\w*\.? {day.day}(?:st|nd|rd|th)?\b",
             rf"\b{day.isoformat()}\b", rf"\b{_cal.day_name[day.weekday()]}(?:'s)?\b")
    return any(re.search(f, text) for f in forms)


def bond_dates(section, paragraph, facts, ctx) -> list[Failure]:
    """A paragraph that quotes a yield not printed for the session names the
    date it is from."""
    out, session = [], facts["date"]

    def check(label, keys, hit):
        dates = sorted({row_date(ctx["rows"][k]) for k in keys
                        if k in ctx["rows"] and k in ctx["stale"]
                        and row_date(ctx["rows"][k])})
        if not dates:
            return
        day = dt.date.fromisoformat(dates[-1])
        if not date_stated(paragraph, day):
            out.append(Failure(
                CLAIMS, "bond_date",
                f"The paragraph quotes {label} (\"{hit}\"), whose data is from "
                f"{day:%A} {day.isoformat()}, not from the {session} session, and "
                f"does not say so.", section, paragraph,
                expected=f"the date stated: {day:%A} {day.day} {day:%B}",
                found="no date given", series=keys[0]))

    # Quoting is a figure or a move: "yields stay near their highs" is neither.
    for sentence in sentences(paragraph):
        if not (figures(sentence) or _BOND_MOVE.search(sentence)):
            continue
        for group, rx in _BOND_GROUPS.items():
            m = rx.search(sentence)
            # "The front of the curve" in a paragraph on the VIX is its own
            # term structure: a bare "curve" needs rates around it.
            if m and "curve" in m.group(0).lower() and "treasury" not in m.group(0).lower() \
                    and not re.search(r"Treasur|yield|2s10s|5s30s|3m10y|\b\d+-year\b",
                                      sentence, re.I):
                continue
            if m:
                check(_BOND_LABEL[group],
                      [k for k in _BOND_KEYS[group] if k in ctx["stale"]]
                      or _BOND_KEYS[group], m.group(0))
        for s, e, key in instruments(sentence):
            if key in SOVEREIGN_BY_NAME.values() and key in ctx["stale"]:
                check(f"the {ctx['rows'].get(key, {}).get('name', key)} yield", [key],
                      sentence[s:e])
    seen, uniq = set(), []
    for f in out:
        if f.expected + f.message not in seen:
            seen.add(f.expected + f.message)
            uniq.append(f)
    return uniq


# ------------------------------------------------------------ closed markets
_CLOSED = re.compile(r"^(?:'s)?(?:\s+\w+){0,3}?\s+(?:did not trade|was closed|were closed|"
                     r"closed for (?:a|the) holiday|did not open|did not print|"
                     r"had no (?:print|session)|did not report)\b", re.I)


def closed_markets(section, sentence, facts, ctx) -> list[Failure]:
    out = []
    status = facts.get("series_status") or {}
    for s, e, key in instruments(sentence):
        if not _CLOSED.match(sentence[e:]) or key not in ctx["rows"]:
            continue
        st = status.get(key) or {}
        shut = st.get("market_status") in ("holiday", "closed")
        why = st.get("data_status")
        if key not in ctx["stale"] or not shut:
            out.append(Failure(
                CLAIMS, "closed_market",
                f"The note says {ctx['rows'][key]['name']} did not trade; "
                + ("it printed for the session." if key not in ctx["stale"] else
                   f"its market was open and the print is missing ({why})."),
                section, sentence,
                expected="printed" if key not in ctx["stale"] else f"no print: {why}",
                found=_CLOSED.match(sentence[e:]).group(0).strip(), series=key))
    return out


# ----------------------------------------------------------------- calendar
_CLOCK = re.compile(r"\b(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?\s*(?P<ap>am|pm|a\.m\.|p\.m\.)"
                    r"|\b(?P<h24>\d{1,2}):(?P<m24>\d{2})\b(?!\s*(?:am|pm))", re.I)
_WEEKDAY = re.compile(r"\b(" + "|".join(_cal.day_name) + r")(?:'s)?\b")
_MONTH = re.compile(r"\b(" + "|".join(_MONTHS) + r")\b")
_PERIOD = re.compile(r"\b(" + "|".join(m[:3] for m in _MONTHS) + r")[a-z]*\.? (?:20\d\d)\b")
_AHEAD = re.compile(r"\b(?:watch(?:ing)?|ahead|tomorrow|upcoming|due|next)\b", re.I)
_STOP = {"the", "for", "and", "from", "with", "york", "new", "prior", "est", "eps",
         "inc", "after", "before", "close", "open", "against", "estimated", "earnings",
         "area", "rate", "time", "given", "read", "first", "look", "print"}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z]{3,}", text.lower()) if t not in _STOP}


def _minutes(m) -> int | None:
    if m.group("h24") is not None:
        return int(m.group("h24")) * 60 + int(m.group("m24"))
    h, mm = int(m.group("h")) % 12, int(m.group("m") or 0)
    return (h + (12 if m.group("ap").lower().startswith("p") else 0)) * 60 + mm


def _event_for(text: str, events: list[dict]) -> dict | None:
    words = _tokens(text)
    scored = [(len(words & _tokens(f"{e.get('event', '')}")), e) for e in events]
    best = max(scored, key=lambda x: x[0], default=(0, None))
    return best[1] if best[0] >= 2 or (best[0] == 1 and len(_tokens(best[1]["event"])) <= 2) else None


def calendar(section, sentence, facts, ctx) -> list[Failure]:
    out, events = [], facts.get("calendar") or []

    def fail(check, message, expected, found, event=""):
        out.append(Failure(CLAIMS, check, message, section, sentence,
                           expected=expected, found=found, series=event))

    # A weekday named anywhere is the session's, a calendar event's, or the
    # day a quoted figure is dated. Worked out from the dates, never recalled.
    # Looking ahead, only the calendar's own days will do.
    ahead = section == "watching" or _AHEAD.search(sentence)
    allowed = ctx["calendar_weekdays"] if ahead else ctx["weekdays"]
    for m in _WEEKDAY.finditer(sentence):
        day = m.group(1)
        # A day before the session is the date of an older print ("Monday's
        # close", "as of Friday"), never the day the session's moves happened.
        if (day in allowed and not ahead and day != f"{ctx['session']:%A}"
                and day not in ctx["calendar_only_weekdays"]
                and not m.group(0).endswith("'s")
                and not re.search(r"\b(?:as of|published|dated|from|since|last|on)\s+"
                                  r"(?:\w+\s+)?$", sentence[:m.start()], re.I)
                and not any(k in ctx["stale"] for _, _, k in instruments(sentence))
                and not any(rx.search(sentence) for rx in _BOND_GROUPS.values())):
            fail("weekday", f"The note puts something on {day}; the session is a "
                 f"{ctx['session']:%A}, and {day} is only the date of older prints.",
                 f"the session is {ctx['session']:%A} {ctx['session'].isoformat()}", day)
            continue
        if m.group(1) not in allowed:
            nxt = sorted({e["date"] for e in events if e.get("date")})
            fail("weekday", f"The note names {m.group(1)}; no date in the pack falls on one.",
                 "the session is a " + f"{ctx['session']:%A}"
                 + (f" and the next events are on {dt.date.fromisoformat(nxt[0]):%A} "
                    f"{nxt[0]}" if nxt else ""), m.group(1))
    if not events or (section != "watching" and not _CLOCK.search(sentence)):
        return out
    ev = _event_for(sentence, events)
    if not ev:
        return out
    listed = _CLOCK.search(ev.get("time") or "")
    for m in _CLOCK.finditer(sentence):
        if listed is None:
            fail("calendar_time", f"The note gives a clock time for \"{ev['event']}\"; "
                 f"the calendar has none.", ev.get("time") or "no time", m.group(0), ev["event"])
        elif _minutes(m) != _minutes(listed):
            fail("calendar_time", f"The note gives {m.group(0)} for \"{ev['event']}\"; "
                 f"the calendar says {ev['time']}.", ev["time"], m.group(0), ev["event"])
    period = {p[:3] for p in _PERIOD.findall(ev.get("event") or "")}
    for m in _MONTH.finditer(sentence):
        # "2 December" is a date. Any other month is the period the figure
        # refers to, and it has to be the calendar's.
        dated = (re.search(r"\d{1,2}(?:st|nd|rd|th)?\s+$", sentence[:m.start()])
                 or re.match(r"\s+\d{1,2}\b", sentence[m.end():]))
        if dated or m.group(1)[:3] in period:
            continue
        fail("calendar_period", f"The note ties \"{ev['event']}\" to {m.group(1)}; "
             + (f"the calendar gives its period as {', '.join(sorted(period))}." if period
                else "the calendar gives no reference period for it."),
             ", ".join(sorted(period)) or "no period stated", m.group(1), ev["event"])
    return out


# ------------------------------------------------------------ suspect series
# "both WTI and Brent are marked suspect: we withhold the figures pending
# review" names them to say they are not quoted. Run 258 held the 17
# December 2026 note on that sentence after two rewrites.
_WITHHELD = re.compile(r"\b(?:withh(?:o|e)ld\w*|not quoted|left out|excluded|"
                       r"pending review|could not be (?:confirmed|checked|verified))\b", re.I)


def suspect(section, sentence, facts, ctx) -> list[Failure]:
    out = []
    if _WITHHELD.search(sentence) and not figures(sentence):
        return out
    for s, e, key in instruments(sentence):
        r = ctx["rows"].get(key)
        if r and r.get("suspect"):
            out.append(Failure(
                CLAIMS, "suspect_series",
                f"{r['name']} is marked suspect in the pack and is quoted in the note.",
                section, sentence, expected="not quoted until reviewed",
                found=sentence[s:e], series=key))
    return out[:1]


# ------------------------------------------------- a date and its weekday
_DATED = re.compile(
    r"\b(?P<wd>" + "|".join(_cal.day_name) + r")(?:'s)?(?: close)?,? \(?"
    r"(?P<d>\d{1,2})(?:st|nd|rd|th)? (?P<m>" + "|".join(_MONTHS) + r")\b")


def weekday_dates(section, sentence, facts, ctx) -> list[Failure]:
    """ "Monday's close (1 December)": the date falls on that weekday. The
    note of 2 December 2026 called Tuesday 1 December a Monday four times."""
    out, session = [], ctx["session"]
    for m in _DATED.finditer(sentence):
        month = _MONTHS.index(m["m"]) + 1
        try:    # the year that puts the date nearest the session
            day = min((dt.date(session.year + y, month, int(m["d"])) for y in (-1, 0, 1)),
                      key=lambda d: abs(d - session))
        except ValueError:
            continue
        if _cal.day_name[day.weekday()] != m["wd"]:
            out.append(Failure(
                CLAIMS, "weekday_date",
                f"{day.day} {m['m']} {day.year} is a {day:%A}, not a {m['wd']}.",
                section, sentence, expected=f"{day:%A} {day.day} {m['m']}",
                found=m.group(0)))
    return out


# ---------------------------------------------------- one index ahead of another
_AHEAD_OF = re.compile(r"\b(?P<both>both )?ahead of\b", re.I)
_NOT_TODAY = re.compile(r"\b(?:year|month|week|quarter|ytd|since)\b", re.I)


def ahead_of(section, sentence, facts, ctx) -> list[Failure]:
    """ "IBEX 35 added +0.91%, both ahead of Germany's DAX 40 at +0.95%": the
    index named before rose more on the session than the one named after."""
    if _NOT_TODAY.search(sentence):
        return []
    out, found = [], [f for f in instruments(sentence) if f[2] in ctx["equity"]]
    for m in _AHEAD_OF.finditer(sentence):
        after = [f for f in found if 0 <= f[0] - m.end() <= 25]
        before = [f for f in found if f[1] <= m.start()][-(2 if m["both"] else 1):]
        if not after or not before:
            continue
        b = ctx["equity"][after[0][2]]
        for _, _, key in before:
            a = ctx["equity"][key]
            if key != after[0][2] and a["chg"] <= b["chg"]:
                out.append(Failure(
                    CLAIMS, "ahead_of",
                    f"{a['name']} ({a['chg']:+.2f}%) is said to be ahead of "
                    f"{b['name']} ({b['chg']:+.2f}%) on the session.",
                    section, sentence,
                    expected=f"{a['name']} {a['chg']:+.2f}%, {b['name']} {b['chg']:+.2f}%",
                    found=sentence[m.start():after[0][1]], series=key))
    return out


# ------------------------------------------------------ fact or reading
# The pack holds what happened, not why. A sentence that gives a cause, calls
# a level support or resistance, or names a rotation or a change of regime is
# the desk's reading, and has to say so.
_READING = (
    ("a cause", re.compile(
        r"\bbecause\b|\bdue to\b|\bowing to\b|\bdriven by\b|\bon the back of\b|"
        r"\bthanks to\b|\bin response to\b|\breact(?:ed|ing|s)? to\b|"
        r"\bas (?:investors|traders|buyers|sellers|markets|the market)\b|"
        r"\b(?:helped|hurt|lifted|boosted|pressured|fuell?ed|sparked|triggered|"
        r"prompted|caused|spurred|dragged down|weighed down) by\b|"
        r"\bthe (?:reason|driver|catalyst) (?:was|is|behind)\b", re.I)),
    ("support or resistance", re.compile(
        r"\b(?:found|finds|finding|held|holds|holding|tested|tests|testing|lost|"
        r"broke|breaks|breaking|acts? as|acted as|acting as|is|as|key|first|next|"
        r"major|strong|technical) (?:support|resistance)\b|"
        r"\b(?:support|resistance) (?:at|near|around|level|zone|line|sits|lies|"
        r"comes in|held|gave way)\b", re.I)),
    ("a rotation", re.compile(r"\brotat(?:ion|ions|ed|ing|es?)\b", re.I)),
    ("a change of regime", re.compile(
        r"\bregime\b|\bturning point\b|\binflection\b|"
        r"\btrend (?:change|reversal|has turned|is broken|broke)\b|"
        r"\b(?:structural|secular) (?:shift|change|break)\b|"
        r"\bshift in (?:leadership|trend)\b|\bleadership (?:has )?(?:changed|shifted)\b",
        re.I)),
)
_AS_READING = re.compile(
    r"\bwe (?:read|see|take|think|interpret|view|judge|would read|are reading)\b|"
    r"\b(?:in|on) our (?:reading|read|view)\b|\bour (?:reading|read) (?:is|of)\b|"
    r"\b(?:reads|looks) to us\b|\bto our eye\b|\bread(?:s|ing)? (?:as|is)\b|"
    r"\b(?:desk|reasonable|our) read\b", re.I)


def interpretation(section, sentence, facts, ctx) -> list[Failure]:
    if section == "headline" or _AS_READING.search(sentence):
        return []
    for what, rx in _READING:
        m = rx.search(sentence)
        if m:
            return [Failure(
                CLAIMS, "interpretation",
                f"The sentence states {what} as fact. The fact pack holds what "
                f"moved, not why: write it as the desk's reading.",
                section, sentence,
                expected='marked as a reading: "we read this as", "in our reading", "we see"',
                found=m.group(0))]
    return []


# --------------------------------------------------------------- universals
# "every", "all", "across the board", "uniformly": the claim is about every
# member of a group, so one member the other way is enough to fail it. On
# 3 December 2026 "pressuring every major currency" went out with the won,
# the rand and the yuan up against the dollar, and "every euro-denominated
# index that rose locally still lost ground for a dollar investor" with the
# BEL 20 up 0.11% in dollars.
_ALL = re.compile(r"\b(?:every|all(?! but| of (?:its|their|the day|today))|each)\b"
                  r"|\bacross the board\b|\buniformly\b", re.I)
_UP_WORDS = re.compile(r"\b(?:rose|rise|rising|gained|gains?|advanced|climbed|rallied|"
                       r"higher|firmed|strengthened|stronger|positive|in the green|up)\b", re.I)
_DOWN_WORDS = re.compile(r"\b(?:fell|falling|fall|lost|losing|declined|slid|dropped|"
                         r"lower|weakened|weaker|pressur\w*|weigh\w*|negative|"
                         r"in the red|down|lost ground)\b", re.I)
_UNIVERSAL_GROUPS = (
    ("currencies", re.compile(r"\b(?:every|all|each)\s+(?:of the\s+)?(?:(?P<g>major|G10|"
                              r"emerging(?:-market)?|EM)\s+)?currenc(?:y|ies)\b", re.I)),
    ("euro_indices", re.compile(r"\b(?:every|all|each)\s+(?:of the\s+)?euro-denominated\s+"
                                r"(?:equity\s+|stock\s+)?(?:ind(?:ex|ices)|benchmarks?|markets?)", re.I)),
    ("sectors", re.compile(r"\b(?:every|all|each)\s+(?:of the\s+)?(?:\w+\s+)?sectors?\b"
                           r"|\bsectors?\b[^.;]*\b(?:across the board|uniformly)\b", re.I)),
    ("curve", re.compile(r"\b(?:every|all|each)\s+(?:of the\s+)?(?:tenors?|maturities|"
                         r"points on the curve)\b|\b(?:yields|curve)\b[^.;]*\b(?:across the "
                         r"board|uniformly)\b|\b(?:across the board|uniformly)\b[^.;]*\byields\b",
                         re.I)),
    ("indices", re.compile(r"\b(?:every|all|each)\s+(?:of the\s+)?(?:(?P<g>European|Asian|"
                           r"Asia-Pacific|US|American|emerging|regional|major|global)\s+)?"
                           r"(?:equity\s+|stock\s+)?(?:ind(?:ex|ices)|benchmarks|bourses|"
                           r"stock markets)\b|\b(?:stocks|equities|indices)\b[^.;]*\b(?:across "
                           r"the board|uniformly)\b", re.I)),
)
_SECTION_BLOCK = {"equities": "us_equity", "europe": "europe", "asia": "apac",
                  "emerging": "emea", "international": None}
_G10 = {"EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD", "SEK", "NOK"}
_LOCALLY = re.compile(r"\bthat (?:rose|gained|advanced) locally\b|\bup locally\b", re.I)


def _members(group: str, m, section: str, sentence: str, facts: dict, ctx) -> dict:
    """{name: move} for every member of the group the sentence speaks of."""
    if group == "currencies":
        g = (m.group("g") or "").lower()
        moves = ((facts.get("fx_analysis") or {}).get("strength_vs_usd") or {}).get("d1") or []
        return {c["currency"]: c["vs_usd"] for c in moves
                if c.get("vs_usd") is not None
                and (g != "g10" or c["currency"] in _G10)
                and (not g.startswith(("emerging", "em")) or c["currency"] not in _G10)}
    if group == "curve":
        return {k: v for k, v in ((facts.get("curve") or {}).get("shift") or {}).items()
                if v is not None}
    if group == "sectors":
        return {r["name"]: r["chg"] for r in facts.get("sectors") or []
                if r.get("chg") is not None and of_session(r, facts)}
    usd = bool(_IN_DOLLARS.search(sentence))
    if group == "euro_indices":
        rows = [r for r in facts.get("usd_returns") or []
                if any(i.get("key") == "eurusd" for i in r.get("inputs") or [])]
        if _LOCALLY.search(sentence):
            rows = [r for r in rows if (r.get("chg_local") or 0) > 0]
        return {r["name"]: r["chg_usd" if usd else "chg_local"] for r in rows
                if r.get("chg_usd" if usd else "chg_local") is not None}
    g = (m.group("g") or "").lower() if m.groupdict().get("g") else ""
    block = {"european": "europe", "asian": "apac", "asia-pacific": "apac", "us": "us_equity",
             "american": "us_equity", "emerging": "emea"}.get(g)
    if block is None and g not in ("regional", "major", "global"):
        block = _SECTION_BLOCK.get(section)
    if block is None and g not in ("major", "global"):
        return {}
    rows = [r for b in ([block] if block else EQUITY_BLOCKS) for r in facts.get(b) or []
            if r.get("chg") is not None and of_session(r, facts)]
    if usd:
        return {r["name"]: ctx["usd"][r["key"]]["chg_usd"] for r in rows
                if r["key"] in ctx["usd"] and ctx["usd"][r["key"]].get("chg_usd") is not None}
    return {r["name"]: r["chg"] for r in rows}


def universals(section, sentence, facts, ctx) -> list[Failure]:
    if not _ALL.search(sentence):
        return []
    # The direction claimed, read from the clause that holds the universal,
    # without the condition that picks the members ("that rose locally").
    m = _ALL.search(sentence)
    start = max(sentence.rfind(";", 0, m.start()), sentence.rfind(":", 0, m.start())) + 1
    stop = min([i for i in (sentence.find(";", m.end()), sentence.find(":", m.end()))
                if i > 0] or [len(sentence)])
    clause = _LOCALLY.sub(" ", sentence[start:stop])
    up, down = bool(_UP_WORDS.search(clause)), bool(_DOWN_WORDS.search(clause))
    if up == down:                      # no direction, or both: nothing to hold it to
        return []
    out = []
    for group, rx in _UNIVERSAL_GROUPS:
        m = rx.search(sentence)
        if not m:
            continue
        members = _members(group, m, section, sentence, facts, ctx)
        if len(members) < 2:
            break
        # "The dollar gained against every G10 currency": the currencies fell.
        # The 10 December 2026 note was held back on it.
        rising = up
        if group == "currencies" and re.search(r"\bagainst\s+$", sentence[:m.start()], re.I):
            rising = not up
        wrong = {k: v for k, v in members.items() if (v <= 0 if rising else v >= 0)}
        if wrong:
            out.append(Failure(
                CLAIMS, "universal",
                f"The note says every member of the group {'rose' if rising else 'fell'}; "
                f"{len(wrong)} of {len(members)} did not: "
                + ", ".join(f"{k} {v:+.2f}" for k, v in list(wrong.items())[:6]) + ".",
                section, sentence,
                expected="; ".join(f"{k} {v:+.2f}" for k, v in wrong.items()),
                found=m.group(0)))
        break
    return out


# --------------------------------------------------------------- the curve
_PARALLEL = re.compile(r"\bparallel\b", re.I)


def curve_shape(section, sentence, facts, ctx) -> list[Failure]:
    """"Parallel" only when every tenor moved the same way by about as much
    (analytics.move_type). On 3 December 2026 a shift of 0, +1, +1 and 0bp
    went out as "a parallel shift"."""
    # "not the parallel rally you'd expect" says it was not parallel.
    if re.search(r"\b(?:not|rather than|instead of)\s+(?:a |an |the )?parallel\b",
                 sentence, re.I):
        return []
    if not _PARALLEL.search(sentence) or not re.search(
            r"\b(?:curve|yields?|Treasur\w*|shift)\b", sentence, re.I):
        return []
    from andra.analytics import move_type
    shift = (facts.get("curve") or {}).get("shift") or {}
    v = [x for x in shift.values() if x is not None]
    if len(v) < 2 or move_type(v).startswith("parallel"):
        return []
    return [Failure(CLAIMS, "curve_shape",
                    "The note calls the curve's move parallel; the tenors did not all "
                    "move the same way by about as much.", section, sentence,
                    expected="shift " + ", ".join(f"{k} {x:+.1f}bp" for k, x in shift.items()),
                    found=_PARALLEL.search(sentence).group(0))]


# ----------------------------------------------------------------- breadth
_NARROW = re.compile(
    r"\bnarrow(?!ed|ing|er|est)\b(?!\s+(?:spread|range|gap|margin|band|miss|beat))"
    r"|\bconcentrated (?:in|among) (?:a (?:few|handful)|mega-?caps?|large-?caps?|the (?:biggest|"
    r"largest))|\bmega-?caps?[- ]led\b|\bled by (?:a (?:few|handful)|mega-?caps?|"
    r"large caps?)\b|\bmega-?cap names doing the heavy lifting\b", re.I)
_DENIED_BEFORE = re.compile(r"\b(?:not|rather than|instead of|than|nor|neither|hardly|"
                            r"no longer)\s+(?:\w+\s+){0,2}$", re.I)
# "Narrow" is about breadth only next to what it qualifies.
_BREADTH_CONTEXT = re.compile(r"\b(?:advance|gains?|rally|leadership|breadth|market|"
                              r"participation|move|tape|stocks|equities)\b", re.I)


def breadth(section, sentence, facts, ctx) -> list[Failure]:
    """"Narrow", "concentrated", "mega-cap-led" fail when the equal-weight
    S&P 500 did better than the cap-weighted index (on the session, or over
    the month when the sentence speaks of it)."""
    m = _NARROW.search(sentence)
    if not m or not _BREADTH_CONTEXT.search(sentence):
        return []
    # "broad rather than concentrated in the largest names" says the
    # opposite: the 10 December 2026 note was held on it.
    if _DENIED_BEFORE.search(sentence[:m.start()]):
        return []
    rows = rows_by_key(facts)
    rsp, spx = rows.get("rsp"), rows.get("spx")
    if not rsp or not spx:
        return []
    field = "m1" if re.search(r"\bmonth\b", sentence, re.I) else "chg"
    a, b = rsp.get(field), spx.get(field)
    if a is None or b is None or a <= b:
        return []
    return [Failure(CLAIMS, "breadth",
                    f"The note calls the move narrow or mega-cap-led; the equal-weight "
                    f"S&P 500 did better than the index ({field}).", section, sentence,
                    expected=f"S&P 500 equal weight {a:+.2f}% vs S&P 500 {b:+.2f}%",
                    found=m.group(0), series="spx")]


# ---------------------------------------------------------- factor spreads
_FAVOR = re.compile(r"\bin (?P<a>[\w-]+?)(?:'s|s'|') favou?r\b|\bin favou?r of (?P<b>[\w-]+)",
                    re.I)


def factor_favor(section, sentence, facts, ctx) -> list[Failure]:
    """"In growth's favor" against the spread's sign and the order of its
    name: "Russell 1000 Value minus Growth" above zero favours value."""
    out = []
    for m in _FAVOR.finditer(sentence):
        who = (m.group("a") or m.group("b")).lower()
        for sp in facts.get("factor_spreads") or []:
            parts = re.split(r"\s+minus\s+", sp.get("name") or "", flags=re.I)
            if len(parts) != 2:
                continue
            side = next((i for i, p in enumerate(parts) if who in p.lower()), None)
            if side is None:
                continue
            # The figure the phrase is about: the nearest one before it.
            figs = sorted(figures(sentence), key=lambda x: (x[0] > m.start(),
                                                            abs(m.start() - x[0])))
            field = next((f for _, x in figs for f in ("chg", "m1", "ytd")
                          if sp.get(f) is not None and abs(abs(x) - abs(sp[f])) < 0.011),
                         "m1" if re.search(r"\bmonth\b", sentence, re.I) else "chg")
            v = sp.get(field)
            if v is None or v == 0:
                break
            favoured = parts[0] if v > 0 else parts[1]
            if (side == 0) != (v > 0):
                out.append(Failure(
                    CLAIMS, "factor_favor",
                    f"The note puts the {sp['name']} spread in {who}'s favour; at "
                    f"{v:+.2f} ({field}) it favours {favoured.split()[-1].lower()}.",
                    section, sentence, expected=f"{sp['name']} {field} = {v:+.2f}",
                    found=m.group(0)))
            break
    return out


# ------------------------------------------------------------ policy moves
_BANKS = {
    r"\bFed\b|Federal Reserve|\bFOMC\b": "Fed funds", r"\bECB\b": "ECB",
    r"\bBoJ\b|Bank of Japan": "Bank of Japan", r"\bBoE\b|Bank of England": "Bank of England",
    r"\bSNB\b|Swiss National Bank": "SNB", r"\bBoC\b|Bank of Canada": "Bank of Canada",
    r"\bRBA\b|Reserve Bank of Australia": "RBA", r"\bRBNZ\b": "RBNZ", r"\bPBoC\b": "PBoC",
    r"\bBanxico\b": "Banxico", r"\bSelic\b|\bBCB\b|Brazil's central bank": "Selic",
    r"\bRBI\b": "RBI", r"\bBoK\b|Bank of Korea": "Bank of Korea", r"\bSARB\b": "SARB",
    r"\bCBRT\b|Turkey's central bank": "CBRT",
}
_BANK_RE = re.compile("|".join(f"(?P<b{n}>{p})" for n, p in enumerate(_BANKS)))
_BANK_NAME = list(_BANKS.values())
_POLICY = re.compile(r"\b(?P<down>cut(?:s|ting)?|eas(?:ed|ing)|lowered|reduc(?:ed|tions?))\b"
                     r"|\b(?P<up>hik(?:ed|es|ing)|rais(?:ed|ing)|tighten(?:ed|ing)|"
                     r"rate increases?)\b", re.I)


def policy_moves(section, sentence, facts, ctx) -> list[Failure]:
    """"Cut", "eased" against "hiked", "tightened": the sign of the bank's
    move over the window the sentence names (three months: m3_bp; this year:
    ytd_bp; otherwise its last move)."""
    banks = list(_BANK_RE.finditer(sentence))
    if not banks or not re.search(r"\b(?:bp|basis points?|rates?|policy|cuts?|hikes?)\b",
                                  sentence, re.I):
        return []
    field = ("m3_bp" if re.search(r"three months|3 months|three-month|trailing|past quarter",
                                  sentence, re.I)
             else "ytd_bp" if re.search(r"this year|year to date|\bytd\b", sentence, re.I)
             else "last_move_bp")
    out = []
    for p in _POLICY.finditer(sentence):
        before = [b for b in banks if b.start() < p.start()]
        if not before:
            continue
        label = _BANK_NAME[int(before[-1].lastgroup[1:])]
        row = next((c for c in facts.get("central_banks") or []
                    if (c.get("name") or "").startswith(label)), None)
        v = (row or {}).get(field)
        if v is None:
            continue
        said_down = bool(p.group("down"))
        if (said_down and v < 0) or (not said_down and v > 0):
            continue
        out.append(Failure(
            CLAIMS, "policy_move",
            f"The note says the {label} {'cut' if said_down else 'raised'} rates; its "
            f"{field} is {v:+.0f}bp.", section, sentence,
            expected=f"{row['name']}: {field} = {v:+.0f}bp", found=p.group(0)))
        break
    return out


# ------------------------------------------------------------------ events
# An event the note mentions must be in the pack: its calendar, or a row.
# "Treasury auction and supply digestion" went out on 3 December 2026 with
# no auction in the calendar.
_EVENT = re.compile(r"\b(?P<e>auctions?|testimony|speech(?:es)?|speaks|spoke|"
                    r"(?:FOMC |Fed |meeting )?minutes|earnings|OPEC\+?|summit|election|"
                    r"tariffs?|sanctions|ceasefire|strikes?|IPO)\b", re.I)


def events(section, sentence, facts, ctx) -> list[Failure]:
    out = []
    listed = " ".join((e.get("event") or "") for e in facts.get("calendar") or []).lower()
    # Company results are listed by the company's name.
    companies = {re.split(r"[ ,.]", e.get("event") or "")[0].lower()
                 for e in facts.get("calendar") or []} - {"", "speech"}
    for m in _EVENT.finditer(sentence):
        word = m.group("e").lower().rstrip("s").split()[-1]
        if word and word[:5] in listed:
            continue
        # "No auction detail is in today's pack" says the event is not there.
        if re.search(r"\b(?:no|not|without|nor)\b[^.;:]*$", sentence[:m.start()], re.I):
            continue
        if word.startswith(("earning", "ipo")) and any(
                len(c) > 1 and re.search(rf"\b{re.escape(c)}", sentence, re.I) for c in companies):
            continue
        out.append(Failure(
            CLAIMS, "event",
            f"The note mentions {m.group(0)!r}, which is in neither the fact pack nor its "
            f"calendar.", section, sentence,
            expected="an event from the calendar, or none",
            found=m.group(0)))
        break
    return out


# ------------------------------------------------------- moving averages
_MA = re.compile(r"\b(?P<w>50|200)-day(?: moving)? average", re.I)
_ALL_OF = re.compile(r"\b(?:both|all|each)\b[^.;:]*\btheir\s*$", re.I)
_SIDE_BEFORE = re.compile(r"\b(?P<side>above|below)\s+(?:its|their|the)\s*$", re.I)
_MA_SIDE_OF_CLOSE = re.compile(
    r"^(?:[^.;]|\.(?=\d)){0,40}?\b(?P<side>above|below)\s+(?:\w+'s\s+|today's\s+|the\s+|its\s+)?"
    r"(?:close|closing level|last close)\b", re.I)
_HOLDS = re.compile(r"\b(?:holds?|holding|held|defends?|defending|stays? above|"
                    r"keeps? above|remains? above)\s+(?:its|the|their)\s*$", re.I)
_WOULD_CLOSE = re.compile(r"\ba close (?P<side>above|below) (?:the|its) (?P<w>50|200)-day\b"
                          r"[^.;]{0,30}?\bwould\b", re.I)
_HAD_BEEN = re.compile(r"\bhad been (?:trading |closing |sitting |holding )?(?P<side>above|below)\b",
                       re.I)


def _last_named(sentence: str, earlier: list[str]):
    for s in [sentence] + earlier[::-1]:
        found = instruments(s)
        if found:
            return found[-1][2]
    return None


def moving_averages(section, sentence, facts, ctx) -> list[Failure]:
    """A 50- or 200-day average: the pack must have it for the instrument,
    and the side of it the close is on must be the one the sentence says."""
    out = []
    found = instruments(sentence)
    tech, rows = ctx["tech"], ctx["rows"]

    def fail(key, msg, expected, got):
        out.append(Failure(CLAIMS, "moving_average", msg, section, sentence,
                           expected=expected, found=got, series=key))

    for m in _MA.finditer(sentence):
        w = m.group("w")
        head = sentence[:m.start()]
        floor = _clause_start(sentence, m.start())
        if _ALL_OF.search(head):
            subjects = [k for p, _, k in found if floor <= p < m.start()]
        else:
            last = _before(found, m.start(), floor) or _before(found, m.start())
            subjects = [last[2]] if last else []
        subjects = [k for k in subjects if k in ctx["equity"] or k in rows]
        for key in dict.fromkeys(subjects):
            name = rows.get(key, {}).get("name", key)
            t = tech.get(key)
            if t is None or t.get(f"vs_ma{w}_pct") is None:
                fail(key, f"The note gives {name} a {w}-day average; the pack has no "
                          f"moving average for it.", "no moving average stated", m.group(0))
                continue
            vs = t[f"vs_ma{w}_pct"]
            said = None
            after = _MA_SIDE_OF_CLOSE.match(sentence[m.end():])
            before = _SIDE_BEFORE.search(head)
            if after:            # "the 200-day average, now 0.95% below the close"
                said = "below" if after.group("side").lower() == "above" else "above"
            elif before:         # "0.95% below its 200-day average"
                said = before.group("side").lower()
            if said and vs and (vs > 0) != (said == "above"):
                fail(key, f"The note puts {name} {said} its {w}-day average; it closed "
                          f"{abs(vs):.2f}% {'above' if vs > 0 else 'below'} it.",
                     f"vs_ma{w}_pct {vs:+.2f}", sentence[m.start():m.end() + 40].strip())
            if _HOLDS.search(head) and vs < 0:
                fail(key, f"The note asks whether {name} holds its {w}-day average; it "
                          f"already closed {abs(vs):.2f}% below it.",
                     f"vs_ma{w}_pct {vs:+.2f}", _HOLDS.search(head).group(0).strip())
            had = _HAD_BEEN.search(sentence, m.end())
            prev, ma = rows.get(key, {}).get("prev"), t.get(f"ma{w}")
            if had and prev and ma and abs(prev / ma - 1) > 0.003:
                was = "above" if prev > ma else "below"
                if had.group("side").lower() != was:
                    fail(key, f"The note says {name} had been {had.group('side')} its {w}-day "
                              f"average; its prior close, {prev:g}, was {was} it ({ma:g}).",
                         f"prior close {was} the {w}-day average", had.group(0))
    for m in _WOULD_CLOSE.finditer(sentence):
        key = _last_named(sentence[:m.start()], ctx["earlier"])
        t = tech.get(key) or {}
        vs = t.get(f"vs_ma{m.group('w')}_pct")
        if vs is not None and (vs < 0) == (m.group("side").lower() == "below"):
            name = rows.get(key, {}).get("name", key)
            fail(key, f"The note writes a close {m.group('side')} {name}'s "
                      f"{m.group('w')}-day average as a possibility; it already closed "
                      f"{abs(vs):.2f}% {m.group('side')} it.",
                 f"vs_ma{m.group('w')}_pct {vs:+.2f}", m.group(0))
    return out


# ------------------------------------------------------------- geography
_GROUPS = {"Nordic": {"omx"}}
_GROUP_RE = re.compile(r"\b(?P<g>Nordic)s?\b")


def geography(section, sentence, facts, ctx) -> list[Failure]:
    """An index named as part of a group of markets it does not belong to."""
    out = []
    for m in _GROUP_RE.finditer(sentence):
        stop = re.compile(r"[.;](?!\d)").search(sentence, m.end())
        end = stop.start() if stop else len(sentence)
        group = _GROUPS[m.group("g")]
        for _, _, key in instruments(sentence[m.end():end]):
            if key in ctx["equity"] and key not in group:
                name = ctx["equity"][key].get("name", key)
                out.append(Failure(
                    CLAIMS, "geography",
                    f"{name} is named among the {m.group('g')} markets; it is not one.",
                    section, sentence, expected=f"{m.group('g')}: "
                    + ", ".join(ctx["equity"].get(k, {}).get("name", k) for k in sorted(group)),
                    found=name, series=key))
    return out


# ----------------------------------------------------------- constituents
_CONSTITUENT = re.compile(r"'s\s+(?:\w+\s+){0,2}constituents?\b", re.I)


def constituents(section, sentence, facts, ctx) -> list[Failure]:
    """An index called a constituent of another index: the pack ranks
    indices against each other, it holds no index's constituents."""
    out = []
    found = instruments(sentence)
    for m in _CONSTITUENT.finditer(sentence):
        parent = _before(found, m.start() + 1)
        if not parent or parent[1] != m.start():
            continue
        subject = _before(found, parent[0], _clause_start(sentence, parent[0]))
        if subject and subject[2] in ctx["equity"] and parent[2] in ctx["equity"]:
            out.append(Failure(
                CLAIMS, "constituent",
                f"{ctx['equity'][subject[2]]['name']} is called a constituent of "
                f"{ctx['equity'][parent[2]]['name']}: both are indices, and the pack "
                f"ranks indices, not constituents.", section, sentence,
                expected="ranked among the indices of its region",
                found=sentence[parent[0]:m.end()], series=subject[2]))
    return out


# ------------------------------------------------- local gains into losses
_INTO_LOSS = re.compile(r"\bgains?\b[^.;]{0,40}?\binto (?:a )?(?:dollar )?loss(?:es)?\b", re.I)


def gains_into_losses(section, sentence, facts, ctx) -> list[Failure]:
    """"Turned local gains into losses": every index cited must have risen
    locally and fallen in dollars."""
    m = _INTO_LOSS.search(sentence)
    if not m:
        return []
    out = []
    for _, _, key in instruments(sentence):
        r = ctx["usd"].get(key)
        if r and not (r["chg_local"] > 0 > r["chg_usd"]):
            out.append(Failure(
                CLAIMS, "gains_into_losses",
                f"{r['name']} is cited as a local gain turned into a dollar loss; it went "
                f"from {r['chg_local']:+.2f}% locally to {r['chg_usd']:+.2f}% in dollars.",
                section, sentence, expected=f"chg_local {r['chg_local']:+.2f}%, "
                f"chg_usd {r['chg_usd']:+.2f}%", found=m.group(0), series=key))
    return out


# ------------------------------------------------------------ no history
_NO_HISTORY = re.compile(
    r"\bthe week's (?:gains?|losses|advance|decline|rally)\b|"
    r"\b(?:worst|best|biggest|largest|sharpest|steepest) (?:day|session|drop|fall|"
    r"decline|gain|rally|selloff|sell-off)s? (?:in|since) (?:a while|some time|weeks|months|"
    r"years|a month|a year|\w+ (?:weeks|months|years))\b|"
    r"\bin a while\b", re.I)


def no_history(section, sentence, facts, ctx) -> list[Failure]:
    """A comparison with past weeks or sessions the pack does not hold (it
    has the session, the month for factor spreads and the year to date)."""
    if section == "fx":
        return []
    m = _NO_HISTORY.search(sentence)
    if not m:
        return []
    return [Failure(CLAIMS, "no_history",
                    f'"{m.group(0)}" compares with a past the pack does not hold: it has '
                    f"the session, streaks, moving averages, the 52-week range and the "
                    f"year to date.", section, sentence,
                    expected="a figure of the pack", found=m.group(0))]


# ---------------------------------------------------------- credit spreads
_CREDIT_SPREAD = re.compile(
    r"\bspreads?\b(?:\s+\([^)]*\))?\s+(?:\w+\s+){0,2}?(?:barely moved|did not move|have not moved|"
    r"held|stayed|were|was|widened|tightened|narrowed|ticked|drifted|moved|"
    r"compressed|blew out)\b|"
    r"\b(?:lack of|no sign of|no|without) (?:credit )?spread (?:widening|stress)\b|"
    r"\bspreads? (?:tighter|wider|flat|calm|steady)\b", re.I)
_CREDIT_WORD = re.compile(r"\bcredit\b|\binvestment grade\b|\bhigh yield\b|\bjunk\b|"
                          r"\bIG\b|\bHY\b|\bcorporate\b|\bHYG\b|\bLQD\b", re.I)
_NOT_CREDIT = re.compile(r"\bBund|\bGilt|\bJGB|\bBono|\bBTP|\bOAT|\bsovereign|2s10s|5s30s|"
                         r"3m10y|\bcurve\b|\bTreasury's|\bfactor spread|equal[- ]weight|"
                         r"\bminus\b|\bbreakeven", re.I)
_AHEAD_ONLY = re.compile(r"^(?:Whether|Watch|If)\b|\b(?:would|will|could|next)\b", re.I)


def credit_spreads(section, sentence, facts, ctx) -> list[Failure]:
    """Credit spreads said to have moved or held, when the pack holds credit
    ETF prices and no spread. A warning: the sentence is rewritten, the note
    is never held for it."""
    if any(re.search(r"spread|OAS", r.get("name", ""), re.I)
           for r in facts.get("credit") or []):
        return []
    m = _CREDIT_SPREAD.search(sentence)
    if not m or _NOT_CREDIT.search(sentence) or _AHEAD_ONLY.search(sentence):
        return []
    if not (section == "credit" or _CREDIT_WORD.search(sentence)):
        return []
    return [Failure(CLAIMS, "credit_spread",
                    "The note says what credit spreads did; the pack holds credit ETF "
                    "prices (LQD, HYG, EMB...), not spreads, and those prices also move "
                    "with Treasury yields.", section, sentence,
                    expected="the ETFs' price changes", found=m.group(0), severity="warn")]


# ---------------------------------------------------------- every measure
_EVERY = re.compile(r"\b(?:by|on|across) (?:every|all) (?:the )?(?:measures?|gauges?|"
                    r"indicators?|signals?)(?: we track)?\b", re.I)


def every_measure(section, sentence, facts, ctx) -> list[Failure]:
    """"By every measure": the risk barometer's components must all agree."""
    m = _EVERY.search(sentence)
    if m and not re.search(r"\brisk\b|\bsentiment\b", sentence, re.I):
        return []
    detail = (facts.get("risk_barometer") or {}).get("detail") or []
    if not m or not detail:
        return []
    pos = sum(1 for d in detail if d.get("contribution", 0) > 0)
    neg = sum(1 for d in detail if d.get("contribution", 0) < 0)
    if pos and neg:
        return [Failure(CLAIMS, "every_measure",
                        f'"{m.group(0)}": the risk barometer\'s components disagree, '
                        f"{neg} of {len(detail)} pulling it down and {pos} up.",
                        section, sentence, expected=f"{neg} negative, {pos} positive",
                        found=m.group(0))]
    return []


# ------------------------------------------------- a level that was the prior
_FROM = re.compile(r"\b(?:from|was|were|previous|prior|before|yesterday|had been|"
                   r"against|versus|vs)\b[^.;]{0,25}$", re.I)
# Said after the figure: "closed at 7258.07 against 7257.08 the prior
# session" (the LinkedIn caption of 9 December 2026).
_FROM_AFTER = re.compile(r"^\S+\s+(?:(?:in|on|at) )?(?:the |its )?(?:prior|previous|"
                         r"day before|session before)\b", re.I)


def prior_level(section, sentence, facts, ctx) -> list[Failure]:
    """A level quoted as the instrument's close or last print that is in
    fact its prior one (the 4 December 2026 Gilt: 5.23% for 5.22%)."""
    out = []
    found = instruments(sentence)
    for pos, v in figures(sentence):
        subj = _before(found, pos, _clause_start(sentence, pos))
        if not subj:
            continue
        r = ctx["rows"].get(subj[2]) or {}
        last, prev = r.get("last"), r.get("prev")
        if last is None or prev is None:
            continue
        text = sentence[pos:pos + 12]
        dec = len(text.split()[0].rstrip("%,").split(".")[1]) if "." in text.split()[0] else 0
        if dec == 0 or round(prev, dec) == round(last, dec):
            continue
        if (round(v, dec) != round(prev, dec) or _FROM.search(sentence[:pos])
                or _FROM_AFTER.search(sentence[pos:])):
            continue
        out.append(Failure(
            CLAIMS, "prior_level",
            f"The note quotes {r.get('name', subj[2])} at {v:g}, its prior close; its "
            f"last is {round(last, dec):g}.", section, sentence,
            expected=f"last {round(last, dec):g}", found=f"{v:g}", series=subj[2]))
    return out


# ----------------------------------------------------------- positioning
# The pack has no position or flow data. The 7 December 2026 note gave the
# unwinding of crowded trades as the day's explanation ("We read this as
# position unwind in crowded trades"); it may be one possible explanation,
# said as such, and testing it would take position or flow data.
_POSITIONING = re.compile(
    r"\bcrowded\b|\bpositioning\b|\bposition (?:reduction|squaring|unwind\w*|cutting)\b|"
    r"\bunwind\w*\b[^.;]{0,40}?\b(?:positions?|trades?|longs?|shorts?|carry|leverage|bets?)\b|"
    r"\b(?:positions?|trades?|longs?|shorts?|carry|leverage|bets?)\b[^.;]{0,20}?\bunwind\w*|"
    r"\bde-?risking\b|\bshort[- ]covering\b|\bcapitulat\w+|"
    r"\bforced (?:selling|liquidation)\b|\bdeleverag\w+|\b(?:fund|investor|ETF) "
    r"(?:in|out)?flows?\b", re.I)
_POSSIBLE = re.compile(
    r"\b(?:one|a|another) (?:possible|plausible) (?:explanation|reading|cause)\b|"
    r"\bcould (?:reflect|be|point|mean|signal)\b|\bmay (?:reflect|be|point|mean|signal)\b|"
    r"\bmight\b|\bpossibly\b|\bperhaps\b|\bwithout (?:position|positioning|flow) data\b|"
    r"\bwould (?:need|take|require) (?:position|positioning|flow)", re.I)


def positioning(section, sentence, facts, ctx) -> list[Failure]:
    m = _POSITIONING.search(sentence)
    if not m or _POSSIBLE.search(sentence) or re.search(
            r"\bno (?:sign|evidence) of\b|\bnot (?:a |an )?(?:sign|case) of\b", sentence, re.I):
        return []
    return [Failure(
        CLAIMS, "positioning",
        "The sentence explains the move by positioning or flows, which the fact pack "
        "has no data on: say it is one possible explanation, and that testing it "
        "would take position or flow data.", section, sentence,
        expected='"one possible explanation", "could reflect"', found=m.group(0))]


# ---------------------------------------------------- usual relationships
_USUAL = re.compile(
    r"\b(?:usual|normal|typical|customary|standard|historical|traditional|familiar)\b"
    r"[^.;]{0,40}?\b(?:relationship|pairing|correlation|beta|link|pattern|script|"
    r"inverse|co-?movement)\b|\bdecoupl\w+|\bbr(?:eak|oke|eaking|eaks) (?:from|with)\b",
    re.I)
_ASSET_PAIR = ((re.compile(r"\bbitcoin\b|\bBTC\b|\bcrypto\w*|\bdigital assets?\b", re.I),
                "Bitcoin vs S&P 500"),
               (re.compile(r"\bgold\b", re.I), "Gold vs Dollar index"))
USUAL_MIN = 0.3
# "too weak to call the usual inverse pairing", "cannot be read as that
# relationship": the sentence says there is none. The 10 December 2026 note
# was held on it with gold's correlation at -0.16.
_NO_USUAL = re.compile(r"\b(?:too weak|too loose|no|not|cannot|can't|isn't|is not|"
                       r"without|lacks?|absent)\b", re.I)


def usual_relationship(section, sentence, facts, ctx) -> list[Failure]:
    """A "usual" relationship, or a break from one, needs the correlation in
    the pack (cross_asset_correlation_60d), of a size that makes it usual
    and of the sign the sentence gives it."""
    m = _USUAL.search(sentence)
    if not m:
        return []
    corr = facts.get("cross_asset_correlation_60d") or {}
    out = []
    for rx, name in _ASSET_PAIR:
        if not rx.search(sentence):
            continue
        c = corr.get(name)
        why = None
        if c is None:
            why = "the fact pack has no correlation for it"
        elif abs(c) < USUAL_MIN:
            if _NO_USUAL.search(sentence[max(0, m.start() - 40):m.start()]):
                continue
            why = f"its 60-session correlation is {c:+.2f}: there is no usual relationship"
        elif re.search(r"\binverse\b|\bnegative\b", sentence, re.I) and c > 0:
            why = f"its 60-session correlation is {c:+.2f}, not inverse"
        elif re.search(r"\bpositive\b", sentence, re.I) and c < 0:
            why = f"its 60-session correlation is {c:+.2f}, not positive"
        if why:
            out.append(Failure(
                CLAIMS, "usual_relationship",
                f"The sentence calls a relationship of {name.split(' vs ')[0].lower()} usual, "
                f"or broken: {why}.", section, sentence,
                expected=f"cross_asset_correlation_60d[{name!r}] of at least {USUAL_MIN}",
                found=m.group(0)))
    return out


# ------------------------------------------------------------ state change
_STATE = re.compile(r"\b(?:turned|turns|flipped|flips|moved into|moves into)\b"
                    r"(?!\s+(?:out|on|around)\b)", re.I)
_RISK_LABEL = re.compile(r"\b(?:" + "|".join(sorted((re.escape(n) for _, n in LABELS),
                                                       key=len, reverse=True))
                         + r")\b|\bbarometer\b", re.I)
_STATE_SLOPE = re.compile(r"\b(2s10s|5s30s|3m10y)\b")
_SIGN = re.compile(r"\b(?:invert\w*|positive|negative|upright)\b", re.I)
_MA_SIDE = re.compile(r"\b(above|below)\b[^.;]{0,40}?\b(50|200)-day", re.I)
_RUN = re.compile(r"^\s*(?:\w+\s+){0,1}?(higher|lower|up|down|positive|negative)\b", re.I)


def _state_path(sentence: str, m, ctx) -> str | None:
    """The label a verb of a change of state is said of, by path."""
    after = sentence[m.end():]
    if "into losses" in after[:60] or "into gains" in after[:60]:
        return None                           # gains_into_losses
    if _RISK_LABEL.search(after[:60]) or "barometer" in sentence[:m.start()].lower():
        return "risk_barometer"
    slope = _STATE_SLOPE.search(sentence)
    if slope and _SIGN.search(after[:40]):
        return f"curve.{slope.group(1)}"
    subj = _before(instruments(sentence), m.start())
    # "the streak turned from -4 to +2, though it remains below its 50-day
    # average": the average is in another clause (17 December 2026).
    clause = re.search(r"[,;]|\b(?:though|although|but|while)\b", after)
    ma = _MA_SIDE.search(after[:clause.start()] if clause else after)
    if subj and ma:
        return f"technicals.{subj[2]}.vs_ma{ma.group(2)}"
    if subj and _RUN.match(after):
        return f"technicals.{subj[2]}.streak"
    return None


def state_change(section, sentence, facts, ctx) -> list[Failure]:
    """A verb of a change of state is true only if the label was another one
    in the last export (data/history/, as facts.previous_labels)."""
    out = []
    for m in _STATE.finditer(sentence):
        path = _state_path(sentence, m, ctx)
        if not path:
            continue
        now = ctx["labels"].get(path)
        before = (facts.get("previous_labels") or {}).get("labels") or {}
        was, day = before.get(path), (facts.get("previous_labels") or {}).get("date")
        if now is None or (was is not None and was != now):
            continue
        out.append(Failure(
            CLAIMS, "state_change",
            f'"{m.group(0)}" says {path} changed; '
            + (f"it was {was} in the export of {day} and is {now} now."
               if was is not None else
               "there is no earlier label in data/history to say it did."),
            section, sentence, expected=f"{path} other than {now} on {day}" if day
            else f"{path} in the last export", found=f"{was} -> {now}",
            series=path.split(".")[1] if path.startswith("technicals.") else ""))
    return out


# --------------------------------------------------------------------- run
SENTENCE_CHECKS = (fx_direction, direction, streaks, rankings, membership,
                   dollar_terms, correlations, spreads, closed_markets, calendar,
                   weekday_dates, ahead_of, suspect, moving_averages, geography,
                   constituents, gains_into_losses, no_history, credit_spreads,
                   every_measure, prior_level, state_change, interpretation, universals,
                   curve_shape, breadth, factor_favor, policy_moves, events,
                   positioning, usual_relationship)


def context(facts: dict) -> dict:
    rows = rows_by_key(facts)
    session = session_date(facts)
    stale = not_of_session(facts)
    days = {session} | {dt.date.fromisoformat(e["date"]) for e in facts.get("calendar") or []
                        if e.get("date")}
    days |= {dt.date.fromisoformat(row_date(rows[k])) for k in stale
             if k in rows and row_date(rows[k])}
    return {
        "rows": rows, "stale": stale, "session": session,
        "tech": {t["key"]: t for t in facts.get("technicals") or []},
        "usd": {r["key"]: r for r in facts.get("usd_returns") or []},
        "equity": _equity_rows(facts),
        "ccy": currency_moves(facts),
        "spread_of": {SOVEREIGN_BY_NAME[r["name"]]: r
                      for r in facts.get("sovereign_spreads") or []
                      if r.get("name") in SOVEREIGN_BY_NAME},
        "weekdays": {_cal.day_name[d.weekday()] for d in days},
        "calendar_weekdays": {_cal.day_name[dt.date.fromisoformat(e["date"]).weekday()]
                              for e in facts.get("calendar") or [] if e.get("date")}
                             | {_cal.day_name[d.weekday()] for d in (
                                 session, session - dt.timedelta(
                                     days=3 if session.weekday() == 0 else 1))},
        "calendar_only_weekdays": {
            _cal.day_name[dt.date.fromisoformat(e["date"]).weekday()]
            for e in facts.get("calendar") or [] if e.get("date")},
        "earlier": [],
        "labels": history.labels(facts),
    }


def verify(content: dict, facts: dict) -> list[Failure]:
    ctx, out, seen = context(facts), [], set()
    for section, paragraph in paragraphs(content):
        ctx["earlier"] = []
        found = bond_dates(section, paragraph, facts, ctx)
        for sentence in sentences(paragraph):
            for check in SENTENCE_CHECKS:
                found += check(section, sentence, facts, ctx)
            ctx["earlier"].append(sentence)
        for f in found:
            mark = (f.check, f.section, f.sentence, f.series, f.found)
            if mark not in seen:
                seen.add(mark)
                out.append(f)
    return out
