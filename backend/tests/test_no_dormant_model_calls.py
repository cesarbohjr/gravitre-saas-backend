"""Structural guard against the dormant-model-call bug class.

A zero-argument factory called with an argument raises TypeError before its body
runs. Wrapped in `except Exception`, that becomes a silent no-op: the capability
is gone, nothing is logged above debug, and every test still passes because the
caller's fallback is a perfectly valid-looking value.

This is not hypothetical. `verification_critic_service` — the *mandatory* critic
— degraded this way on every turn, and `unified_turn_knowledge_context` lost
customer RAG entirely, both discovered only by reading a production trace.

Two rules enforced here:

  1. No zero-arg module-level factory may be called with arguments.
  2. A handler wrapping a model-invocation call may not swallow TypeError while
     logging below WARNING.

Rule 2 carries an allowlist rather than a blanket ban, because some handlers
legitimately degrade quietly. What is not legitimate is doing so for an
*argument-shape* error, which is always a bug and never a runtime condition.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"

# Attribute names that indicate the call is invoking a model.
MODEL_CALL_ATTRS = {"complete", "stream_complete", "acomplete", "chat", "embed"}

SWALLOWS = {"Exception", "BaseException", "TypeError"}
VISIBLE = {"warning", "error", "exception", "critical"}


def _py_files() -> list[Path]:
    return sorted(APP.rglob("*.py"))


def _accepts_no_arguments(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    a = node.args
    return not (a.posonlyargs or a.args or a.kwonlyargs or a.vararg or a.kwarg)


def _zero_arg_factories() -> dict[str, str]:
    """Module-level defs that accept nothing at all -> defining file."""
    found: dict[str, str] = {}
    for path in _py_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if _accepts_no_arguments(node):
                found[node.name] = str(path.relative_to(APP.parent))
    return found


def _imported_names(tree: ast.AST) -> set[str]:
    """Names this module actually imports, so we don't flag same-name methods."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names.add(alias.asname or alias.name)
    return names


# Sites known dormant as of the 2026-08-31 audit, being re-enabled one at a
# time with individual live proof (see docs/delivery/dormant-model-calls.md).
# This list may only SHRINK. A new entry means a fresh dormant call shipped;
# a stale entry means someone fixed a site without claiming credit, which the
# test also reports so the baseline cannot silently rot.
#
# All twelve sites are now fixed, so the baseline is empty. set() is explicit:
# bare braces would be an empty dict, which breaks the set-difference below with
# a TypeError instead of failing usefully.
KNOWN_DORMANT: set[str] = set()

_FIX_HISTORY = """
    # Fixed 2026-08-31 (site 1+3, atomic — the validator failing open is what
    # made the regeneration TypeError unreachable, so they could not be split):
    #   app/operators/agent_intelligence.py:931
    #   app/services/answer_validator.py:74
    # Fixed 2026-08-31 (both get_rag_service sites; the unified-turn one was
    # live-proven dormant via org_rag_error in the replan-loop artifact):
    #   app/schedulers/cache_warming_scheduler.py:48
    #   app/services/unified_turn_knowledge_context.py:201
    # Fixed 2026-08-31 (site 4). Its prompt says "Do not invent ids", so while it
    # was dormant the only thing filling connector args was heuristics and pack
    # defaults — the same path that fabricates the destructive write in
    # docs/delivery/readonly-destructive-proposal.md:
    #   app/services/schema_param_extractor.py:319
    # Fixed 2026-09-01 (site 5). While dormant, every reply to a pending action
    # that the regex fast path could not classify fell through to "ambiguous",
    # so the assistant re-asked instead of comprehending the conversation. It
    # failed safe (asks rather than guesses), which is why nobody noticed:
    #   app/services/pending_reply_classifier.py:500
    # Fixed 2026-09-01 (site 6). Worse than failing safe: on the modify-hint
    # path the fallback was "modify", not "unclear", so a reply meaning cancel
    # that happened to contain a modify hint ("don't do that") kept the plan
    # alive instead of dropping it:
    #   app/services/conversation_turn_controller.py:273
    # Fixed 2026-09-01 (site 7). Its output IS the retrieval query for the turn
    # (agent_intelligence passes refined_query into prepare_assistant_turn), so
    # every context-dependent follow-up in every non-fast mode was retrieved on
    # its own raw, unresolved text:
    #   app/services/query_rewriter.py:52
    # Fixed 2026-09-01 (sites 9 and 10, fixed together because domain classify is
    # nested inside understand() at contextual_understanding_service.py:89 and
    # neither is reachable in production without the other). Site 9 runs on every
    # streaming turn past the cache/pending-clarify returns; site 10 is the
    # documented "LLM fallback last" tier that only fires when rule confidence is
    # below 0.55, so the fallback never existed exactly when rules were least sure:
    #   app/services/contextual_understanding_service.py:225
    #   app/services/domain_intelligence_service.py:208
    # Site 8 (conversational_turn_gate.py:240) fixed. It failed closed, so it never
    # looked broken — but it decided 71.9% of real user turns (719/1000 sampled over
    # 30 days, backend/scripts/probe_turn_gate_reach.py), and the heuristic assigned
    # "mixed" only once in 1000, leaving the mixed social-ack path waiting on a call
    # that never ran.
    # Site 11 (clarification_engine.py:769) fixed — the last of the twelve. It
    # degraded to the raw question template, which is a legitimate question and
    # reads fine, so every clarifying question the platform asked was unpolished
    # and nothing ever looked wrong.
"""


