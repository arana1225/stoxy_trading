"""Stage D — guidance-vs-actual scorecard assembler.

Bundles (a) management's guidance passages from concall transcripts (cited) with
(b) the company's reported actuals (ROE / ROCE / revenue & profit CAGR), so the LLM
can compose "guided X, delivered Y" with [src:concall:…] citations and no verdict.
Guidance is qualitative prose, so we surface it cited rather than fabricate a
structured number-vs-number table.
"""
from __future__ import annotations

import uuid

import pytest

pytestmark = [pytest.mark.integration]


@pytest.fixture
def concall_chunk():
    from services.db.session import SessionLocal
    from services.db.models import DocChunk
    cid = uuid.uuid4()
    db = SessionLocal()
    try:
        db.add(DocChunk(
            id=cid, doc_id=uuid.uuid4(), ticker="ZTEST", doc_type="concall",
            source_id="concall:ZTEST:jan-2026", chunk_index=0, title="ZTEST call",
            chunk_text="We continue to target a 26-28% EBIT margin band for FY26 and "
                       "expect double-digit revenue growth on a strong deal pipeline.",
        ))
        db.commit()
        yield cid
    finally:
        db.query(DocChunk).filter_by(id=cid).delete()
        db.commit()
        db.close()


def test_scorecard_surfaces_cited_guidance(concall_chunk):
    from services.signaling.guidance_scorecard import build_guidance_scorecard
    sc = build_guidance_scorecard("ZTEST")
    assert sc["symbol"] == "ZTEST"
    assert sc["has_transcripts"] is True
    joined = " ".join(p["excerpt"] for p in sc["guidance_passages"])
    assert "26-28% EBIT margin" in joined
    assert all(p.get("chunk_id") for p in sc["guidance_passages"])  # citeable
    assert isinstance(sc["actuals"], dict)  # no parquet for ZTEST → empty, never raises


def test_scorecard_degrades_when_no_transcripts():
    from services.signaling.guidance_scorecard import build_guidance_scorecard
    sc = build_guidance_scorecard("NOSUCHCO")
    assert sc["has_transcripts"] is False
    assert sc["guidance_passages"] == []
    assert isinstance(sc["actuals"], dict)


def test_guidance_scorecard_tool_registered_and_dispatches():
    from services.llm.tool_catalog import TOOL_DEFINITIONS, dispatch_tool
    names = {t["name"] for t in TOOL_DEFINITIONS}
    assert "get_guidance_scorecard" in names
    out = dispatch_tool("get_guidance_scorecard", {"symbol": "NOSUCHCO"}, user_id="u1")
    assert out["symbol"] == "NOSUCHCO"
    assert set(["has_transcripts", "guidance_passages", "actuals"]).issubset(out.keys())
