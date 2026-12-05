"""Receipt-scoped recipe input for the existing disposable measurement worker."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable
from uuid import UUID

from app.services.core_trusted_play_delivery import eligible

if TYPE_CHECKING:
    from app.services.play_outcome_measurement import RecordReader


@dataclass(frozen=True, slots=True)
class SourceScope:
    org_id: str
    environment_id: str
    run_id: str
    receipt_id: str
    connector_id: str
    connector_revision: str
    read_action: str
    record_id: str


FixtureTransport = Callable[[SourceScope, dict[str, Any]], dict[str, Any]]


def _uuid(value: Any) -> str:
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("noncanonical identifier")
    return value


def scoped_fixture_reader(
    client: Any, *, settings: Any, org_id: str, actioned_id: str, transport: FixtureTransport,
) -> RecordReader:
    """Bind just before every due read. No default transport or connector fallback."""
    from app.outcome_packs.registry import get_recipe
    from app.services.outcome_verification import is_write_action
    from app.services.play_outcome_measurement import read_params

    def read(recipe, record_id, windows):
        if not eligible(settings):
            raise RuntimeError("Scoped fixture measurement is unavailable")
        bundle = get_recipe(recipe.key)
        if (not bundle or bundle[1] != recipe or is_write_action(recipe.read_action)
                or not recipe.read_action.startswith(recipe.source_system + ".")):
            raise RuntimeError("The independent read is not the registered recipe")
        params = {"p_org": _uuid(org_id), "p_actioned": _uuid(actioned_id),
                  "p_pack": bundle[0].pack_id, "p_recipe": recipe.key,
                  "p_read": recipe.read_action, "p_record": record_id}

        def bind() -> SourceScope:
            result = client.rpc("read_core_offline_measurement_source", params).execute().data
            if not isinstance(result, dict):
                raise RuntimeError("Original Core measurement scope is unavailable")
            try:
                if (result["environment"] != "synthetic" or result["orgId"] != org_id
                        or result["recordId"] != record_id or result["readAction"] != recipe.read_action
                        or result["writeAction"] not in recipe.match_actions
                        or result["writeAction"] == recipe.read_action):
                    raise ValueError("wrong scope")
                revision = result["connectorRevision"]
                if datetime.fromisoformat(revision).utcoffset() is None:
                    raise ValueError("unsealed connector revision")
                return SourceScope(_uuid(result["orgId"]), _uuid(result["environmentId"]),
                                   _uuid(result["runId"]), _uuid(result["receiptId"]),
                                   _uuid(result["connectorId"]), revision, recipe.read_action, record_id)
            except (KeyError, TypeError, ValueError) as exc:
                raise RuntimeError("Invalid Core measurement scope") from exc

        scope = bind()

        def observed(baseline: bool) -> dict[str, Any]:
            args = read_params(recipe, record_id, windows, baseline=baseline)
            if "connector_id" in args or args.get(recipe.record_id_param) != record_id:
                raise RuntimeError("Recipe arguments cannot target a different source")
            value = transport(scope, args)
            if (not isinstance(value, dict) or value.get("id") != record_id
                    or not isinstance(value.get("data"), dict)):
                raise RuntimeError("Independent fixture did not identify the original source")
            if bind() != scope:
                raise RuntimeError("Core measurement scope changed during the read")
            return value["data"]

        current = observed(False)
        baseline = observed(True) if recipe.baseline_read else None
        return {"current": current, "baseline": baseline}

    return read
