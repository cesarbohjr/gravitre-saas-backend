"""A9 for connector-neutral (v2) governed writes (Core contract, #638 7683610046).

A credited Objective result needs the receipt's approved source (connector, environment, account, record)
bound before dispatch, and the same source observed from the read that measured it. Any missing field binds
no source: the write still runs and earns no credit. Freshservice v1 keeps its own path (separate tests).
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import approved_measurement_source as ams
from app.services import objective_outcome_receipts as oor
from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG

ORG, RUN, CONN, ENV_ID = "org-1", "run-1", "conn-1", "env-prod"
WRITE, CAPABILITY, READ = "hubspot.deals.update", "capability.crm.deal.update", "hubspot.deals.get"
SOURCE = {"connector_id": CONN, "environment": "production", "account": "40000001", "record_id": "9001000"}
HUBSPOT = {"id": CONN, "org_id": ORG, "type": "hubspot", "environment": "production", "config": {"hub_id": 40000001}}


class _Query:
    def __init__(self, rows):
        self._rows = rows

    def select(self, *_a, **_k):
        return self

    def eq(self, key, value):
        return _Query([r for r in self._rows if str(r.get(key)) == str(value)])

    def limit(self, n):
        return _Query(self._rows[:n])

    def execute(self):
        return SimpleNamespace(data=[dict(r) for r in self._rows])


class Client:
    def __init__(self, **tables):
        self.tables = tables

    def table(self, name):
        return _Query(self.tables.get(name, []))


@pytest.fixture
def connectors(monkeypatch):
    rows = {CONN: dict(HUBSPOT)}

    def get_connector(_client, org, cid, environment_name=None):
        row = rows.get(cid)
        if not row or row["org_id"] != org or row["environment"] != environment_name:
            return None
        return dict(row)

    monkeypatch.setattr("app.connectors.repository.get_connector", get_connector)
    return rows


# --- write side: the approved source --------------------------------------------------------------------------

def test_the_record_field_comes_from_the_write_s_paired_verification_recipe():
    assert ams.record_id_fields(WRITE) == ("deal_id", "entity_id", "id")
    assert ams.sealed_record_id(WRITE, {"deal_id": "9001000", "properties": {"amount": "1"}}) == "9001000"
    assert ams.record_id_fields(CAPABILITY) is None  # a capability names no system of its own


def test_a_v2_write_binds_connector_environment_account_and_record(connectors):
    got = ams.approved_write_source(None, ORG, environment="production", connector_id=CONN, action=WRITE,
                                    arguments={"deal_id": "9001000", "properties": {"amount": "16000"}})
    assert got == SOURCE


@pytest.mark.parametrize("change", [
    {"config": {}},                       # account unavailable
    {"config": {"hub_id": "Acme Hub"}},   # account not a provider id
    {"environment": "staging"},           # connector is not the one this environment resolves
])
def test_a_source_field_that_cannot_be_proven_binds_nothing(connectors, change):
    connectors[CONN].update(change)
    assert ams.approved_write_source(None, ORG, environment="production", connector_id=CONN, action=WRITE,
                                     arguments={"deal_id": "9001000"}) is None


def test_a_non_numeric_record_binds_nothing(connectors):
    assert ams.approved_write_source(None, ORG, environment="production", connector_id=CONN, action=WRITE,
                                     arguments={"deal_id": "deal-abc"}) is None


# --- the committed receipt keeps only a source that names its own connector and record --------------------------

def _ledger_row(**args):
    original = {"connector_id": CONN, "deal_id": "9001000", RECEIPT_SOURCE_ARG: dict(SOURCE), **args}
    return {"id": "rc-1", "org_id": ORG, "invoke_action": WRITE, "status": "completed", "claim_generation": 1,
            "dispatch_claim_generation": 1, "dispatch_committed_at": "2026-12-13T00:00:00Z",
            "authority_run_id": RUN, "connector_id": CONN, "original_args": original}


def test_the_committed_receipt_carries_its_bound_source():
    client = Client(write_invoke_idempotency=[_ledger_row()])
    assert oor.committed_run_receipt(client, ORG, RUN, WRITE)["source"] == SOURCE


@pytest.mark.parametrize("args", [{"deal_id": "9001001"}, {"connector_id": "conn-2"}])
def test_a_source_naming_another_record_or_connector_is_dropped(args):
    client = Client(write_invoke_idempotency=[_ledger_row(**args)])
    receipt = oor.committed_run_receipt(client, ORG, RUN, WRITE)
    assert receipt is not None and "source" not in receipt


def test_a_receipt_without_a_source_is_still_the_run_s_receipt():
    row = _ledger_row()
    row["original_args"].pop(RECEIPT_SOURCE_ARG)
    receipt = oor.committed_run_receipt(Client(write_invoke_idempotency=[row]), ORG, RUN, WRITE)
    assert receipt["receiptId"] == "rc-1" and "source" not in receipt


# --- authority for an Objective Play run (no sealed binding): exactly one gate seal, same record, same env -------

def _seal(record="9001000", action=CAPABILITY):
    return {"node_id": "fix-deal", "invoke_action": action, "arguments": {"deal_id": record, "properties": {}}}


def _parameters(*seals):
    return {"_core_objective_environment": ENV_ID, "approval_scope": {"gate_sealed_writes": list(seals)}}


def _metadata(parameters, environments=None):
    client = Client(write_invoke_idempotency=[_ledger_row()],
                    environments=environments if environments is not None else
                    [{"id": ENV_ID, "org_id": ORG, "name": "production"}])
    return oor.objective_receipt_metadata(client, ORG, RUN, WRITE, [{"record_id": "9001000"}], {}, parameters)


def test_a_gate_sealed_write_of_the_same_record_and_environment_keeps_the_source():
    receipt = _metadata(_parameters(_seal()))["governed_receipt"]
    assert receipt["source"] == SOURCE


@pytest.mark.parametrize("parameters,environments", [
    (_parameters(_seal("9001001")), None),                                       # sealed another record
    (_parameters(_seal(), _seal()), None),                                       # two seals: ambiguous
    (_parameters(), None),                                                       # nothing sealed
    (_parameters(_seal(action="capability.email.send")), None),                  # sealed another action
    (_parameters(_seal()), [{"id": ENV_ID, "org_id": ORG, "name": "staging"}]),  # another environment
    (_parameters(_seal()), []),                                                  # environment unknown
])
def test_a_source_the_run_was_not_approved_for_is_dropped(parameters, environments):
    out = _metadata(parameters, environments)
    assert out["objective_credit_basis"] == oor.CREDIT_BASIS_RECEIPT
    assert "source" not in out["governed_receipt"]


# --- credit: approved source == observed source --------------------------------------------------------------

def _credit(observed):
    receipt = {"receiptId": "rc-1", "runId": RUN, "source": dict(SOURCE)}
    action = {"id": "act-1", "workflow_run_id": RUN, "metadata": {
        "verification_state": "ACTIONED", "objective_id": "obj-1", "governed_receipt": receipt}}
    decision = {"id": "m-1", "workflow_run_id": RUN, "metadata": {
        "verification_state": "VERIFIED SUCCESS", "verified_from_actioned_outcome_id": "act-1",
        "decision_key": "act-1|k", "metric_key": "pipeline_value", "delta_value": 100.0,
        "governed_receipt": dict(receipt), **({"measurement_source": observed} if observed else {})}}
    return oor.credit_objective_results([action, decision], "obj-1")


def test_a_v2_write_measured_from_its_approved_source_is_credited():
    assert _credit(dict(SOURCE))["creditedReceipts"] == 1


@pytest.mark.parametrize("field,value", [("connector_id", "conn-2"), ("account", "40000002"),
                                         ("environment", "staging"), ("record_id", "9001001")])
def test_a_measurement_from_any_other_source_earns_nothing(field, value):
    out = _credit({**SOURCE, field: value})
    assert out["creditedReceipts"] == 0 and out["verifiedWithoutReceipt"] == 1


def test_a_measurement_without_an_observed_source_earns_nothing():
    assert _credit(None)["creditedReceipts"] == 0


# --- read side: the observed source of the read that ran ------------------------------------------------------

def test_the_observed_source_is_built_from_the_read_that_ran(connectors):
    client = Client(connectors=[dict(HUBSPOT)])
    got = ams.observed_read_source(client, ORG, connector_id=CONN, record_type="deal",
                                   data={"deal": {"id": "9001000", "properties": {"amount": "16000"}}})
    assert got == SOURCE


def test_the_observed_record_is_what_the_provider_returned_not_what_was_asked(connectors):
    client = Client(connectors=[dict(HUBSPOT)])
    got = ams.observed_read_source(client, ORG, connector_id=CONN, record_type="deal",
                                   data={"deal": {"id": "9001001"}})
    assert got["record_id"] == "9001001" and got != SOURCE


def test_a_read_on_another_account_does_not_match(connectors):
    other = {**HUBSPOT, "config": {"hub_id": 40000002}}
    connectors[CONN] = dict(other)
    got = ams.observed_read_source(Client(connectors=[other]), ORG, connector_id=CONN, record_type="deal",
                                   data={"deal": {"id": "9001000"}})
    assert got is not None and got != SOURCE


def _reader(monkeypatch, connectors, data, connector_id=CONN, executor=None):
    from app.outcome_packs.registry import verification_recipes
    from app.services import play_outcome_measurement as pom

    calls = []

    def invoke(ctx, action, args):
        calls.append((ctx, action, args))
        if executor is not None:
            return executor(ctx, args)
        return SimpleNamespace(success=True, data=data, connector_id=connector_id, measurement_source=None)

    monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", invoke)
    recipe = next(r for _p, r in verification_recipes() if r.read_action == READ and WRITE in r.match_actions)
    read = pom.tool_reader(Client(connectors=list(connectors.values())), ORG, SimpleNamespace(),
                           environment_name="production")
    return read, recipe, calls


def test_the_measurement_read_returns_the_observed_source_when_it_matches(monkeypatch, connectors):
    read, recipe, calls = _reader(monkeypatch, connectors, {"deal": {"id": "9001000", "properties": {}}})
    out = read(recipe, "9001000", {ams.READ_EXPECTED_SOURCE: dict(SOURCE)})
    assert out["measurement_source"] == SOURCE and out["current"] == {"deal": {"id": "9001000", "properties": {}}}
    ((ctx, action, args),) = calls
    assert action == READ and args["connector_id"] == CONN and ctx.environment_name == "production"
    assert ctx.expected_measurement_source is None  # v1's tool-side proof is Freshservice only


@pytest.mark.parametrize("data,connector_id", [
    ({"deal": {"id": "9001001"}}, CONN),   # the provider returned another record
    ({"deal": {"id": "9001000"}}, "conn-2"),  # the read ran on another connector
    ({"id": "9001000"}, CONN),             # no record object: a top-level id is not the record's id
    ({"deal": {}}, CONN),                  # no id returned: never the requested one
])
def test_the_measurement_read_reports_nothing_from_another_source(monkeypatch, connectors, data, connector_id):
    read, recipe, _calls = _reader(monkeypatch, connectors, data, connector_id)
    assert read(recipe, "9001000", {ams.READ_EXPECTED_SOURCE: dict(SOURCE)}) == {"current": None, "baseline": None}


# --- end to end: a stubbed HubSpot get_deal through the real executor, tool_reader and the credit rule --------

def _measured(monkeypatch, connectors, returned_id):
    from app.services import tool_service

    monkeypatch.setattr(tool_service, "_hubspot_connector_and_token", lambda ctx, params: (params["connector_id"], "tok"))
    monkeypatch.setattr(tool_service, "get_deal", lambda token, deal_id, properties=None: {
        "id": returned_id, "properties": {"dealstage": "closedwon", "amount": "16000"}})
    monkeypatch.setattr(tool_service, "_hubspot_evidence", lambda kind, token, record_id: {"stage_outcome": "won"})
    read, recipe, calls = _reader(monkeypatch, connectors, None, executor=tool_service._exec_hubspot_deals_get)
    out = read(recipe, "9001000", {ams.READ_EXPECTED_SOURCE: dict(SOURCE)})
    assert [(action, args.get("deal_id")) for _ctx, action, args in calls] == [(READ, "9001000")]
    return out, _credit(out.get("measurement_source"))


def test_a_real_hubspot_read_of_the_approved_deal_earns_credit(monkeypatch, connectors):
    out, credit = _measured(monkeypatch, connectors, "9001000")
    assert out["measurement_source"] == SOURCE and out["current"]["deal"]["id"] == "9001000"
    assert credit["creditedReceipts"] == 1


def test_a_real_hubspot_read_that_returns_another_deal_earns_nothing(monkeypatch, connectors):
    out, credit = _measured(monkeypatch, connectors, "9001001")
    assert out == {"current": None, "baseline": None} and credit["creditedReceipts"] == 0


# --- A9 for creates (Core 7686358689): the record id is receipt provenance, recorded once after a verified read --

CREATE = "hubspot.deals.create"
CREATE_FIELDS = {k: SOURCE[k] for k in ("connector_id", "environment", "account")}


def test_a_create_binds_connector_environment_and_account_but_no_record(connectors):
    assert ams.is_create_write(CREATE, {"properties": {"dealname": "Acme"}}) is True
    assert ams.is_create_write(CREATE, {"deal_id": "9001000"}) is False  # a sealed record id is not a create
    assert ams.is_create_write(WRITE, {"properties": {}}) is False
    got = ams.approved_create_source(None, ORG, environment="production", connector_id=CONN, action=CREATE,
                                     arguments={"properties": {"dealname": "Acme"}})
    assert got == CREATE_FIELDS and ams.measurement_source(got) is None  # alone it names nothing to credit


def _create_row(**row):
    original = {"connector_id": CONN, "properties": {"dealname": "Acme"}, RECEIPT_SOURCE_ARG: dict(CREATE_FIELDS)}
    base = {"id": "rc-2", "org_id": ORG, "idempotency_key": "k-2", "invoke_action": CREATE, "status": "completed",
            "claim_generation": 2, "dispatch_claim_generation": 2, "dispatch_committed_at": "2026-12-14T03:00:00Z",
            "authority_run_id": RUN, "connector_id": CONN, "original_args": original,
            "verified_record_id": None, "verified_record_generation": None}
    return {**base, **row}


def _receipt(row):
    return oor.committed_run_receipt(Client(write_invoke_idempotency=[row]), ORG, RUN, CREATE)


def test_a_create_earns_nothing_before_its_record_is_recorded():
    receipt = _receipt(_create_row())
    assert receipt["receiptId"] == "rc-2" and "source" not in receipt


def test_a_create_s_source_is_composed_from_the_record_its_verified_readback_recorded():
    receipt = _receipt(_create_row(verified_record_id="9002000", verified_record_generation=2))
    assert receipt["source"] == {**CREATE_FIELDS, "record_id": "9002000"}


@pytest.mark.parametrize("row", [
    {"verified_record_id": "9002000", "verified_record_generation": 1},              # an earlier generation
    {"verified_record_id": "9002000", "verified_record_generation": 2, "claim_generation": 3},  # reclaimed since
    {"verified_record_id": "9002000", "verified_record_generation": 2, "connector_id": "conn-2"},
    {"verified_record_id": "deal-abc", "verified_record_generation": 2},             # not a provider id
    {"verified_record_id": None, "verified_record_generation": 2},
])
def test_a_recorded_id_from_another_generation_or_connector_earns_nothing(row):
    receipt = _receipt(_create_row(**row))  # a reclaimed receipt is not committed at all
    assert receipt is None or "source" not in receipt


def test_a_create_whose_args_name_a_record_never_uses_the_recorded_id():
    row = _create_row(verified_record_id="9002000", verified_record_generation=2)
    row["original_args"] = {**row["original_args"], "deal_id": "9001000"}
    assert "source" not in _receipt(row)


class _NoProvenanceColumns(Client):
    """A ledger without the review-only verified_record columns: selecting them errors, as PostgREST does."""

    def table(self, name):
        query = super().table(name)
        real_select = query.select

        def select(columns="*", *a, **k):
            if "verified_record" in columns:
                raise RuntimeError("column write_invoke_idempotency.verified_record_id does not exist")
            return real_select(columns, *a, **k)

        query.select = select
        return query


def test_an_update_receipt_never_depends_on_the_create_provenance_columns():
    client = _NoProvenanceColumns(write_invoke_idempotency=[_ledger_row()])
    assert oor.committed_run_receipt(client, ORG, RUN, WRITE)["source"] == SOURCE
    assert oor.committed_receipt_row(client, ORG, RUN, WRITE)["id"] == "rc-1"


def test_two_writes_of_one_run_are_each_found_by_their_own_key_and_never_mixed_up():
    client = Client(write_invoke_idempotency=[{**_ledger_row(), "idempotency_key": "k-1"}, {**_ledger_row(), "id": "rc-2", "idempotency_key": "k-2"}])
    assert oor.committed_receipt_row(client, ORG, RUN, WRITE) is None  # Which one isn't known.
    assert [oor.committed_receipt_row(client, ORG, RUN, WRITE, key)["id"] for key in ("k-1", "k-2")] == ["rc-1", "rc-2"]
    assert oor.committed_receipt_row(client, ORG, RUN, WRITE, "k-3") is None


def test_a_create_without_readable_provenance_earns_nothing():
    row = _create_row(verified_record_id="9002000", verified_record_generation=2)
    receipt = oor.committed_run_receipt(_NoProvenanceColumns(write_invoke_idempotency=[row]), ORG, RUN, CREATE)
    assert receipt["receiptId"] == "rc-2" and "source" not in receipt

@pytest.mark.parametrize("control", ["valid", "changed_payload", "wrong_id", "wrong_environment", "unverified_id"])
def test_gated_create_carries_the_post_write_verified_id_into_measurement(monkeypatch, control):
    """The create's approval cannot contain the future provider-assigned id."""
    from app.services.gate_write_seal import _fingerprint
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY

    args = {"properties": {"dealname": "Synthetic qualified opportunity", "pipeline": "default",
                           "dealstage": "appointmentscheduled"}, "contact_id": "9300001"}
    row = _create_row(verified_record_id="9002000", verified_record_generation=2,
                      original_args={**args, "connector_id": CONN, RECEIPT_SOURCE_ARG: dict(CREATE_FIELDS)})
    if control == "changed_payload":
        row["original_args"] = {**row["original_args"], "contact_id": "9300002"}
    if control == "unverified_id":
        row["verified_record_id"] = None
    monkeypatch.setattr("app.services.objective_outcome_receipts._environment_name",
                        lambda *_: "staging" if control == "wrong_environment" else "production")
    client = Client(write_invoke_idempotency=[row])
    params = {"_core_objective_environment": "env",
              "play": {"objective_id": "obj", "plan_revision_id": "rev", "decision_id": "decision"},
              APPROVAL_SCOPE_KEY: {"gate_sealed_writes": [
                  {"node_id": "write-node", "invoke_action": CREATE, "arguments": args,
                   "fingerprint": _fingerprint(CREATE, args)}]}}
    rid = "9002001" if control == "wrong_id" else "9002000"
    result = oor.objective_receipt_metadata(client, ORG, RUN, CREATE, [{"record_id": rid}], {}, params)
    receipt = result["governed_receipt"]
    assert receipt["receiptId"] == "rc-2"
    assert receipt.get("source") == ({**CREATE_FIELDS, "record_id": rid} if control == "valid" else None)


