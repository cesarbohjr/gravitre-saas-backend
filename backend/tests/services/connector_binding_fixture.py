"""Tenant-bound account fixtures for connector executor tests.

These replace only repository reads, not the Core binder or its authorization.
Both lookup routes return the same immutable account and refuse foreign scope.
"""
from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import patch

from app.connectors.constants import normalize_environment_name


@contextmanager
def bound_connector_fixture(connector, *, org_id="org-1", environment="production"):
    row = {"org_id": org_id, "environment": environment, "status": "active", **connector}

    def same_scope(org, requested_environment):
        return (str(org) == str(row["org_id"])
                and normalize_environment_name(requested_environment)
                == normalize_environment_name(row["environment"]))

    def by_id(_client, org_id, connector_id, environment_name="production"):
        if same_scope(org_id, environment_name) and str(connector_id) == str(row["id"]):
            return deepcopy(row)
        return None

    def by_type(_client, org_id, connector_type, environment_name="production"):
        if same_scope(org_id, environment_name) and connector_type in (row.get("type"), row.get("vendor")):
            return deepcopy(row)
        return None

    with (patch("app.connectors.repository.get_connector", side_effect=by_id),
          patch("app.connectors.repository.get_connector_by_type", side_effect=by_type),
          patch("app.services.tool_service.get_connector", side_effect=by_id),
          patch("app.services.tool_service.get_connector_by_type", side_effect=by_type)):
        yield
