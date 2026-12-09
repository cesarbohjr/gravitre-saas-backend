from types import SimpleNamespace
from unittest.mock import Mock

from app.services.core_durable_outcome import read_core_durable_outcome

ORG = "00000000-0000-0000-0000-000000000001"
ENV = "00000000-0000-0000-0000-000000000002"
RUN = "00000000-0000-0000-0000-000000000004"
ROW = {
    "outcomeId": "00000000-0000-0000-0000-000000000005",
    "receiptId": "00000000-0000-0000-0000-000000000006",
    "verifiedAt": "2026-12-05T00:00:00+00:00",
    "result": "failure",
}


def _read(client, **run_changes):
    row = {"id": RUN, "org_id": ORG, "environment": "qa", "environment_id": ENV, **run_changes}
    return read_core_durable_outcome(client, org_id=ORG, environment_name="qa", run_id=RUN, run=row)


def test_envelope_references_only_authorized_run_and_redacted_effect():
    client = Mock()
    client.rpc.return_value.execute.return_value = SimpleNamespace(data=[ROW])
    assert _read(client) == {"orgId": ORG, "environmentId": ENV, "runId": RUN, "effects": [ROW]}
    client.rpc.assert_called_once_with("read_core_durable_outcome", {
        "p_org_id": ORG, "p_environment_id": ENV, "p_environment": "qa", "p_run_id": RUN,
    })


def test_missing_or_mismatched_scope_never_enters_rpc():
    client = Mock()
    for changes in ({"org_id": RUN}, {"id": ENV}, {"environment": "production"}, {"environment_id": None}):
        assert _read(client, **changes) is None
    client.rpc.assert_not_called()


def test_projection_only_when_evidence_is_ambiguous_or_unavailable():
    client = Mock()
    for rows in ([], [ROW, ROW], [{**ROW, "record": "sensitive data"}], [{**ROW, "verifiedAt": "2026-12-05"}]):
        client.rpc.return_value.execute.return_value = SimpleNamespace(data=rows)
        assert _read(client) is None
    client.rpc.side_effect = RuntimeError("missing RPC")
    assert _read(client) is None
