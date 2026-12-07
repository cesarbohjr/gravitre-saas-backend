"""Knowledge Fabric uses one chronological validity window for retrieval."""
from datetime import UTC, date, datetime

import pytest

from app.knowledge_fabric.temporal import attach_temporal_aliases, document_is_currently_valid

NOW = "2026-12-07T15:00:00Z"


@pytest.mark.parametrize(("doc", "expected"), [
    (None, True),
    ({}, True),
    ({"effective_at": None, "valid_until": None}, True),
    ({"effective_at": "2026-12-07T07:00:00-08:00"}, True),
    ({"valid_from": "2026-12-07T07:00:01-08:00"}, False),
    ({"effective_at": "2026-12-08"}, False),
    ({"valid_until": "2026-12-07T08:00:00-08:00"}, True),
    ({"superseded_at": "2026-12-07T16:00:00+02:00"}, False),
    ({"valid_until": "2026-12-07T17:00:00+02:00"}, False),
    ({"valid_from": "2026-12-07", "valid_until": "2026-12-08"}, True),
    ({"valid_until": "2026-12-07"}, False),
    ({"valid_from": date(2026, 12, 7), "superseded_at": datetime(2026, 12, 8, tzinfo=UTC)}, True),
    ({"valid_from": "2026-12-08", "superseded_at": "2026-12-07"}, False),
    ({"valid_from": "2026-12-07", "superseded_at": "2026-12-07"}, False),
    ({"valid_from": "2026-12-07T09:00:00"}, False),
    ({"effective_at": "2026-02-30"}, False),
    ({"valid_until": ""}, False),
    ({"effective_at": False}, False),
    ({"valid_until": []}, False),
    ({"effective_at": "2026-12-05", "valid_from": "2026-12-08"}, False),
    ({"superseded_at": "2026-12-09", "valid_until": "2026-12-07"}, False),
    ({"effective_at": "2026-12-05", "valid_from": "invalid"}, False),
    ({"effective_at": "2026-12-05", "metadata": {"valid_from": "2026-12-08"}}, True),
    ({"metadata": {"effective_at": "2026-12-05", "valid_from": "2026-12-08"}}, False),
    ({"metadata": {"valid_from": False}}, False),
])
def test_current_validity_uses_typed_bounds(doc, expected):
    assert document_is_currently_valid(doc, now_iso=NOW) is expected
    assert document_is_currently_valid(attach_temporal_aliases(doc), now_iso=NOW) is expected


def test_bounded_document_rejects_unusable_reference_clock():
    doc = {"valid_from": "2026-12-07"}
    assert not document_is_currently_valid(doc, now_iso="2026-12-07T15:00:00")
    assert not document_is_currently_valid(doc, now_iso="")
