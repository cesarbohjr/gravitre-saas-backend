"""Objective continuation eligibility never substitutes for a workflow's own checks."""
from types import SimpleNamespace

from fastapi import HTTPException

from app.services import objective_continuation as oc


def test_member_input_is_explained_without_starting_or_blocking_an_independent_ready_step(monkeypatch):
    from app.routers import plays

    def check(client, settings, *, play, installation, **kwargs):
        assert kwargs["require_objective_inputs"] and kwargs["require_active_definition"]
        if installation["id"] == "needs-record":
            raise HTTPException(
                409, detail={"code": "objective_inputs_required", "missingInputs": ["RECORD_ID"]},
            )

    monkeypatch.setattr(plays, "play_start_preflight", check)
    from app.plays import catalog
    monkeypatch.setattr(catalog, "get_platform_play", lambda key: SimpleNamespace(key=key))
    requests = [{"playKey": "requires-record", "state": "runnable"},
                {"playKey": "reads-its-own-record", "state": "runnable"}]
    context = {"playInstallations": {"requires-record": {"id": "needs-record"},
                                    "reads-its-own-record": {"id": "has-read"}}}
    assert oc.mark_member_input_steps(None, None, "test-org", "test", requests, context) == []
    assert requests[0]["reason"]["missingInputs"] == ["RECORD_ID"]
    assert [request["state"] for request in requests] == ["needs_member_input", "runnable"]


def test_auto_confirmation_does_not_count_a_missing_source_or_unguarded_workflow(monkeypatch):
    monkeypatch.setattr(oc, "_source_readable", lambda *_: False)
    monkeypatch.setattr(oc, "_evidence_unguarded", lambda *_: True)
    monkeypatch.setattr(oc, "continuation_blockers", lambda *_a, **_kw: [])
    brief = {"contract": {"status": "proposed", "metricKey": "won_revenue", "sourceSystem": "hubspot"}}
    blockers = oc.auto_confirm_blockers(None, "test-org", "test-workspace", brief,
                                       statement="Increase sales next month", period=None)
    assert "metric_source_not_readable" in blockers and "evidence_read_not_before_write" in blockers


def test_the_consent_record_distinguishes_actor_from_definition_confirmer():
    consent = oc.consent_record("member-1", "workspace-1", definition_confirmed_by=oc.CONFIRMED_BY_AUTO)
    assert consent["actorId"] == "member-1" and consent["environmentId"] == "workspace-1"
    assert consent["definitionConfirmedBy"] == "auto"
    assert not any(key in consent for key in ("runId", "approval", "approver"))


def test_consent_reader_does_not_admit_implicit_or_other_workspace_consent():
    consent = oc.consent_record("member-1", "workspace-1")
    goal = {"status": "active", "success_metrics": {
        "contract": {"environmentId": "workspace-1"}, "continuation": consent,
    }}
    assert oc.read_continuation_consent(goal, environment_id="workspace-1") == consent
    assert oc.read_continuation_consent(goal, environment_id="workspace-2") is None
    assert oc.read_continuation_consent({**goal, "status": "draft"}, environment_id="workspace-1") is None
    for patch in ({"mode": "unattended"}, {"actorId": ""}, {"environmentId": "workspace-2"},
                  {"consentedAt": "2026-12-14"}, {"definitionConfirmedBy": "unknown"}):
        goal["success_metrics"]["continuation"] = {**consent, **patch}
        assert oc.read_continuation_consent(goal, environment_id="workspace-1") is None
    goal["success_metrics"].pop("continuation")
    assert oc.read_continuation_consent(goal, environment_id="workspace-1") is None


def test_consent_admission_checks_explicit_opt_in_current_member_and_workspace(monkeypatch):
    seen = {}
    rows = [{"role": "viewer"}]

    class Query:
        def table(self, name):
            assert name == "organization_members"
            return self

        def select(self, field):
            assert field == "role"
            return self

        def eq(self, field, value):
            seen[field] = value
            return self

        def limit(self, count):
            assert count == 2
            return self

        def execute(self):
            return SimpleNamespace(data=rows)

    def prepare(*, opted_in=True, environment="workspace-1", member_confirmed=False):
        return oc.prepare_continuation_consent(
            Query(), None, "org-1", "test", "workspace-1", "member-1",
            {"contract": {"environmentId": environment}}, opted_in=opted_in,
            member_confirmed=member_confirmed, statement="Increase sales next month", period=None,
        )

    assert prepare(opted_in=False) == (None, [])
    assert not seen
    assert prepare() == (None, ["continuation_member_not_eligible"])
    assert seen == {"user_id": "member-1", "org_id": "org-1"}
    rows[:] = [{"role": "owner"}, {"role": "owner"}]
    assert prepare() == (None, ["continuation_member_not_eligible"])
    rows[:] = [{"role": "owner"}]
    assert prepare(environment="workspace-2") == (None, ["continuation_workspace_changed"])
    monkeypatch.setattr(oc, "auto_confirm_blockers", lambda *_a, **_k: ["metric_source_not_readable"])
    assert prepare() == (None, ["metric_source_not_readable"])
    monkeypatch.setattr(oc, "continuation_blockers", lambda *_a, **_k: [])
    consent, blockers = prepare(member_confirmed=True)
    assert not blockers and consent["definitionConfirmedBy"] == oc.CONFIRMED_BY_MEMBER
    monkeypatch.setattr(oc, "auto_confirm_blockers", lambda *_a, **_k: [])
    consent, blockers = prepare()
    assert not blockers and consent["definitionConfirmedBy"] == oc.CONFIRMED_BY_AUTO
    assert "approval" not in consent and "runId" not in consent


def test_continuation_reads_real_capability_refusal_interface_and_fails_closed():
    rows = []
    observed_filters = {}
    failure = False

    class Query:
        def table(self, _name):
            return self

        def select(self, _columns):
            return self

        def eq(self, column, value):
            observed_filters[column] = value
            return self

        def limit(self, count):
            assert count == 501
            return self

        def execute(self):
            if failure:
                raise RuntimeError("unavailable")
            return SimpleNamespace(data=rows)

    context = {"connected": ["hubspot"]}
    assert oc._source_readable(Query(), "org-1", context, "hubspot")
    assert observed_filters == {"org_id": "org-1", "vendor": "hubspot"}
    rows.append({"vendor": "hubspot", "action": "*", "state": "auth_expired"})
    assert not oc._source_readable(Query(), "org-1", context, "hubspot")
    rows[:] = [{"vendor": "hubspot", "action": "*", "state": "available"}] * 501
    assert not oc._source_readable(Query(), "org-1", context, "hubspot")
    failure = True
    assert not oc._source_readable(Query(), "org-1", context, "hubspot")
