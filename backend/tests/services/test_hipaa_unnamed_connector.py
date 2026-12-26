"""CH-14: a PHI-tagged connector stays blocked when the call does not name a connector."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.config import get_settings
from app.services import fhir_tools
from app.services.hipaa_service import HipaaComplianceError, enforce_hipaa_for_tool_invoke
from app.services.tool_service import invoke_tool
from app.services.tool_types import ToolContext, ToolValidationError

ORG = "00000000-0000-4000-8000-000000000001"
OTHER_ORG = "00000000-0000-4000-8000-000000000009"
TAGGED = "00000000-0000-4000-8000-000000000002"
READY = {"enterprise": {"hipaa": {"enabled": True, "baaAcceptedAt": "2026-06-08T00:00:00+00:00"}}}


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def eq(self, key, value):
        return _Query([r for r in self.rows if key not in r or r[key] == value])

    def execute(self):
        return SimpleNamespace(data=self.rows, count=len(self.rows))


def _client(connectors, *, settings=None):
    tables = {"organizations": [{"id": ORG, "settings": settings or {}, "data_region": "us"}],
              "connectors": connectors}
    return SimpleNamespace(table=lambda name: _Query(tables.get(name, [])),
                           rpc=lambda *a, **k: _Query([]))


def _row(kind="fhir", vendor=None, *, tagged=True, org=ORG, **extra):
    return {"id": TAGGED, "org_id": org, "type": kind, "vendor": vendor or kind, "status": "active",
            "environment": "production", "phi_capable": tagged, "deleted_at": None,
            "config": {"base_url": "https://example.invalid"}, **extra}


@pytest.mark.parametrize("action,row", [
    ("fhir.patients.search", _row()),
    ("fhir.patients.get", _row(environment="staging")),
    ("hubspot.contacts.search", _row("hubspot")),
    ("microsoft_teams.teams.list", _row("microsoft365")),
    ("drive.files.list", _row("google_drive")),
    ("freshservice.tickets.get", _row("custom", "freshservice")),
    ("slack.channels.list", _row("", " ")),
])
def test_unnamed_call_to_a_provider_with_a_tagged_connector_is_refused(action, row):
    with pytest.raises(HipaaComplianceError):
        enforce_hipaa_for_tool_invoke(_client([row]), ORG, action, None)


@pytest.mark.parametrize("action,rows,settings", [
    ("slack.channels.list", [_row()], None),
    ("fhir.patients.search", [_row(tagged=False)], None),
    ("fhir.patients.search", [_row(org=OTHER_ORG)], None),
    ("fhir.patients.search", [_row(deleted_at="2026-12-01T00:00:00+00:00")], None),
    ("fhir.patients.search", [_row()], READY),
])
def test_unnamed_call_is_allowed_without_a_usable_tagged_connector(action, rows, settings):
    enforce_hipaa_for_tool_invoke(_client(rows, settings=settings), ORG, action, None)


@pytest.mark.parametrize("params", [{}, {"connector_id": TAGGED}, {"connectorId": TAGGED}])
def test_invoke_tool_never_reaches_the_fhir_provider(params):
    ctx = ToolContext(settings=get_settings(), client=_client([_row()]), org_id=ORG,
                      actor_id="00000000-0000-4000-8000-000000000003")
    with patch.object(fhir_tools, "search_patients") as provider, \
            patch("app.services.tool_service._write_tool_audit") as audit, \
            pytest.raises(ToolValidationError) as refused:
        invoke_tool(ctx, "fhir.patients.search", {"name": "x", **params})
    assert refused.value.code == "HIPAA_REQUIRED"
    provider.assert_not_called()
    assert audit.call_args.args[3] == "tool.invoke.failed"


UNTAGGED = "00000000-0000-4000-8000-0000000000aa"


@pytest.mark.parametrize("action,kind", [
    ("outlook.messages.list", "microsoft365"), ("outlook.messages.send", "microsoft365"),
    ("outlook.batch.send", "microsoft365"), ("sheets.values.get", "google_sheets"),
])
def test_other_ids_of_the_same_tool_are_refused(action, kind):
    with pytest.raises(HipaaComplianceError):
        enforce_hipaa_for_tool_invoke(_client([_row(kind)]), ORG, action, None)


@pytest.mark.parametrize("action", ["email.messages.send", "webhook.http.post", "slack.messages.post",
                                    "email.send.template", "email.batch.send"])
def test_always_blocked_actions_are_blocked_under_their_canonical_ids(action):
    with pytest.raises(HipaaComplianceError):
        enforce_hipaa_for_tool_invoke(_client([_row()]), ORG, action, None)


@pytest.mark.parametrize("named", [
    None,                                        # no such connector
    _row("slack", tagged=False),                 # another provider's connector
    _row(tagged=False, deleted_at="2026-12-01T00:00:00+00:00"),
])
def test_naming_a_connector_the_tool_cannot_use_does_not_clear_a_tagged_one(named):
    rows = [_row()] + ([dict(named, id=UNTAGGED)] if named else [])
    with pytest.raises(HipaaComplianceError):
        enforce_hipaa_for_tool_invoke(_client(rows), ORG, "fhir.patients.search", UNTAGGED)


def test_a_usable_untagged_account_is_allowed_when_named():
    client = _client([_row(), dict(_row(tagged=False), id=UNTAGGED)])
    enforce_hipaa_for_tool_invoke(client, ORG, "fhir.patients.search", UNTAGGED)
    with pytest.raises(HipaaComplianceError):
        enforce_hipaa_for_tool_invoke(client, ORG, "fhir.patients.search", TAGGED)


def test_connectwise_uses_the_account_the_check_saw():
    from app.services.connectwise_tools import _connectwise_auth

    rows = [_row("connectwise"), dict(_row("connectwise", tagged=False), id=UNTAGGED)]
    ctx = ToolContext(settings=get_settings(), client=_client(rows), org_id=ORG, connector_id=UNTAGGED,
                      actor_id="00000000-0000-4000-8000-000000000003", environment_name="production")
    with patch("app.connectors.connector_tool_auth.resolve_connectwise_auth", return_value={}):
        assert _connectwise_auth(ctx, {"connectorId": TAGGED})[0] == UNTAGGED


@pytest.mark.parametrize("action", ["connectwise.companies.list", "connectwise.tickets.create"])
@pytest.mark.parametrize("params,bound", [
    ({}, None), ({}, UNTAGGED), ({"connector_id": "missing"}, None), ({"connectorId": TAGGED}, UNTAGGED)])
def test_connectwise_never_loads_a_tagged_connectors_credentials(action, params, bound):
    rows = [_row("connectwise"), dict(_row("slack", tagged=False), id=UNTAGGED)]
    ctx = ToolContext(settings=get_settings(), client=_client(rows), org_id=ORG, connector_id=bound,
                      actor_id="00000000-0000-4000-8000-000000000003", environment_name="production")
    with patch("app.connectors.connector_tool_auth.resolve_connectwise_auth") as credentials, \
            patch("app.services.tool_service._write_tool_audit"), pytest.raises(ToolValidationError) as refused:
        invoke_tool(ctx, action, {"summary": "s", "company_id": 1, **params})
    assert refused.value.code == "HIPAA_REQUIRED"
    credentials.assert_not_called()


@pytest.mark.parametrize("named", [UNTAGGED, "missing"])
def test_connectwise_never_substitutes_another_account(named):
    from app.services.connectwise_tools import _connectwise_auth

    rows = [_row("connectwise", tagged=False), dict(_row("slack", tagged=False), id=UNTAGGED)]
    ctx = ToolContext(settings=get_settings(), client=_client(rows), org_id=ORG, connector_id=named,
                      actor_id="00000000-0000-4000-8000-000000000003", environment_name="production")
    with patch("app.connectors.connector_tool_auth.resolve_connectwise_auth") as credentials, \
            pytest.raises(ToolValidationError):
        _connectwise_auth(ctx, {})
    credentials.assert_not_called()


@pytest.mark.parametrize("crm", ["hubspot", "salesforce"])
@pytest.mark.parametrize("config,params", [
    ({}, {"crm_connector_id": TAGGED}), ({}, {"crmConnectorId": TAGGED}), ({"crm_connector_id": TAGGED}, {})])
@pytest.mark.parametrize("tagged", [True, False])
def test_clay_sync_checks_the_crm_it_writes_to(crm, config, params, tagged):
    from app.services import clay_tools

    clay = dict(_row("clay", tagged=False), id=UNTAGGED, config=config)
    # A second tagged connector keeps the org in regulated mode when the CRM itself is untagged.
    rows = [clay, _row(crm, tagged=tagged), dict(_row(), id="fhir-1")]
    ctx = ToolContext(settings=get_settings(), client=_client(rows), org_id=ORG, connector_id=UNTAGGED,
                      actor_id="00000000-0000-4000-8000-000000000003", environment_name="production")
    call = {"crm": crm, "record": {"email": "a@example.test", "lastname": "L"}, **params}
    with patch.object(clay_tools, "ensure_hubspot_access_token", return_value=("t", None)) as hubspot, \
            patch.object(clay_tools, "ensure_salesforce_session", return_value=("t", "https://x.test", None)) as sf, \
            patch.object(clay_tools, "hubspot_create_contact", return_value={"id": "1"}), \
            patch.object(clay_tools, "create_lead", return_value={"id": "1"}), \
            patch.object(clay_tools, "enforce_rate_limit"), \
            patch("app.connectors.clay_api.get_decrypted_secret", return_value="key"), \
            patch("app.services.tool_service._write_tool_audit"):
        if not tagged:
            assert invoke_tool(ctx, "clay.crm.sync", call).success
            assert hubspot.call_count + sf.call_count == 1
            return
        result = invoke_tool(ctx, "clay.crm.sync", call)
        assert (result.success, result.error_code) == (False, "HIPAA_REQUIRED")
        with patch.object(clay_tools, "_crm_destination_bound_by_approval", return_value=True), \
                pytest.raises(ToolValidationError) as admission:
            clay_tools.admit_crm_sync_before_dispatch(ctx, call, lambda *a: pytest.fail("token taken"))
        assert admission.value.code == "HIPAA_REQUIRED"
        hubspot.assert_not_called()
        sf.assert_not_called()


@pytest.mark.parametrize("key", ["connector_id", "connectorId"])
@pytest.mark.parametrize("named,sends", [(TAGGED, 0), (UNTAGGED, 2)])
def test_a_batch_message_cannot_pick_another_account(key, named, sends):
    from app.services import tool_service

    rows = [_row("email"), dict(_row("email", tagged=False), id=UNTAGGED)]
    ctx = ToolContext(settings=get_settings(), client=_client(rows), org_id=ORG, connector_id=UNTAGGED,
                      actor_id="00000000-0000-4000-8000-000000000003", environment_name="production")
    message = {"to": "a@example.test", "subject": "s", "body": "b"}
    call = {"messages": [message, {**message, key: named}]}
    with patch.object(tool_service, "get_decrypted_secret", return_value="25") as secret, \
            patch.object(tool_service, "send_email_smtp", return_value=("m", 1)) as smtp, \
            patch.object(tool_service, "_enforce_tool_rate_limit"):
        if sends:
            assert tool_service._exec_email_batch_send(ctx, call).data["count"] == sends
        else:
            with pytest.raises(ToolValidationError):
                tool_service._exec_email_batch_send(ctx, call)
    assert smtp.call_count == sends
    assert TAGGED not in {c.args[1] for c in secret.call_args_list}


@pytest.mark.parametrize("vendor,session", [
    ("google_analytics", "google_analytics_oauth.ensure_google_analytics_session"),
    ("google_search_console", "google_vendor_oauth.ensure_google_vendor_session"),
    ("google_ads", "google_vendor_oauth.ensure_google_vendor_session"),
])
@pytest.mark.parametrize("tagged", [True, False])
def test_resource_lookup_before_a_call_checks_the_connector(vendor, session, tagged):
    from app.services.connector_resource_resolver import resolve_resource

    rows = [_row(vendor, tagged=tagged), dict(_row(), id="fhir-1")]
    with patch(f"app.connectors.{session}", return_value=(None, "expired")) as opened:
        found = resolve_resource(connector_id=vendor, client=_client(rows), org_id=ORG, settings=get_settings(),
                                 environment_name="production")
    assert found.status == "not_authorized"
    assert opened.called is not tagged


@pytest.mark.parametrize("tagged", [True, False])
def test_ticket_confirmation_checks_the_connector_it_reads(tagged):
    from app.services import objective_capability_binding as binding

    scope = binding.BindingScope(ORG, "production", OTHER_ORG, OTHER_ORG, OTHER_ORG, OTHER_ORG, "sla-rescue")
    rows = [_row("custom", "freshservice", tagged=tagged), dict(_row(), id="fhir-1")]
    with patch.object(binding, "_scope_for_freshservice"), \
            patch.object(binding, "_freshservice_tickets_get", side_effect=ToolValidationError("stop")) as read, \
            pytest.raises(binding.CapabilityBindingRequired):
        binding.bind_freshservice_ticket_input(_client(rows), get_settings(), scope=scope,
                                               selected=binding.FreshserviceTicketInput(TAGGED, "4242", 4))
    assert read.called is not tagged
