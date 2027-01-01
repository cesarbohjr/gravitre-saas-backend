from __future__ import annotations

import pytest

from app.ml.source_reliability import (
    RAG_RERANKING_ACTIVATION_MIN_SCORED_SOURCES,
    apply_reliability_adjustment,
    compute_source_reliability,
)


def test_compute_source_reliability_requires_min_outcomes():
    assert compute_source_reliability(8, 9) is None
    assert compute_source_reliability(7, 10) == pytest.approx(0.7)


def test_apply_reliability_adjustment_skips_until_activation_gate():
    rows = [{"id": "a", "document_id": "doc-1", "score": 0.9}]
    scores = {"doc-1": 0.8, "doc-2": 0.6}
    unchanged = apply_reliability_adjustment(rows, scores, 0.15)
    assert unchanged == rows
    enough_scores = {f"doc-{idx}": 0.5 + idx * 0.05 for idx in range(RAG_RERANKING_ACTIVATION_MIN_SCORED_SOURCES)}
    adjusted = apply_reliability_adjustment(rows, enough_scores, 0.15)
    assert adjusted[0]["final_score"] == pytest.approx(0.9 + 0.15 * enough_scores["doc-1"])


class _OutcomeRows:
    def __init__(self, rows):
        self.rows = rows
        self.not_ = self

    def table(self, name):
        assert name == "rag_chunk_outcomes"
        return self

    def select(self, fields):
        self.fields = fields
        return self

    def eq(self, name, value):
        assert name == "org_id"
        self.org = value
        return self

    def is_(self, name, value):
        assert (name, value) == ("outcome_helpful", "null")
        return self

    def order(self, *_args, **_kwargs):
        return self

    limit = order

    def execute(self):
        from types import SimpleNamespace

        return SimpleNamespace(data=[
            {field.strip(): row.get(field.strip()) for field in self.fields.split(",")}
            for row in self.rows if row["org_id"] == self.org
            and row["outcome_helpful"] is not None
        ])


def _row(message, source="document", helpful=True, org="org-a"):
    return {"org_id": org, "message_id": message, "source_document_id": source,
            "outcome_helpful": helpful}


@pytest.mark.asyncio
async def test_retrieval_feedback_replay_and_multiple_chunks_cannot_meet_sample_gate():
    from app.ml.source_reliability import fetch_source_reliability_scores

    # All these chunk rows refer to one user feedback event.
    rows = [_row("same-message")] * 50
    rows += [_row(f"foreign-{i}", org="org-b") for i in range(20)]
    assert await fetch_source_reliability_scores("org-a", _OutcomeRows(rows)) == {}


@pytest.mark.asyncio
async def test_conflicting_feedback_and_unattributed_rows_do_not_create_scored_source():
    from app.ml.source_reliability import fetch_source_reliability_scores

    rows = [_row(f"m{i}") for i in range(9)]
    rows += [_row("conflict"), _row("conflict", helpful=False), _row(None), _row("invalid", helpful="false")]
    assert await fetch_source_reliability_scores("org-a", _OutcomeRows(rows)) == {}


@pytest.mark.asyncio
async def test_distinct_scoped_feedback_can_change_reranked_source_without_replay_credit():
    from app.ml.source_reliability import fetch_source_reliability_scores

    rows = [_row(f"m{i}", "good", i < 9) for i in range(10)]
    rows += [_row(f"m{i}", "poor", i < 2) for i in range(10)]
    rows += [_row(f"m{i}", "other", i < 5) for i in range(10)]
    rows += [_row("m0", "poor")] * 30  # exact replay of positive feedback
    rows += [_row(f"foreign{i}", "poor", True, org="org-b") for i in range(30)]
    scores = await fetch_source_reliability_scores("org-a", _OutcomeRows(rows))
    assert scores == {"good": .9, "poor": .2, "other": .5}
    candidates = [
        {"id": "poor-chunk", "document_id": "poor", "score": .60},
        {"id": "good-chunk", "document_id": "good", "score": .55},
        {"id": "other-chunk", "document_id": "other", "score": .40},
    ]
    assert apply_reliability_adjustment(candidates, {}, .15)[0]["id"] == "poor-chunk"
    assert apply_reliability_adjustment(candidates, scores, .15)[0]["id"] == "good-chunk"
