"""Conflicting sources: resolve from real signals, or say they conflict.

The resolution ladder is deliberately ordered strongest-signal-first, and the
bottom rung is "unresolved". A resolver that always produced a winner would be
the original bug wearing a new label — silently picking, then presenting the
pick at full confidence.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.services.evidence_contradiction_service import (
    Contradiction,
    detect_contradictions,
    format_contradiction_section,
    resolve_contradiction,
)


def _claim(index: int, **fields):
    row = {
        "index": index,
        "claim": fields.pop("claim", f"claim {index}"),
        "kind": fields.pop("kind", "knowledge_pack"),
        "source": fields.pop("source", f"source-{index}"),
        "authority_score": fields.pop("authority_score", None),
        "as_of": fields.pop("as_of", None),
        "superseded": fields.pop("superseded", False),
    }
    row.update(fields)
    return row


def test_supersession_beats_everything_else() -> None:
    """A document the corpus marks superseded loses even with higher authority."""
    con = resolve_contradiction(
        Contradiction(
            subject="notice period",
            claims=[
                _claim(0, superseded=True, authority_score=95, as_of="2030-01-01"),
                _claim(1, superseded=False, authority_score=60, as_of="2019-01-01"),
            ],
        )
    )
    assert con.resolution == "resolved_supersession"
    assert con.winner_index == 1
    assert "superseded" in con.rationale


def test_freshness_resolves_when_every_claim_is_dated() -> None:
    con = resolve_contradiction(
        Contradiction(
            subject="filing deadline",
            claims=[
                _claim(0, as_of="2021-03-01"),
                _claim(1, as_of="2026-02-01"),
            ],
        )
    )
    assert con.resolution == "resolved_freshness"
    assert con.winner_index == 1
    assert "2026-02-01" in con.rationale


def test_freshness_is_not_used_when_a_claim_has_no_date() -> None:
    """Half-dated evidence cannot establish which statement is current."""
    con = resolve_contradiction(
        Contradiction(
            subject="filing deadline",
            claims=[_claim(0, as_of="2026-02-01"), _claim(1, as_of=None)],
        )
    )
    assert con.resolution == "unresolved"


def test_authority_resolves_only_on_a_decisive_gap() -> None:
    decisive = resolve_contradiction(
        Contradiction(
            subject="penalty cap",
            claims=[_claim(0, authority_score=95), _claim(1, authority_score=55)],
        )
    )
    assert decisive.resolution == "resolved_authority"
    assert decisive.winner_index == 0

    marginal = resolve_contradiction(
        Contradiction(
            subject="penalty cap",
            claims=[_claim(0, authority_score=71), _claim(1, authority_score=68)],
        )
    )
    # A 3-point spread is noise, not authority. Refusing to resolve here is the
    # point: a near-tie must not be dressed up as a decision.
    assert marginal.resolution == "unresolved"


def test_authority_works_on_the_scale_the_real_corpus_actually_uses() -> None:
    """Real fabric rows score authority in 0..1, not 0..100.

    Found by running against the live corpus: chunks read 0.97, so a threshold
    written as "10 points apart" could never fire on real data, and the rung
    looked healthy only because the other tests fed it synthetic 0..100 values.
    Both scales are pinned here so a future edit cannot quietly kill it again.
    """
    real_scale = resolve_contradiction(
        Contradiction(
            subject="control requirement",
            claims=[
                _claim(0, authority_score=0.97),  # NIST-grade, as stored
                _claim(1, authority_score=0.52),
            ],
        )
    )
    assert real_scale.resolution == "resolved_authority"
    assert real_scale.winner_index == 0

    real_scale_near_tie = resolve_contradiction(
        Contradiction(
            subject="control requirement",
            claims=[_claim(0, authority_score=0.71), _claim(1, authority_score=0.68)],
        )
    )
    assert real_scale_near_tie.resolution == "unresolved"

    # Mixed scales must not resolve by accident of unit: 0..100 and 0..1 inputs
    # both land in the same normalized space.
    mixed = resolve_contradiction(
        Contradiction(
            subject="control requirement",
            claims=[_claim(0, authority_score=97), _claim(1, authority_score=0.95)],
        )
    )
    assert mixed.resolution == "unresolved", "97 and 0.95 are the same authority"


def test_org_record_wins_on_a_question_about_the_org() -> None:
    con = resolve_contradiction(
        Contradiction(
            subject="PTO accrual",
            claims=[
                _claim(0, kind="knowledge", source="employee-handbook.pdf"),
                _claim(1, kind="knowledge_pack", source="general HR guidance"),
            ],
        ),
        query="How much PTO do our employees accrue?",
    )
    assert con.resolution == "resolved_org_precedence"
    assert con.winner_index == 0


def test_org_precedence_does_not_apply_to_a_general_question() -> None:
    con = resolve_contradiction(
        Contradiction(
            subject="statutory minimum",
            claims=[
                _claim(0, kind="knowledge", source="some-internal-note.pdf"),
                _claim(1, kind="knowledge_pack", source="statute"),
            ],
        ),
        query="What is the statutory minimum vacation entitlement?",
    )
    # An internal note does not override a statute just because it is internal.
    assert con.resolution == "unresolved"


def test_unresolved_conflict_is_surfaced_with_both_claims() -> None:
    section = format_contradiction_section(
        [
            resolve_contradiction(
                Contradiction(
                    subject="renewal date",
                    claims=[
                        _claim(0, source="CRM export", claim="renews 2026-09-01"),
                        _claim(1, source="signed contract", claim="renews 2026-11-15"),
                    ],
                )
            )
        ]
    )
    assert "UNRESOLVED" in section
    assert "renews 2026-09-01" in section
    assert "renews 2026-11-15" in section
    assert "Do not silently pick one" in section


def test_resolved_conflict_tells_the_model_which_source_won_and_why() -> None:
    section = format_contradiction_section(
        [
            resolve_contradiction(
                Contradiction(
                    subject="notice period",
                    claims=[
                        _claim(0, source="2019 guidance", as_of="2019-01-01"),
                        _claim(1, source="2026 amendment", as_of="2026-01-01"),
                    ],
                )
            )
        ]
    )
    assert "RESOLVED" in section
    assert "2026 amendment" in section
    assert "Do not repeat the" in section


def test_single_claim_is_not_a_conflict() -> None:
    con = resolve_contradiction(Contradiction(subject="x", claims=[_claim(0)]))
    assert con.resolution == "not_a_conflict"


def test_no_conflicts_produces_no_prompt_section() -> None:
    assert format_contradiction_section([]) == ""


def test_supersession_does_not_pick_the_first_of_two_live_conflicting_claims() -> None:
    claims = [_claim(0, source="retired", superseded=True, authority_score=100),
              _claim(1, source="live-one"), _claim(2, source="live-two")]
    con = resolve_contradiction(Contradiction("status", claims))
    assert con.resolution == "unresolved"
    assert con.winner_index is None
    section = format_contradiction_section([con])
    assert all(label in section for label in ("UNRESOLVED", "live-one", "live-two"))
    assert "retired" not in section

    claims[2]["authority_score"] = 95
    claims[1]["authority_score"] = 60
    con = resolve_contradiction(con)
    assert con.resolution == "resolved_authority"
    assert con.winner_index == 2


def test_offset_dates_compare_actual_instants_without_picking_latest_tie() -> None:
    claims = [
        _claim(0, as_of="2026-12-03T15:00:00+03:00"),
        _claim(1, as_of="2026-12-03T13:00:00Z"),
    ]
    con = resolve_contradiction(Contradiction("status", claims))
    assert con.winner_index == 1
    claims.append(_claim(2, as_of="2026-12-03T08:00:00-05:00"))
    assert resolve_contradiction(con).resolution == "unresolved"
    assert con.winner_index is None


def test_bad_freshness_and_authority_cannot_create_a_winner() -> None:
    for bad_score in (float("inf"), float("nan"), 105, -2, True):
        claims = [_claim(0, as_of="not a date", authority_score=bad_score),
                  _claim(1, as_of="2026-12-03", authority_score=0.3)]
        con = resolve_contradiction(Contradiction("status", claims))
        assert con.resolution == "unresolved"
        assert con.winner_index is None


@pytest.mark.asyncio
async def test_conflict_model_cannot_resolve_against_a_real_unshown_row(monkeypatch) -> None:
    from app.services import model_router

    async def complete(_task, prompt, **kwargs):
        assert "not shown" not in prompt
        return SimpleNamespace(content=(
            '{"contradictions":[{"subject":"stock","claims":'
            '[{"index":0,"claim":"in stock"},{"index":8,"claim":"back order"}]}]}'
        ))

    monkeypatch.setattr(model_router, "get_model_router", lambda: SimpleNamespace(complete=complete))
    rows = [
        {"source": f"row {n}", "content": "Stock data", "authority_score": 0.3}
        for n in range(8)
    ] + [{"source": "hidden", "content": "not shown", "authority_score": 0.95}]
    assert await detect_contradictions(query="Is it in stock?", rows=rows) == []


def test_current_evidence_is_not_displaced_by_scheduled_or_expired_policy() -> None:
    clock = datetime(2026, 12, 7, 16, tzinfo=UTC)
    claims = [
        _claim(0, source="current", effective_at="2026-01-01", authority_score=0.4,
               superseded_by="next", superseded_at="2027-01-01"),
        _claim(1, source="scheduled", valid_from="2027-01-01", authority_score=1),
        _claim(2, source="expired", valid_until="2026-12-07T15:00:00Z", authority_score=0.99),
    ]
    con = resolve_contradiction(Contradiction("deadline", claims), evaluated_at=clock)
    assert (con.resolution, con.winner_index) == ("resolved_freshness", 0)
    assert con.to_dict()["claims"][0]["superseded"] is False
    section = format_contradiction_section([con])
    assert "current" in section
    assert "2026-12-07T16:00:00+00:00" in section
    assert "do not generalize" in section

    future = resolve_contradiction(con, evaluated_at=datetime(2027, 1, 2, tzinfo=UTC))
    assert future.winner_index == 1
    assert future.to_dict()["claims"][0]["superseded"] is True


@pytest.mark.parametrize("fields", [
    {"valid_from": "2026-02-30"},
    {"valid_until": "2026-12-08T00:00:00"},
    {"superseded_at": False, "superseded_by": "new"},
])
def test_malformed_applicability_does_not_fall_back_to_authority(fields) -> None:
    clock = datetime(2026, 12, 7, 16, tzinfo=UTC)
    claims = [
        _claim(0, effective_at="2026-01-01", authority_score=0.35),
        _claim(1, authority_score=1, **fields),
    ]
    con = resolve_contradiction(Contradiction("deadline", claims), evaluated_at=clock)
    assert (con.resolution, con.winner_index) == ("unresolved", None)
    assert "applicability date" in con.rationale


@pytest.mark.parametrize("expiry", ["2026-12-07", "2026-12-07T16:00:00Z"])
def test_no_claim_applicable_at_evaluated_time_is_unresolved(expiry) -> None:
    clock = datetime(2026, 12, 7, 16, tzinfo=UTC)
    claims = [
        _claim(0, valid_until=expiry),
        _claim(1, valid_from="2026-12-08"),
    ]
    con = resolve_contradiction(Contradiction("deadline", claims), evaluated_at=clock)
    assert (con.resolution, con.winner_index) == ("unresolved", None)
    assert "do not use them as current evidence" in format_contradiction_section([con])


@pytest.mark.asyncio
async def test_live_assessor_uses_retrieval_dates_not_model_or_publication_dates(monkeypatch) -> None:
    from app.services import model_router

    async def complete(_task, prompt, **kwargs):
        return SimpleNamespace(content=(
            '{"contradictions":[{"subject":"deadline","claims":'
            '[{"index":0,"claim":"Monday","valid_from":"2090-01-01"},'
            '{"index":1,"claim":"Friday","superseded_at":"2020-01-01"}]}]}'
        ))

    monkeypatch.setattr(model_router, "get_model_router", lambda: SimpleNamespace(complete=complete))
    clock = datetime(2026, 12, 7, 16, tzinfo=UTC)
    rows = [
        {"source": "the handbook", "content": "Monday", "effective_at": "2026-01-01",
         "valid_until": "2026-12-08", "authority_score": 0.85},
        {"source": "news bulletin", "content": "Friday", "published_at": "2026-12-06",
         "authority_score": 0.85},
    ]
    [unresolved] = await detect_contradictions(query="What is the deadline?", rows=rows, evaluated_at=clock)
    assert (unresolved.resolution, unresolved.winner_index) == ("unresolved", None)
    assert unresolved.to_dict()["claims"][1]["as_of"] == "2026-12-06"
    rows[1]["valid_from"] = "2026-12-08"
    [current] = await detect_contradictions(query="What is the deadline?", rows=rows, evaluated_at=clock)
    assert (current.resolution, current.winner_index) == ("resolved_freshness", 0)


@pytest.mark.asyncio
async def test_default_runtime_does_not_prefer_future_policy_from_question_prose(monkeypatch) -> None:
    from app.services import model_router

    async def complete(_task, prompt, **kwargs):
        return SimpleNamespace(content=(
            '{"contradictions":[{"subject":"deadline","claims":'
            '[{"index":0,"claim":"Monday"},{"index":1,"claim":"Friday"}]}]}'
        ))

    monkeypatch.setattr(model_router, "get_model_router", lambda: SimpleNamespace(complete=complete))
    rows = [
        {"source": "current", "content": "Monday", "effective_at": "2020-01-01", "authority_score": 0.85},
        {"source": "scheduled", "content": "Friday", "effective_at": "2090-01-01", "authority_score": 1},
    ]
    [con] = await detect_contradictions(query="What will change in 2090?", rows=rows)
    assert con.winner_index == 0
    assert "do not generalize" in format_contradiction_section([con])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("claims", "expected"),
    [
        (("Resolves on Monday", "Resolves on Friday"), True),
        (("Resolves on Tuesday", "Resolves on Friday"), False),
        (("outside shown excerpt", "Resolves on Friday"), False),
        (("Resolves on Mon", "Resolves on Friday"), False),
        (("Resolves on", "Resolves on"), False),
        (("Resolves on Friday", "Resolves on Monday"), False),
    ],
)
async def test_conflict_claims_must_match_their_displayed_source(monkeypatch, claims, expected):
    from app.services import model_router

    async def complete(_task, prompt, **kwargs):
        assert "outside shown excerpt" not in prompt
        return SimpleNamespace(content=json.dumps({
            "contradictions": [{"subject": "resolution date", "claims": [
                {"index": index, "claim": claim} for index, claim in enumerate(claims)
            ]}],
        }))

    monkeypatch.setattr(model_router, "get_model_router", lambda: SimpleNamespace(complete=complete))
    rows = [
        {"source": "service record", "content": "Resolves on\n   Monday" + " " + "X" * 420
         + " outside shown excerpt", "authority_score": 0.9},
        {"source": "operations record", "content": "Resolves on Friday", "authority_score": 0.5},
    ]
    found = await detect_contradictions(query="When is resolution due?", rows=rows)
    if expected:
        assert len(found) == 1
        assert found[0].winner_index == 0
        assert found[0].claims[0]["claim"] == "Resolves on Monday"
    else:
        assert found == []
