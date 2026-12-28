"""M1 execute refusals (b) and (c) from Integration's combined registered run.

(b) ``compile_objective_approval_candidate`` refused every ticket step of an
    installed SLA Rescue Play: Marketplace pre-wires the customer's connector
    (``config.connector_id``) and the compiler refused any preset connector. It
    now accepts a preset only when it is exactly the bound connector.
(c) ``_execute_workflow`` read the Play binding from ``get_workflow_def``, which
    prefers the ``workflows`` contract row. That row's config never carries the
    binding for a Marketplace install (and the legacy->contract mirror failed on
    a ``version`` column the contract table does not have). The binding is now
    read where ``bind_play_to_workflow`` writes it, and the mirror retries
    without ``version``.

The workflow under test is the real installed shape: the published
``msp3-play-sla-rescue`` steps through Marketplace ``_resolve_workflow_steps``
(connector pre-wiring) and ``definition_with_sequential_graph``.
"""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.marketplace.seed_catalog import catalog_assets_by_slug
from app.marketplace.service import _resolve_workflow_steps
from app.services import objective_capability_binding as binding

ORG, ENV, ACTOR, GOAL, PARENT, REVISION, WF = (str(UUID(int=i)) for i in range(101, 108))
CONNECTOR, OTHER = str(UUID(int=181)), str(UUID(int=182))
ACTION = "freshservice.tickets.update_status"
SCOPE = binding.BindingScope(ORG, "synthetic", ENV, ACTOR, GOAL, REVISION, "sla-rescue")


def _installed_definition(connector: str | None = CONNECTOR) -> dict:
    asset = catalog_assets_by_slug()["msp3-play-sla-rescue"]
    steps = _resolve_workflow_steps(asset.config["workflow_steps"], agent_ids={},
                                    connector_ids={"freshservice": connector} if connector else {})
    return definition_with_sequential_graph(steps)


def _prepared_plan() -> dict:
    sealed = {
        "version": 1, "action": ACTION,
        "scope": {**SCOPE.__dict__, "revision_id": PARENT},
        "connector_id": CONNECTOR, "connector_revision": "2026-12-12T10:00:00+00:00",
        "provider_workspace_id": 7, "provider_client_id": 9, "record_id": 42,
        "target_status": 4, "observed_status": 2, "due_by": "2026-12-14T12:00:00Z",
    }
    return {"id": REVISION, "org_id": ORG, "goal_id": GOAL, "estimated_impact": {
        "capabilityInputBinding": sealed, "bindingDispatchable": False,
        "environmentId": ENV, "bindingParentId": PARENT}}


def _ticket_steps(definition: dict) -> dict[str, dict]:
    return {s["config"]["action"]: s["config"] for s in definition["steps"]
            if str((s.get("config") or {}).get("action", "")).startswith("freshservice.tickets.")}


def test_installed_play_prewires_the_customer_connector_on_every_ticket_step():
    configs = _ticket_steps(_installed_definition())
    assert set(configs) == {"freshservice.tickets.get", "freshservice.tickets.activities", ACTION}
    assert {c["connector_id"] for c in configs.values()} == {CONNECTOR}


@pytest.mark.parametrize("preset", [CONNECTOR, CONNECTOR.upper(), None])
def test_compile_accepts_the_bound_connector_preset_and_binds_every_ticket_step(preset):
    definition = _installed_definition(preset or CONNECTOR)
    if preset is None:  # without the preset (as before Marketplace pre-wiring) it still compiles
        for step in definition["steps"]:
            if str((step.get("config") or {}).get("action", "")).startswith("freshservice.tickets."):
                step["config"].pop("connector_id", None)
    candidate = binding.compile_objective_approval_candidate(scope=SCOPE, prepared_plan=_prepared_plan(),
                                                             definition=definition)
    configs = _ticket_steps(candidate["definition"])
    assert configs[ACTION]["params"] == {"connector_id": CONNECTOR, "ticket_id": 42, "status": 4}
    assert configs["freshservice.tickets.get"]["params"] == {"connector_id": CONNECTOR, "ticket_id": 42, "include": "stats"}
    assert configs["freshservice.tickets.activities"]["params"] == {"connector_id": CONNECTOR, "ticket_id": 42}
    assert {c["connector_id"] for c in configs.values()} == {CONNECTOR}  # canonical form
    assert all("param_sources" not in c for c in configs.values())
    assert candidate["approval_scope"]["allowed_write_targets"]


@pytest.mark.parametrize("action", [ACTION, "freshservice.tickets.get", "freshservice.tickets.activities"])
@pytest.mark.parametrize("preset", [OTHER, "not-a-uuid", 181, {"id": CONNECTOR}])
def test_compile_refuses_a_different_or_malformed_preset_connector(action, preset):
    definition = _installed_definition()
    _ticket_steps(definition)[action]["connector_id"] = preset
    message = "write inputs" if action == ACTION else "ticket read inputs"
    with pytest.raises(binding.CapabilityBindingRequired, match=message):
        binding.compile_objective_approval_candidate(scope=SCOPE, prepared_plan=_prepared_plan(), definition=definition)


