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
