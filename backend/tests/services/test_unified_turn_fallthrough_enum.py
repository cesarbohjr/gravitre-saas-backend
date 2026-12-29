"""F10 — fallthrough_reason enum exhaustiveness + pattern matrix."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from app.services.unified_turn_classical_fallback import (
    message_requires_classical_tool_sse,
    should_defer_unified_turn_live_to_classical,
)
from app.services.unified_turn_fallthrough import (
    LIVE_FALLTHROUGH_REASONS,
    assert_known_fallthrough_reason,
    is_known_fallthrough_reason,
)


def test_known_exact_reasons():
    for reason in LIVE_FALLTHROUGH_REASONS:
        assert is_known_fallthrough_reason(reason)
        assert assert_known_fallthrough_reason(reason) == reason


def test_dynamic_prefixes_allowed():
    assert is_known_fallthrough_reason("outcome_skipped")
    assert is_known_fallthrough_reason("unhandled_kind_foo")
    assert not is_known_fallthrough_reason("invented_reason")
    with pytest.raises(ValueError):
        assert_known_fallthrough_reason("invented_reason")


@pytest.mark.parametrize(
    "reason", ["outcome_", "unhandled_kind_", "outcome_   ", "unhandled_kind_  ", "", None]
)
def test_empty_dynamic_reason_is_rejected(reason):
    """PR #611: a bare dynamic prefix names no fallthrough reason."""
    assert not is_known_fallthrough_reason(reason)
    with pytest.raises(ValueError, match="unknown fallthrough_reason"):
        assert_known_fallthrough_reason(reason)


@pytest.mark.parametrize(
    "reason", ["outcome_error", "outcome_timeout", "unhandled_kind_other", "live_disabled"]
)
def test_known_reason_remains_accepted(reason):
    assert is_known_fallthrough_reason(reason)
    assert assert_known_fallthrough_reason(reason) == reason


def test_source_mark_live_fallthrough_reasons_are_known():
    """Scan apply_unified_turn_live source for _mark_live_fallthrough string literals."""
    path = (
        Path(__file__).resolve().parents[2]
        / "app"
        / "services"
        / "unified_turn_reasoning_service.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()

    class Visitor(ast.NodeVisitor):
        def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
            name = ""
            if isinstance(node.func, ast.Name):
                name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                name = node.func.attr
            if name == "_mark_live_fallthrough" and len(node.args) >= 2:
                arg = node.args[1]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.add(arg.value)
                elif isinstance(arg, ast.JoinedStr):
                    # f"outcome_{...}" / f"unhandled_kind_{...}"
                    if arg.values and isinstance(arg.values[0], ast.Constant):
                        prefix = str(arg.values[0].value)
                        if prefix.startswith("outcome_"):
                            found.add("outcome_skipped")
                        if prefix.startswith("unhandled_kind_"):
                            found.add("unhandled_kind_x")
            self.generic_visit(node)

    Visitor().visit(tree)
    assert found, "expected at least one _mark_live_fallthrough literal"
    for reason in found:
        assert is_known_fallthrough_reason(reason), reason


# Every remaining safety-net pattern: one positive + one negative.
_PATTERN_CASES: list[tuple[str, str, bool]] = [
    (r"connectors.*connected", "What connectors are connected right now?", True),
    (r"connectors.*connected", "hello there", False),
    (r"what connectors", "what connectors do we have", True),
    (r"what connectors", "connectors maybe later", False),
    (r"getconnectorstatus", "getConnectorStatus please", False),
    (r"getconnectorstatus", "connector status please", False),
    (r"refund policy", "What is the refund policy?", False),
    (r"refund policy", "policy about shipping", False),
    (r"internal knowledge", "internal org knowledge on X", False),
    (r"internal knowledge", "external wiki", False),
    (r"fictional subsidiary", "fictional subsidiary Acme", False),
    (r"fictional subsidiary", "real subsidiary", False),
    (r"zephyr dynamics", "Zephyr Dynamics facts", False),
    (r"zephyr dynamics", "dynamics of growth", False),
    (r"outline.*plan.*tools", "outline a plan before tools", False),
    (r"outline.*plan.*tools", "outline my day", False),
    (r"plan.*before.*tools", "plan before tools please", False),
    (r"plan.*before.*tools", "plan the picnic", False),
    (r"post slack message", "post a slack message to #ops", False),
    (r"post slack message", "slack is useful", False),
    (r"create apollo contact list", "create an apollo contact list", False),
    (r"create apollo contact list", "apollo pricing", False),
    (r"searchknowledgebase", "SearchKnowledgeBase refund", False),
    (r"searchknowledgebase", "search knowledge base", False),
]


@pytest.mark.parametrize("label,message,expected", _PATTERN_CASES)
def test_defer_pattern_matrix(label: str, message: str, expected: bool):
    _ = label
    assert message_requires_classical_tool_sse(message) is expected


@pytest.mark.parametrize("one,other", [
    ("What is our refund policy?", "What is our returns policy?"),
    ("Outline a plan before you use any tools", "Sketch the steps before you use any tools"),
    ("Tell me about Zephyr Dynamics", "Tell me about Contoso"),
])
@pytest.mark.parametrize("said", [True, False, None])
def test_two_wordings_of_one_request_take_one_path(one, other, said):
    paths = {should_defer_unified_turn_live_to_classical(
        mode_key="agent", outcome_kind="knowledge_boundary", message=message, classification={"requires_action": True}, needs_tool_sse=said)
        for message in (one, other)}
    assert paths == {bool(said)}


def test_needs_tool_sse_structured_defer():
    assert should_defer_unified_turn_live_to_classical(
        mode_key="fast",
        outcome_kind="conversational_reply",
        message="anything about apollo",
        needs_tool_sse=True,
    )
    assert not should_defer_unified_turn_live_to_classical(
        mode_key="fast",
        outcome_kind="conversational_reply",
        message="anything about apollo",
        needs_tool_sse=False,
    )


# --- Recovered from historical PR #611 (e2e6c84f): cases development lacked ---


def test_live_runtime_provides_explicit_structured_handoff_decision():
    """ECO-001/011, DEC-001/018: no second wording vote after LIVE adjudication.

    Source contract only; actual deployed routing still requires traced E2E.
    """
    path = (
        Path(__file__).resolve().parents[2]
        / "app" / "services" / "unified_turn_reasoning_service.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    decisions = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else (
            node.func.attr if isinstance(node.func, ast.Attribute) else ""
        )
        if name != "should_defer_unified_turn_live_to_classical":
            continue
        decisions.append(node)
        fields = {kw.arg: kw.value for kw in node.keywords}
        assert "needs_tool_sse" in fields
        value = fields["needs_tool_sse"]
        assert isinstance(value, ast.Call)
        assert isinstance(value.func, ast.Name) and value.func.id == "bool"
        assert value.args and isinstance(value.args[0], ast.Attribute)
        assert value.args[0].attr == "needs_tool_sse"
    assert len(decisions) == 1, "one decision at LIVE/classical handoff source"