@pytest.mark.parametrize("drift", ["params", "args", "paramSources", "param_sources"])
def test_other_input_drift_stays_refused_with_the_bound_preset(drift):
    definition = _installed_definition()
    config = _ticket_steps(definition)[ACTION]
    config[drift] = {"ticket_id": 99} if drift != "param_sources" else {"ticket_id": "$OTHER", "status": "$TARGET_STATUS"}
    with pytest.raises(binding.CapabilityBindingRequired):
        binding.compile_objective_approval_candidate(scope=SCOPE, prepared_plan=_prepared_plan(), definition=definition)


def test_compile_does_not_mutate_the_installed_definition():
    definition = _installed_definition()
    before = deepcopy(definition)
    binding.compile_objective_approval_candidate(scope=SCOPE, prepared_plan=_prepared_plan(), definition=definition)
    assert definition == before


# ---------------------------------------------------------------- (c) Play binding read


class _APIError(Exception):
    """Stands in for the PostgREST client error (its message is all the mirror inspects)."""


class _Rows:
    def __init__(self, tables: dict[str, list[dict]], fail_version: bool = False):
        self.tables, self.fail_version, self.upserts = tables, fail_version, []

    def table(self, name):
        store = self

        class _Q:
            def __init__(self):
                self.filters, self.payload = {}, None

            def select(self, *_a):
                return self

            def eq(self, key, value):
                self.filters[key] = value
                return self

            def limit(self, *_a):
                return self

            def upsert(self, row, **_k):
                self.payload = dict(row)
                return self

            def execute(self):
                if self.payload is not None:
                    store.upserts.append(self.payload)
                    if store.fail_version and "version" in self.payload:
                        raise _APIError("{'code': 'PGRST204', 'message': \"Could not find the 'version' column of 'workflows' in the schema cache\"}")
                    return SimpleNamespace(data=[self.payload])
                rows = [r for r in store.tables.get(name, []) if all(r.get(k) == v for k, v in self.filters.items())]
                return SimpleNamespace(data=rows)

        return _Q()


def _play():
    return {"key": "sla-rescue", "version": "1", "execution_authority": "canonical_workflow_runtime"}


def test_stored_binding_is_read_from_workflow_defs_not_the_contract_mirror():
    from app.plays.workflow_bindings import stored_play_binding
    from app.workflows.repository import get_workflow_def

    client = _Rows({
        "workflows": [{"id": WF, "org_id": ORG, "name": "SLA Rescue", "config": {"marketplaceAssetId": "a"}, "nodes": [], "edges": []}],
        "workflow_defs": [{"id": WF, "org_id": ORG, "config": {"marketplaceAssetId": "a", "play": _play()}}],
    })
    from app.plays.workflow_bindings import play_binding_for_workflow

    # What execute used to check: the contract row, which carries no binding.
    assert play_binding_for_workflow(get_workflow_def(client, ORG, WF), expected_play_key="sla-rescue") is None
    assert stored_play_binding(client, ORG, WF, expected_play_key="sla-rescue")["key"] == "sla-rescue"
    assert stored_play_binding(client, ORG, WF, expected_play_key="other-play") is None
    assert stored_play_binding(client, "other-org", WF, expected_play_key="sla-rescue") is None


def test_contract_only_binding_is_not_trusted():
    """A binding that exists only on the mirror (e.g. a failed unbind mirror) does not authorize a Play run."""
    from app.plays.workflow_bindings import stored_play_binding

    client = _Rows({
        "workflows": [{"id": WF, "org_id": ORG, "config": {"play": _play()}}],
        "workflow_defs": [{"id": WF, "org_id": ORG, "config": {"marketplaceAssetId": "a"}}],
    })
    assert stored_play_binding(client, ORG, WF, expected_play_key="sla-rescue") is None
    assert stored_play_binding(_Rows({"workflows": client.tables["workflows"]}), ORG, WF, expected_play_key="sla-rescue") is None


def test_execute_checks_the_stored_binding():
    """The registered execute path calls the stored-binding read (not the contract row) for a Play run."""
    import inspect

    from app.routers import workflows

    source = inspect.getsource(workflows._open_workflow_run)
    assert "stored_play_binding(" in source and "play_binding_for_workflow(" not in source


def test_mirror_retries_without_version_when_the_contract_table_has_none():
    from app.workflows.schema_sync import sync_legacy_workflow_to_contract

    client = _Rows({}, fail_version=True)
    sync_legacy_workflow_to_contract(client, workflow_id=WF, org_id=ORG, name="SLA Rescue", status="active",
                                     definition={"steps": []}, config={"play": _play()}, version="1")
    assert [("version" in row) for row in client.upserts] == [True, False]
    assert client.upserts[-1]["config"]["play"]["key"] == "sla-rescue"


def test_mirror_does_not_retry_unrelated_failures(caplog):
    from app.workflows.schema_sync import sync_legacy_workflow_to_contract

    class _Broken(_Rows):
        def table(self, name):
            q = super().table(name)
            q.execute = lambda: (_ for _ in ()).throw(_APIError("permission denied for table workflows"))
            return q

    client = _Broken({})
    sync_legacy_workflow_to_contract(client, workflow_id=WF, org_id=ORG, name="SLA Rescue", version="1")
    assert "schema_sync legacy->contract failed" in caplog.text
