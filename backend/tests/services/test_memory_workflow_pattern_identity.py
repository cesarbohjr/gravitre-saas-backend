"""A repeated failure is remembered per workflow, by name, and a failed name lookup never stops detection."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.memory_promotion_service import MemoryPromotionService

ORG = "org-1"


class _Query:
    def __init__(self, rows: list[dict[str, Any]], fails: bool) -> None:
        self._rows, self._fails = rows, fails

    def __getattr__(self, _name: str) -> Any:
        return lambda *_a, **_k: self

    def execute(self) -> SimpleNamespace:
        if self._fails:
            raise RuntimeError("unavailable")
        return SimpleNamespace(data=self._rows)


@pytest.mark.parametrize("names_fail", [False, True])
def test_same_named_workflows_stay_separate(names_fail: bool) -> None:
    runs = [{"workflow_id": wf, "status": "failed", "error_message": "Timed out"} for wf in ("wf-1", "wf-2") for _ in range(3)]
    tables = {"workflow_runs": runs, "workflow_defs": [{"id": wf, "name": "Close tickets"} for wf in ("wf-1", "wf-2")]}
    service = MemoryPromotionService(settings=SimpleNamespace())
    client = SimpleNamespace(table=lambda name: _Query(tables.get(name, []), names_fail and name != "workflow_runs"))
    service._client = lambda: client  # type: ignore[method-assign]
    seen: list[dict[str, Any]] = []
    service._upsert_candidate = lambda _client, **kw: seen.append(kw) or kw  # type: ignore[method-assign]

    asyncio.run(service.detect_workflow_pattern_candidates(ORG))

    assert len({row["fingerprint_text"] for row in seen}) == 2
    # The identity stored before names were shown, so an earlier rejection still applies.
    assert seen[0]["fingerprint_text"] == "Workflow wf-1 has failed 3 times in the last 30 days. Most recent error: Timed out"
    start = "A workflow" if names_fail else "\u201cClose tickets\u201d"
    assert all(row["content"].startswith(f"{start} has failed 3 times") and "wf-" not in row["content"] for row in seen)
