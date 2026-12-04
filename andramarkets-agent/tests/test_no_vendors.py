"""Nothing that is published or sent names a data vendor.

The fact pack of 3 December 2026 carried "source": "FRED", the series codes
ECBDFR and DFEDTARU, "BIS central bank policy rates (WS_CBPOL)", "Yahoo
Finance" and CL=F in its methodology, and every future as BZH27.NYM. A
contract is named by its exchange code (BZG27) and its month.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

import replay
import verifiers
from andra import fx
from andra.analytics import fact_pack
from demo_fixture import synthetic_frame

ROOT = Path(__file__).resolve().parent.parent
DAYS = Path(os.getenv("ANDRA_VERIFY_DAYS") or ROOT / "replay")

VENDOR = re.compile(
    r"\b(?:Yahoo|FRED|BIS|Finnhub|Stooq|Bloomberg|Refinitiv|yfinance|WS_CBPOL)\b"
    r"|\b(?:ECBDFR|DFEDTARU|DFEDTARL|DGS\d+|T10YIE|T5YIE|DFII\d+|IRLTLT\w+)\b"
    r"|\b[A-Z]{1,3}=F\b|\b[A-Z]{2,3}[FGHJKMNQUVXZ]\d{2}\.(?:NYM|CMX|CBT|NYB|CME)\b"
    r"|\.(?:NYM|CMX|CBT|NYB)\b|\^[A-Z0-9]{2,}|\bDX-Y\b|\b[A-Z]{3,5}-USD\b",
    re.I)


def vendor_mentions(obj) -> list[str]:
    text = json.dumps(obj, ensure_ascii=False)
    # "BIS" is a vendor; "BIST 100" is Istanbul's index.
    return sorted({m.group(0) for m in VENDOR.finditer(text)})


def _exported(mf) -> dict:
    """The fact pack as run_daily writes it: pack, FX analysis, statuses."""
    out = fact_pack(mf)
    out["fx_analysis"] = fx.fx_facts(mf)
    verifiers.verify_facts(out)
    return out


def test_the_pattern_finds_what_went_out_on_3_december():
    found = vendor_mentions({"a": "Both readings come from Yahoo Finance",
                             "b": {"source": "FRED", "series": "ECBDFR"},
                             "c": "BZH27.NYM", "d": "CL=F", "e": "BIS central bank",
                             "f": "BIST 100", "g": "BZG27"})
    assert found == ["BIS", "BZH27.NYM", "CL=F", "ECBDFR", "FRED", "Yahoo"]


def test_demo_export_names_no_vendor():
    mf = synthetic_frame()
    for key, code in (("brent", "BZG27"), ("wti", "CLF27"), ("gold", "GCG27")):
        if key in mf.snap.index:
            last = mf.snap.at[key, "last"]
            mf.snap.loc[key, ["contract", "contract_last", "contract_prev", "prev_source"]] = [
                code, last, mf.snap.at[key, "prev"], "history"]
    facts = _exported(mf)
    assert vendor_mentions(facts) == []
    brent = next(r for r in facts["commodities"] if r["key"] == "brent")
    assert (brent["contract"], brent["contract_month"]) == ("BZG27", "February 2027")


def test_rebuilt_3_december_export_names_no_vendor():
    folder = DAYS / "2026-12-03" / "input"
    if not folder.is_dir():
        pytest.skip(f"archived run of 2026-12-03 not fetched ({folder})")
    archived = replay.load_folder(folder)["facts"]
    assert vendor_mentions(archived)            # what went out
    assert vendor_mentions(_exported(replay.archived_frame(archived))) == []


def test_pdf_methodology_names_no_vendor():
    for name in ("report.html.j2", "fx.html.j2"):
        text = (ROOT / "templates" / name).read_text(encoding="utf-8")
        assert vendor_mentions(text) == [], name