def _factory_call_offenders(tree: ast.Module, rel: str, factories: dict[str, str]) -> list[str]:
    """Preserve conservative cross-module detection, but prefer known local signatures.

    A module-level definition that takes arguments cannot be a zero-argument
    definition from an unrelated module. If a same-name import exists anywhere,
    retain the conservative check rather than assuming the local binding.
    """
    imported = _imported_names(tree)
    # Stay conservative if any other binding can shadow the known definition.
    rebound = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    rebound.update(alias.asname or alias.name.split('.')[0] for n in ast.walk(tree)
                   if isinstance(n, ast.Import) for alias in n.names)
    local_defs: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            local_defs.setdefault(n.name, []).append(n)
    module_defs: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            module_defs.setdefault(n.name, []).append(n)

    offenders = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        name = node.func.id
        if name not in factories or (name not in imported and name not in local_defs):
            continue
        if not (node.args or node.keywords):
            continue
        local = module_defs.get(name, [])
        if (local and name not in imported and name not in rebound
                and all(not _accepts_no_arguments(n) for n in local_defs[name])):
            continue
        definition = rel if any(_accepts_no_arguments(n) for n in local) else factories[name]
        offenders.append(
            f"{rel}:{node.lineno}|calls {name}() with "
            f"{len(node.args) + len(node.keywords)} arg(s); "
            f"{name} is defined with none in {definition}"
        )
    return offenders


@pytest.mark.parametrize(("source", "expected"), [
    ("def _load(client, org, connector): pass\n_load(1, 2, 3)", False),
    ("def _load(): pass\n_load(1)", True),
    ("from app.catalog import _load\n_load(1)", True),
    ("def _load(client): pass\ndef run():\n    from app.catalog import _load\n    _load(1)", True),
    ("from app.catalog import _load\n_load()", False),
    ("def _load(client): pass\ndef run():\n    def _load(): pass\n    _load(1)", True),
    ("def _load(): pass\n_load(client=1)", True),
    ("def _load(client): pass\n_load = other_factory\n_load(1)", True),
])
def test_zero_arg_guard_distinguishes_local_signature_from_unrelated_factory(source, expected):
    assert bool(_factory_call_offenders(
        ast.parse(source), "app/service.py", {"_load": "app/catalog.py"}
    )) is expected


def test_no_zero_arg_factory_is_called_with_arguments() -> None:
    factories = _zero_arg_factories()
    offenders: list[str] = []

    for path in _py_files():
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
        except (SyntaxError, UnicodeDecodeError):
            continue
        offenders.extend(_factory_call_offenders(tree, path.relative_to(APP.parent).as_posix(), factories))

    found = {o.split("|", 1)[0] for o in offenders}
    detail = {o.split("|", 1)[0]: o.split("|", 1)[1] for o in offenders}

    new = sorted(found - KNOWN_DORMANT)
    assert not new, (
        "New dormant model call(s). Each raises TypeError before the factory "
        "runs, and an enclosing `except Exception` turns it into a silent "
        "no-op:\n  " + "\n  ".join(f"{k} {detail[k]}" for k in new)
    )

    fixed = sorted(KNOWN_DORMANT - found)
    assert not fixed, (
        "These sites are no longer dormant but are still listed in "
        "KNOWN_DORMANT. Remove them so the baseline keeps shrinking and cannot "
        "hide a regression:\n  " + "\n  ".join(fixed)
    )


def _handler_log_levels(handler: ast.ExceptHandler) -> set[str]:
    levels: set[str] = set()
    for node in ast.walk(handler):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"debug", "info"} | VISIBLE:
                levels.add(node.func.attr)
    return levels


def _handler_catches(handler: ast.ExceptHandler) -> set[str]:
    t = handler.type
    if t is None:
        return {"BareExcept"}
    parts = t.elts if isinstance(t, ast.Tuple) else [t]
    out: set[str] = set()
    for p in parts:
        if isinstance(p, ast.Name):
            out.add(p.id)
        elif isinstance(p, ast.Attribute):
            out.add(p.attr)
    return out


def _contains_model_call(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute):
            if child.func.attr in MODEL_CALL_ATTRS:
                return True
    return False


def test_model_call_handlers_do_not_hide_argument_errors() -> None:
    """A model call that degrades quietly must still say so above debug.

    Scoped deliberately to handlers that wrap an actual model invocation. A
    quiet fallback is a reasonable product decision; a quiet fallback that also
    hides a TypeError is how a capability disappears for months.
    """
    offenders: list[str] = []

    for path in _py_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try):
                continue
            if not any(_contains_model_call(stmt) for stmt in node.body):
                continue
            for handler in node.handlers:
                catches = _handler_catches(handler)
                if not (SWALLOWS & catches or "BareExcept" in catches):
                    continue
                # Re-raising is not swallowing. A handler that translates an
                # error into a typed exception surfaces it by definition.
                if any(isinstance(n, ast.Raise) for n in ast.walk(handler)):
                    continue
                levels = _handler_log_levels(handler)
                if levels & VISIBLE:
                    continue
                rel = path.relative_to(APP.parent)
                offenders.append(
                    f"{rel}:{handler.lineno} catches {sorted(catches)} around a "
                    f"model call and logs only {sorted(levels) or ['nothing']}"
                )

    assert not offenders, (
        "Model-invocation failures hidden below WARNING. A broken model call "
        "should be visible in production logs, not inferred months later from a "
        "trace:\n  " + "\n  ".join(sorted(offenders))
    )
