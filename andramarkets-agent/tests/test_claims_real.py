"""Sentences that went out in published notes, each against its own fact pack.

Every sentence below was published (3 December 2026) or sent (1 December
2026) although the fact pack said otherwise. Each must now fail the claim
check (verifiers/claims.py); next to it, a corrected sentence must pass.
The fact packs are the archived ones (tests.yml fetches them).
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

import replay
from verifiers import claims

ROOT = Path(__file__).resolve().parent.parent
DAYS = Path(os.getenv("ANDRA_VERIFY_DAYS") or ROOT / "replay")


def _facts(date):
    folder = DAYS / date / "input"
    if not folder.is_dir():
        pytest.skip(f"archived run of {date} not fetched ({folder})")
    return replay.load_folder(folder)["facts"]


def _found(section, sentence, facts):
    """What the claim check finds in one sentence, as it reads a note."""
    return claims.verify({section: sentence}, facts)


DEC3 = [
    ("takeaways", "ranking",
     "Korea's KOSPI rose +3.17%, the best print across any region today, while "
     "the Hang Seng fell -0.56% to lag Asia-Pacific.",
     "Israel's TA-125 rose +3.30%, the best print across any region today, and "
     "Korea's KOSPI rose +3.17%."),
    ("takeaways", "universal",
     "The Dollar index closed at a fresh 52-week high of 105.04, extending a "
     "five-session streak and pressuring every major currency against it.",
     "The Dollar index closed at a fresh 52-week high of 105.04, extending a "
     "five-session streak."),
    ("rates", "curve_shape",
     "The Treasury curve shifted up in parallel fashion, with the 10-year at "
     "5.08% (+1bp) and the 5-year at 4.92% (+1bp), while the 2-year held at "
     "4.86% and the 30-year was flat at 5.42%.",
     "The 10-year rose 1bp to 5.08% and the 5-year 1bp to 4.92%, while the "
     "2-year held at 4.86% and the 30-year at 5.42%."),
    ("takeaways", "breadth",
     "US equity gains were concentrated in mega-cap technology: the Nasdaq 100 "
     "rose +0.89% while the equal-weight S&P 500 only managed +0.15%, a sign "
     "the advance was narrow rather than broad.",
     "The Nasdaq 100 rose +0.89% and the equal-weight S&P 500 +0.15%, ahead of "
     "the S&P 500's +0.06%."),
    ("equities", "factor_favor",
     "Growth outpaced value on the day, a spread of -0.72% that nonetheless "
     "sits +3.32% in growth's favor over the trailing month.",
     "Growth outpaced value on the day, a spread of -0.72% that nonetheless "
     "sits +3.32% in value's favor over the trailing month."),
    ("central_banks", "policy_move",
     "Over the past three months, the RBA has eased the most among the trailing "
     "window shown, with a cumulative 50bp of cuts.",
     "Over the past three months, the RBA has tightened the most, with a "
     "cumulative 50bp of hikes."),
    ("fx", "extremes",
     "The Swiss franc weakened to a 52-week low for USD/CHF at 0.8524, up "
     "+0.64% for the pair.",
     "The Swiss franc weakened, with USD/CHF at a 52-week high of 0.8524, up "
     "+0.64% for the pair."),
    ("international", "universal",
     "The euro's -0.36% slide against the dollar meant every euro-denominated "
     "index that rose locally still lost ground for a dollar investor.",
     "The euro's -0.36% slide against the dollar turned the EURO STOXX 50's "
     "+0.17% local gain into -0.20% in dollar terms."),
    ("watching", "event",
     "Treasury auction and supply digestion after the 10-year closed at 5.08%, "
     "up 1bp on the session.",
     "Whether the 10-year holds 5.08% after rising 1bp on the session."),
]

DEC1 = [
    ("europe", "fx_direction",
     "Switzerland's SMI gained +0.77% locally but lost ground for a dollar-based "
     "holder, down -0.36%, as the franc firmed against the dollar.",
     "Switzerland's SMI gained +0.77% locally but lost ground for a dollar-based "
     "holder, down -0.36%, as the franc weakened against the dollar."),
    ("asia", "streak",
     "The Hang Seng fell -0.44%, a second consecutive decline.",
     "The Hang Seng fell -0.44%."),
    ("equities", "ranking",
     "All six major US benchmarks rose, led by the Russell 2000.",
     "All six major US benchmarks rose, led by the Nasdaq 100's +1.69%."),
]


@pytest.mark.parametrize("section, check, published, corrected", DEC3,
                         ids=[c for _, c, _, _ in DEC3])
def test_published_on_3_december_now_fails(section, check, published, corrected):
    facts = _facts("2026-12-03")
    assert check in {f.check for f in _found(section, published, facts)}
    assert check not in {f.check for f in _found(section, corrected, facts)}


@pytest.mark.parametrize("section, check, published, corrected", DEC1,
                         ids=[c for _, c, _, _ in DEC1])
def test_sent_on_1_december_now_fails(section, check, published, corrected):
    facts = _facts("2026-12-01")
    assert check in {f.check for f in _found(section, published, facts)}
    assert check not in {f.check for f in _found(section, corrected, facts)}


def test_the_published_3_december_note_would_have_been_held():
    folder = DAYS / "2026-12-03" / "input"
    if not folder.is_dir():
        pytest.skip("archived run of 2026-12-03 not fetched")
    files = replay.load_folder(folder)
    found = claims.verify(files["note"], files["facts"])
    assert {"ranking", "universal", "curve_shape", "breadth", "factor_favor",
            "policy_move", "extremes", "event"} <= {f.check for f in found}
    assert all(f.severity == "error" for f in found)


def test_a_superlative_after_while_is_about_its_own_clause():
    """Held a correct note in the check run of 3 December 2026."""
    facts = _facts("2026-12-03")
    said = ("Performance split along familiar lines: the Nordics led, OMX Stockholm 30 "
            "up 0.81% to a 52-week high, while the periphery lagged, FTSE MIB down "
            "0.66% the weakest move in the region and IBEX 35 down 0.29%.")
    assert "ranking" not in {f.check for f in _found("europe", said, facts)}


def test_a_reading_written_as_fact_holds_the_note():
    f, = claims.interpretation("equities", "Technology fell 0.84% because yields rose.",
                               {}, {})
    assert f.severity == "error"


def test_the_pack_no_longer_calls_a_mixed_move_parallel():
    from andra.analytics import move_type
    assert not move_type([0.0, 1.0, 1.0, 0.0]).startswith("parallel")
    assert move_type([1.0, 2.0, 2.0, 1.0]) == "parallel rise"
    assert not move_type([-1.0, 0.0, 2.0, 3.0]).startswith("parallel")
