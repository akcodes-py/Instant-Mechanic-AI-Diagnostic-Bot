"""AI-safety v2: fabricated-claim scrubbing, KB grounding, ops endpoints."""
from __future__ import annotations

import pytest

from app.security.output_safety import apply_output_guard, scrub_fabricated_claims
from app.services.knowledge import knowledge_context, relevant_notes


def test_fabricated_price_and_guarantee_are_scrubbed():
    text = (
        "The belt costs ₹2,500 and the mechanic will reach you in 10 minutes. "
        "This repair is guaranteed to fix everything. Inspect the belt soon."
    )
    cleaned, hits = scrub_fabricated_claims(text)
    assert hits >= 3
    assert "2,500" not in cleaned
    assert "guaranteed" not in cleaned.lower()
    assert "10 minutes" not in cleaned
    assert "Inspect the belt" in cleaned


def test_output_guard_counts_fabricated_claims():
    result = apply_output_guard({
        "summary": "Belt replacement costs Rs. 3,000.",
        "drive_guidance": "Drive gently.",
        "next_steps": ["Inspect the belt"],
        "urgency": "medium",
    })
    assert result.fabricated_claims >= 1
    assert "3,000" not in result.payload["summary"]


def test_knowledge_base_matches_symptoms():
    notes = relevant_notes("car wont start, rapid clicking, lights dim")
    assert any("battery" in n.lower() for n in notes)
    ctx = knowledge_context("brake grinding noise when stopping")
    assert "pad thickness" in ctx
    assert knowledge_context("what is the capital of france") == ""


@pytest.mark.asyncio
async def test_readiness_and_request_id(client):
    ready = await client.get("/api/health/ready/")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "db": "ok"}
    assert ready.headers.get("x-request-id")

    echoed = await client.get("/api/health/", headers={"X-Request-ID": "trace-123"})
    assert echoed.headers.get("x-request-id") == "trace-123"
