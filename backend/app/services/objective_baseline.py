"""The baseline an objective is measured against, and the run read that stands in for it.

Owner decision 2 (#638), Nexus conditions:
- Core never invents a numeric baseline. The objective records its basis: ``ledger_value``
  (a verified ledger value existed at confirm) or ``none_yet`` (no verified value yet, with
  the verified result count). Progress is later reported on that same basis.
- Unattended auto-confirm no longer requires a ledger baseline. Instead, every runnable
  Play's workflow must read evidence before its first write, with a read that stops the
  run when it returns no records (``require_records``). That read is the run's own
  baseline evidence, and its record ids are kept on the read step's output.
"""
from __future__ import annotations

import math
from itertools import pairwise
from typing import Any

BASIS_LEDGER_VALUE = "ledger_value"
BASIS_NONE_YET = "none_yet"
_MAX_EVIDENCE_IDS = 50


def _finite(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def baseline_basis(baseline: dict[str, Any] | None) -> str:
    """``ledger_value`` only for a numeric verified value; anything else is ``none_yet``."""
    row = baseline if isinstance(baseline, dict) else {}
    value = row.get("value")
    numeric = _finite(value)
    return BASIS_LEDGER_VALUE if numeric and row.get("status") == "verified" else BASIS_NONE_YET


def _is_write_step(step: dict[str, Any]) -> bool:
    from app.services.canvas_write_gate import EXTERNAL_WRITE_STEP_TYPES
    from app.services.catalog_write_authority import (
        invoke_action_requires_write_approval,
    )

    step_type = str(step.get("type") or "")
    if step_type in EXTERNAL_WRITE_STEP_TYPES:
        return True
    config = step.get("config") if isinstance(step.get("config"), dict) else {}
    action = str(config.get("action") or config.get("tool_action") or "").strip()
    return step_type == "invoke_tool" and bool(action) and invoke_action_requires_write_approval(action)


def first_write_follows_evidence_read(definition: dict[str, Any] | None) -> bool:
    """True when a ``require_records`` read comes before the definition's first write.

    Steps are taken in definition order, which is execution order only for a sequential
    workflow; a definition whose graph is not one chain in that order is refused rather than
    judged (Nexus 7676208829). A definition with no write is trivially guarded.
    """
    steps = (definition or {}).get("steps") if isinstance(definition, dict) else None
    steps = [s for s in steps if isinstance(s, dict)] if isinstance(steps, list) else []
    if not _runs_in_step_order(definition, steps):
        return False
    for step in steps:
        if not isinstance(step, dict):
            continue
        config = step.get("config") if isinstance(step.get("config"), dict) else {}
        if _is_write_step(step):
            return False
        if step.get("type") == "invoke_tool" and config.get("require_records"):
            return True
    return True


def _runs_in_step_order(definition: Any, steps: list[dict[str, Any]]) -> bool:
    """True when the definition's graph, if any, is exactly the chain of its steps in order."""
    if not isinstance(definition, dict):
        return True
    graph = definition.get("graph") if isinstance(definition.get("graph"), dict) else {}
    # Edges in either place the runtime reads them: the graph block or the top level.
    blocks = [graph.get("edges"), definition.get("edges")]
    if not any(isinstance(b, list) for b in blocks) and "nodes" not in graph and "nodes" not in definition:
        return True
    edges = [e for b in blocks if isinstance(b, list) for e in b]
    # The runtime's edge keys (graph_model.build_execution_graph).
    pairs = {(str(e.get("from_node_id") or e.get("from") or ""), str(e.get("to_node_id") or e.get("to") or ""))
             for e in edges if isinstance(e, dict)}
    ids = [str(s.get("id") or "") for s in steps]
    # The nodes the runtime builds the graph from. A node outside the chain (one with no edges)
    # would be an entry node and run first, before the evidence read (Nexus N5).
    nodes = graph.get("nodes") or definition.get("nodes") or []
    node_ids = {str(n.get("id") or "") for n in nodes if isinstance(n, dict)} if isinstance(nodes, list) else set()
    if node_ids and node_ids != set(ids):
        return False
    return pairs == set(pairwise(ids))


def run_read_evidence(step_id: str, action: str, record_ids: set[str]) -> dict[str, Any]:
    """What a guarded read records as the run's own baseline evidence (no numeric value)."""
    ids = sorted(record_ids)
    return {"basis": "run_read", "stepId": step_id, "action": action, "recordCount": len(ids),
            "recordIds": ids[:_MAX_EVIDENCE_IDS], "truncated": len(ids) > _MAX_EVIDENCE_IDS}


def progress_on_basis(baseline: dict[str, Any] | None, current: Any, direction: Any) -> dict[str, Any]:
    """Progress stated on the basis the objective recorded at confirm, never another one.

    ``ledger_value``: the change from that recorded value, signed so improvement is positive.
    ``none_yet``: no change is computed, because there is no number to compare against; the
    current verified value counts results verified since, starting from 0 verified results.
    A contract stored before ``basis`` existed is read with ``baseline_basis``.
    """
    row = baseline if isinstance(baseline, dict) else {}
    basis = row.get("basis") if row.get("basis") in {BASIS_LEDGER_VALUE, BASIS_NONE_YET} else baseline_basis(row)
    numeric = _finite(current)
    start_value = row.get("value")
    if basis == BASIS_LEDGER_VALUE and _finite(start_value):
        start = float(start_value)
        change = (start - float(current) if direction == "decrease" else float(current) - start) if numeric else None
        return {"basis": basis, "change": change if _finite(change) else None,
                "measuredAs": "Change from the verified ledger value recorded when the objective was confirmed."}
    count = row.get("verifiedResultCount") if isinstance(row.get("verifiedResultCount"), int) else 0
    return {"basis": BASIS_NONE_YET, "change": None,
            "measuredAs": f"No baseline value yet ({count} verified results at confirm); only results verified since count."}
