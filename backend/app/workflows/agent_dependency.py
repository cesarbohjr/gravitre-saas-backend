"""Dependencies on a workflow agent's analysis, distinct from execution order."""
from typing import Any

from app.workflows.binding_validation import _iter_binding_specs
from app.workflows.branching import ConditionError, _tokenize, slug


class AgentAnalysisFailed(Exception):
    def __init__(self, output: dict[str, Any]):
        super().__init__("Workflow agent reported an error")
        self.output = output


def uses_agent_output(step: dict, producer: str, *, immediate: bool = False) -> bool:
    cfg = step.get("config") or {}
    meta = step.get("metadata") or cfg.get("metadata") or {}
    if any(isinstance(spec, dict) and producer in (spec.get("from_step"), spec.get("fromStep"))
           for _, spec in _iter_binding_specs(cfg)):
        return True
    if producer in (cfg.get("receipt_readback_from"), cfg.get("source_step_id"), meta.get("source_step_id")):
        return True
    if step.get("type") == "agent":
        if cfg.get("briefing_from_steps") or meta.get("briefing_from_steps") or meta.get("next_agent_id"):
            return True
        if producer in (meta.get("select_members") or {}).values():
            return True
        stage = meta.get("select_stage") or {}
        return producer in (stage.get("read"), stage.get("evidence"))
    if step.get("type") != "condition":
        return False
    if immediate and cfg.get("strategy") in {"ai-assisted", "hybrid"}:
        return True
    aliases = cfg.get("node_aliases") or {}
    expressions = [cfg.get("expression") or cfg.get("condition")]
    expressions.extend(path.get("condition") for path in cfg.get("paths") or [] if isinstance(path, dict))
    for expression in expressions:
        try:
            tokens = _tokenize(str(expression or ""))
        except ConditionError:
            continue  # the condition evaluator reports invalid expressions itself
        for kind, word in tokens:
            if kind != "word":
                continue
            parts = word.split(".")
            if immediate and parts[0].lower() == "input":
                return True
            if len(parts) > 1 and parts[0].lower() == "steps":
                if producer in (parts[1], aliases.get(parts[1]), aliases.get(slug(parts[1]))):
                    return True
    return False
