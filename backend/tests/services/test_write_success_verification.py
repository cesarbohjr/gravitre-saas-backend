"""Phase 3 — catalog-wide success verification declarations."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services.write_success_verification import (
    build_default_verification,
    coverage_report,
    resolve_success_verification,
    success_verification_catalog,
)


def test_catalog_covers_all_mutating_actions():
    report = coverage_report()
    assert report["catalog_path_exists"], "success_verification_catalog.json missing — run generator"
    assert report["full_coverage"], (
        f"missing={report['missing_count']} sample={report['missing_sample']}"
    )
    assert report["coverage_pct"] == 100.0
    assert report["mutating_action_count"] >= 300


def test_f6_membership_actions_declared():
    for action in (
        "apollo.lists.add",
        "hubspot.lists.add_contact",
        "marketo.lists.add_to_static_list",
    ):
        ver = resolve_success_verification(action)
        assert ver.mode == "follow_up_membership"
        assert ver.read_action


def test_mailchimp_members_add_uses_sibling_get():
    ver = build_default_verification("mailchimp.members.add")
    assert ver.mode in {"follow_up_entity_get", "follow_up_membership", "accepted_async"}
    if ver.mode == "follow_up_entity_get":
        assert ver.read_action == "mailchimp.members.get"


def test_catalog_json_loads():
    cat = success_verification_catalog()
    assert cat
    assert "apollo.lists.add" in cat


def test_schedule_write_success_verification_returns_immediately(monkeypatch):
    """Phase 3 hard gate: scheduling must not block on F6 settle sleeps."""
    import time

    from app.services import write_success_verification as mod

    started = time.perf_counter()
    blocked = {"slept": False}

    def _fake_apply(**kwargs):  # noqa: ANN003
        time.sleep(0.05)
        blocked["slept"] = True
        from app.services.collection_population_verify import PopulationVerifyResult

        return (
            "partial_success",
            "accepted_async",
            PopulationVerifyResult(
                verified=False,
                effect="accepted_async",
                membership_count=0,
                detail="test",
                follow_up_attempted=True,
            ),
        )

    monkeypatch.setattr(mod, "apply_population_verify_to_status", _fake_apply)
    monkeypatch.setattr(mod, "is_population_write_action", lambda _a: True)

    class _Ctx:
        connector_id = "c1"
        settings = None
        client = None
        org_id = "o"
        actor_id = "u"
        environment_name = "production"

    mod.schedule_write_success_verification(
        client=object(),
        org_id="o",
        run_id="r1",
        invoke_action="apollo.lists.add",
        result_data={"list_id": "x"},
        settings=None,
        ctx=_Ctx(),
    )
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert elapsed_ms < 20, f"schedule blocked TTFT path ({elapsed_ms:.1f}ms)"


def test_f6_verify_does_not_terminalize_running_workflow(monkeypatch):
    """Mid-step membership verify must not stamp workflow_runs.status=completed."""
    from app.services import write_success_verification as mod
    from app.services.collection_population_verify import PopulationVerifyResult

    calls: dict[str, list] = {"update": [], "merge": []}

    class _FakeTable:
        def __init__(self, name: str):
            self.name = name

        def select(self, *_a, **_k):
            return self

        def eq(self, *_a, **_k):
            return self

        def limit(self, *_a, **_k):
            return self

        def execute(self):
            return type("R", (), {"data": [{"status": "running"}]})()

    class _FakeClient:
        def table(self, name: str):
            return _FakeTable(name)

    def _fake_apply(**kwargs):  # noqa: ANN003
        return (
            "completed",
            "created",
            PopulationVerifyResult(
                verified=True,
                effect="created",
                membership_count=10,
                detail="write_response_membership_proof",
                follow_up_attempted=True,
            ),
        )

    monkeypatch.setattr(mod, "apply_population_verify_to_status", _fake_apply)
    monkeypatch.setattr(mod, "is_population_write_action", lambda _a: True)
    monkeypatch.setattr(
        "app.workflows.repository.update_run",
        lambda *a, **k: calls["update"].append((a, k)),
    )
    monkeypatch.setattr(
        "app.workflows.repository.merge_run_parameters",
        lambda *a, **k: calls["merge"].append((a, k)),
    )

    class _Ctx:
        connector_id = "c1"
        settings = None
        client = None
        org_id = "o"
        actor_id = "u"
        environment_name = "production"

    # Run _work synchronously by forcing no running loop path.
    import threading

    done = threading.Event()

    def _capture_thread(target=None, name=None, daemon=None):  # noqa: ANN001
        assert target is not None
        target()
        done.set()
        return type("T", (), {"start": lambda self: None})()

    monkeypatch.setattr(mod.threading, "Thread", _capture_thread)

    mod.schedule_write_success_verification(
        client=_FakeClient(),
        org_id="o",
        run_id="r-running",
        invoke_action="apollo.lists.add",
        result_data={"list_id": "x", "membership_count": 10},
        settings=None,
        ctx=_Ctx(),
    )
    assert done.wait(2)
    assert calls["merge"], "expected population_verify merge"
    assert not calls["update"], "must not update_run(status) while run is still running"


@pytest.mark.parametrize(
    ("mode", "key"),
    [
        ("follow_up_entity_get", "entity_get_verify"),
        ("follow_up_field_assert", "field_assert_verify"),
        ("follow_up_membership", "population_verify"),
    ],
)
@pytest.mark.parametrize("current_status", ["verifying", "cancelled"])
def test_owned_recipe_evidence_is_written_only_with_the_terminal_outcome(
    monkeypatch, mode, key, current_status,
):
    from app.services import execution_outcome, write_success_verification as mod
    from app.workflows import repository

    evidence = {
        "verified": True,
        "effect": "created",
        "entity_id": "42",
        "detail": "independent_readback",
    }
    verify = SimpleNamespace(
        **evidence, membership_count=1, follow_up_attempted=True, as_dict=lambda: evidence,
    )
    monkeypatch.setattr(mod, "_dispatch_background", lambda fn, _name: fn())
    monkeypatch.setattr(
        mod, "is_population_write_action", lambda _action: mode == "follow_up_membership",
    )
    monkeypatch.setattr(
        mod, "resolve_success_verification", lambda _action: SimpleNamespace(mode=mode),
    )
    monkeypatch.setattr(mod, "apply_population_verify_to_status", lambda **_kw: ("completed", "created", verify))
    monkeypatch.setattr("app.services.entity_get_verify.verify_entity_get", lambda **_kw: verify)
    monkeypatch.setattr("app.services.field_assert_verify.verify_field_assert", lambda **_kw: verify)

    client = MagicMock()
    read = client.table.return_value.select.return_value.eq
    read.return_value.eq.return_value.limit.return_value.execute.return_value.data = [{
        "status": current_status,
        "parameters": {"verification_owns_terminal": True},
    }]
    merge = MagicMock()
    monkeypatch.setattr(repository, "merge_run_parameters", merge)

    writes = []

    def capture_atomic_patch(client, *, org_id, run_id, status, source, actor_id,
                             persist_run, require_verification_owner, error_summary, verified_output,
                             notification_body, metadata):
        event = execution_outcome.ExecutionOutcomeEvent(
            org_id=org_id, run_id=run_id, status=status, source=source, actor_id=actor_id,
            persist_run=persist_run, require_verification_owner=require_verification_owner,
            error_summary=error_summary, verified_output=verified_output,
            notification_body=notification_body, metadata=metadata,
        )
        execution_outcome._persist_run(client, event, status, "2026-12-04T00:00:00Z")
        return SimpleNamespace(status=status, run_id=run_id, fanout={"run_persisted": True})

    def persist(client, run_id, *, parameters, status, **_kwargs):
        writes.append((run_id, status, parameters))
        return {"accepted": True, "parameters": parameters, "status": status}

    monkeypatch.setattr(execution_outcome, "finalize_execution_outcome", capture_atomic_patch)
    monkeypatch.setattr(repository, "persist_run_outcome", persist)
    mod.schedule_write_success_verification(
        client=client, org_id="o", run_id="r1", invoke_action="hubspot.contacts.create",
        result_data=evidence, settings=None, ctx=object(),
    )

    merge.assert_not_called()
    if current_status == "cancelled":
        assert not writes
    else:
        assert len(writes) == 1
        run_id, status, patch = writes[0]
        assert (run_id, status) == ("r1", "completed")
        assert patch[key]["verified"] is True and patch[key]["async"] is True
        assert patch["verification_status"] == "verified"