def test_salesforce_typed_receipt_and_independent_read_source(connectors):
    from app.connectors.salesforce import canonical_salesforce_id
    from app.services.play_outcome_measurement import source_record_candidates

    row = connectors[CONN]
    row.update(type="salesforce", config={"salesforce_org_id": "00DABC000000001"})
    record = canonical_salesforce_id("006ABC000000001", "006")
    account = canonical_salesforce_id("00DABC000000001", "00D")
    action = "salesforce.opportunities.update"
    args = {"deal_id": record, "connector_id": CONN, "properties": {"NextStep": "Call buyer"}}
    expected = {"connector_id": CONN, "environment": "production", "account": account,
                "record_id": record, "source_system": "salesforce"}
    assert ams.approved_write_source(None, ORG, environment="production", connector_id=CONN,
                                     action=action, arguments=args) == expected
    assert ams.approved_write_source(None, ORG, environment="production", connector_id=CONN,
                                     action=action, arguments={**args, "opportunity_id": "other"}) is None
    assert ams.approved_create_source(None, ORG, environment="production", connector_id=CONN,
                                      action="salesforce.opportunities.create", arguments={}) is None
    assert ams.measurement_source({k: v for k, v in expected.items() if k != "source_system"}) is None
    candidate, = source_record_candidates(action, output={"opportunity": {"id": record}}, params=args)
    assert candidate["record_id"] == record
    ledger_row = {**_ledger_row(), "invoke_action": action,
                  "original_args": {**args, RECEIPT_SOURCE_ARG: expected}}
    client = Client(connectors=[row], write_invoke_idempotency=[ledger_row])
    receipt = oor.committed_run_receipt(client, ORG, RUN, action)
    assert receipt["source"] == expected
    assert ams.observed_read_source(client, ORG, connector_id=CONN, record_type="opportunity",
                                    data={"opportunity": {"Id": record}}) == expected
    for data in ({"opportunity": {"id": record}}, {"Id": record},
                 {"opportunity": {"Id": record, "id": "other"}}):
        assert ams.observed_read_source(client, ORG, connector_id=CONN, record_type="opportunity", data=data) is None
    row["config"] = {"salesforce_org_id": "00DABC000000002"}
    assert ams.observed_read_source(client, ORG, connector_id=CONN, record_type="opportunity",
                                    data={"opportunity": {"Id": record}}) != expected
