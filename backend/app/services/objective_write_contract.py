"""The capability contract for an Objective's governed write, for any connector (D08 / C06).

An Objective input confirmation binds one governed write: the catalog action, the
connector that runs it, its typed arguments and, when the write changes an existing
record, a fresh source-of-record read of that record. Everything here comes from
shared registries, never from a provider name:

- the catalog ``ActionSpec`` says the action exists, is a governed write
  (``invoke_action_requires_write_approval``) and gives its JSON input schema;
- the outcome-pack ``VerificationRecipeConfig`` whose ``match_actions`` include the
  action says which argument names the record (``record_id_fields``) and which
  catalog read re-reads it (``read_action`` with ``record_id_param``).

A write with no input schema, or with no recipe for its own system, is not eligible:
it can be recommended but not confirmed for execution. This module only reads.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_JSON_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
}
MAX_ARGUMENT_BYTES = 16_384

# Objective-only input contracts for governed catalog writes whose ActionSpec carries no
# ``input_schema``. Each entry is founder-approved for its one action; this is never a
# generic fallback to inferred or hand-tuned parameters, and it changes nothing for the
# catalog, the assistant or write routing. A spec that has its own schema always wins.
OBJECTIVE_WRITE_INPUT_SCHEMAS: dict[str, dict[str, Any]] = {
    # NEXUS deals_won preflight: member confirmation v2 for pipeline-progression and
    # stalled-deal-recovery. Founder ruling (2026-12-21): only the approved next-step field.
    # No stage, amount, close date, pipeline or any other property: a Play can never mark
    # its own deal won; a win counts only from a later independent read of the same deal.
    "hubspot.deals.update": {
        "type": "object",
        "properties": {
            "deal_id": {"type": "string"},
            "properties": {
                "type": "object",
                "properties": {"hs_next_step": {"type": "string", "pattern": r"\S", "maxLength": 2000}},
                "required": ["hs_next_step"],
                "additionalProperties": False,
                "minProperties": 1,
            },
            "connector_id": {"type": "string"},
        },
        "required": ["deal_id", "properties"],
        "additionalProperties": False,
    },
}


class WriteContractUnavailable(ValueError):
    """The action is not an eligible governed write, or its inputs do not satisfy its contract."""


@dataclass(frozen=True)
class WriteContract:
    action: str
    vendor: str
    input_schema: dict[str, Any]
    # The argument that names the record the write changes (None for a create).
    record_param: str | None
    # The catalog read that re-reads that record, and its id parameter.
    read_action: str | None
    read_record_param: str | None
    recipe_key: str | None


def action_vendor(action: Any) -> str:
    if not isinstance(action, str) or "." not in action:
        raise WriteContractUnavailable("Select a catalog action")
    vendor = action.split(".", 1)[0]
    if not vendor:
        raise WriteContractUnavailable("Select a catalog action")
    return vendor


def resolve_write_contract(action: Any) -> WriteContract:
    """The contract for one catalog write, or ``WriteContractUnavailable``."""
    from app.connectors.action_catalog.registry import get_action_spec
    from app.outcome_packs.registry import verification_recipes
    from app.services.catalog_write_authority import (
        invoke_action_requires_write_approval,
    )

    vendor = action_vendor(action)
    spec = get_action_spec(action)
    if spec is None or str(getattr(spec, "id", "") or "") != action:
        raise WriteContractUnavailable("The action is not in the catalog")
    if not invoke_action_requires_write_approval(action):
        raise WriteContractUnavailable("The action is not a governed write")
    schema = getattr(spec, "input_schema", None)
    if not schema and action in OBJECTIVE_WRITE_INPUT_SCHEMAS:
        import copy
        schema = copy.deepcopy(OBJECTIVE_WRITE_INPUT_SCHEMAS[action])
    if not isinstance(schema, dict) or schema.get("type") != "object" or not isinstance(schema.get("properties"), dict):
        raise WriteContractUnavailable("The action has no typed input contract")

    properties = set(schema["properties"])
    recipes = []
    for _pack, recipe in verification_recipes():
        if action in recipe.match_actions and recipe.source_system == vendor:
            recipes.append(recipe)
    if not recipes:
        raise WriteContractUnavailable("The action has no source-of-record verification for its system")
    # Several packs may register the same recipe; they must agree on how to re-read it.
    shapes = {(r.read_action, r.record_id_param, tuple(r.record_id_fields)) for r in recipes}
    if len(shapes) != 1:
        raise WriteContractUnavailable("The action's verification recipes disagree")
    recipe = recipes[0]
    if action_vendor(recipe.read_action) != vendor:
        raise WriteContractUnavailable("The verification read is for another system")
    read_spec = get_action_spec(recipe.read_action)
    if read_spec is None or invoke_action_requires_write_approval(recipe.read_action):
        raise WriteContractUnavailable("The verification read is not a catalog read")

    # The first plain argument name the recipe lists that the write accepts.
    record_param = next(
        (field for field in recipe.record_id_fields if "." not in field and field in properties), None
    )
    return WriteContract(
        action=action,
        vendor=vendor,
        input_schema=schema,
        record_param=record_param,
        read_action=recipe.read_action if record_param else None,
        read_record_param=recipe.record_id_param if record_param else None,
        recipe_key=recipe.key,
    )


def _type_ok(value: Any, declared: Any) -> bool:
    names = declared if isinstance(declared, list) else [declared]
    for name in names:
        kinds = _JSON_TYPES.get(str(name))
        if kinds is None:
            continue
        if isinstance(value, bool) and name in {"integer", "number"}:
            continue
        if isinstance(value, kinds):
            return True
    return False


def _no_placeholder(value: Any) -> bool:
    if isinstance(value, str):
        return not value.startswith("$")
    if isinstance(value, dict):
        return all(isinstance(k, str) and _no_placeholder(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_no_placeholder(v) for v in value)
    return value is None or isinstance(value, (bool, int, float))


def _check_object(name: str, value: dict[str, Any], declared: dict[str, Any]) -> None:
    """One nested level: declared field types, required fields, closure and text patterns."""
    import re

    fields = declared["properties"]
    if declared.get("additionalProperties") is False and set(value) - set(fields):
        raise WriteContractUnavailable(f"{name} may only set: " + ", ".join(sorted(fields)))
    for field in declared.get("required") or []:
        if field not in value:
            raise WriteContractUnavailable(f"{name} must set {field}")
    for field, item in value.items():
        spec = fields.get(field)
        if not isinstance(spec, dict):
            continue
        if "type" in spec and not _type_ok(item, spec["type"]):
            raise WriteContractUnavailable(f"{name}.{field} has the wrong type")
        if isinstance(item, str):
            if "pattern" in spec and not re.search(spec["pattern"], item):
                raise WriteContractUnavailable(f"{name}.{field} must be a confirmed value")
            if "maxLength" in spec and len(item) > int(spec["maxLength"]):
                raise WriteContractUnavailable(f"{name}.{field} is too long")


def validate_arguments(contract: WriteContract, arguments: Any, *, connector_id: str) -> dict[str, Any]:
    """Literal arguments that satisfy the action's input schema, bound to ``connector_id``.

    Every required property is present, every value has a declared type, nothing
    outside the schema is accepted when it is closed, and no value is an unresolved
    ``$PLACEHOLDER``. ``connector_id`` is always the selected connector.
    """
    import json

    if not isinstance(arguments, dict) or not arguments:
        raise WriteContractUnavailable("Provide the write's arguments")
    schema = contract.input_schema
    properties: dict[str, Any] = schema.get("properties") or {}
    if "connector_id" in arguments and str(arguments["connector_id"]) != connector_id:
        raise WriteContractUnavailable("The arguments name another connector")
    # Every governed invoke names its connector; it is always the selected one.
    bound = {**arguments, "connector_id": connector_id}
    closed = schema.get("additionalProperties") is False
    for key, value in bound.items():
        if not isinstance(key, str) or not key:
            raise WriteContractUnavailable("Argument names must be text")
        if key == "connector_id":
            continue
        declared = properties.get(key)
        if declared is None:
            if closed:
                raise WriteContractUnavailable(f"The action does not accept {key}")
            continue
        if "type" in declared and not _type_ok(value, declared["type"]):
            raise WriteContractUnavailable(f"{key} has the wrong type")
        if not _no_placeholder(value):
            raise WriteContractUnavailable(f"{key} must be a confirmed value")
        if isinstance(value, dict) and len(value) < int(declared.get("minProperties") or 0):
            raise WriteContractUnavailable(f"{key} must not be empty")
        if isinstance(value, dict) and isinstance(declared.get("properties"), dict):
            _check_object(key, value, declared)
    missing = [key for key in schema.get("required") or [] if bound.get(key) in (None, "")]
    if contract.record_param and bound.get(contract.record_param) in (None, ""):
        missing.append(contract.record_param)
    if missing:
        raise WriteContractUnavailable("Missing required arguments: " + ", ".join(sorted(set(missing))))
    try:
        encoded = json.dumps(bound, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise WriteContractUnavailable("Arguments must be plain JSON values") from exc
    if len(encoded.encode()) > MAX_ARGUMENT_BYTES:
        raise WriteContractUnavailable("Arguments are too large")
    return json.loads(encoded)


def record_id(contract: WriteContract, arguments: dict[str, Any]) -> str | None:
    if not contract.record_param:
        return None
    value = arguments.get(contract.record_param)
    if isinstance(value, bool) or not isinstance(value, (str, int)) or str(value).strip() == "":
        raise WriteContractUnavailable("Select the record the write changes")
    return str(value)
