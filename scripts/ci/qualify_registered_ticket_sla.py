"""Exercise the registered advisory path. Only storage, time, blob and tickets are synthetic."""
import asyncio
import hashlib
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import jwt
import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.config import Settings, get_settings
from app.ml import registry
from app.ml.bound_risk_training import risk_training_rows
from app.ml.intelligence_training import CATALOG_MODEL_NAMES
from app.ml.predictive_ops_models import SlaBreachPredictor
from app.ml.training_consent import SETTINGS_KEY, training_disclosure
from app.routers import admin_intelligence
from app.services.predictive_operations_engine import PredictiveOperationsEngine
from app.services.ticket_sla_warning import MODEL, TicketWindow, warning_reason
from tests.db.test_workflow_forecasts_signed_pg import storage  # noqa: F401
from synthetic_sla_cohort import HOLDOUT, ORG, digest, encoded, snapshot
from qualify_synthetic_sla import minutes, score
from qualify_deadline_sla import history, REF, SUMMARY, policy as frozen_policy

# Each 80-ticket window is followed by 13 excluded refusal controls.
WINDOWS = {
    "scratch": (571, "86b03db8ce4b222370f322940436298f91bca842abbef256461fa2a65dfd8c5e"),
    "final": (664, "446f3095a50a49c5d652224707b05dc8afc5fae99d8c678748fd4c52786db790"),
}
WORKSPACE = "00000000-0000-4000-8000-000000000092"
PATH = "/api/admin/intelligence/predictive-ops/support/tickets/{}/warning"


class DisposableSource:
    """Real row locks and durable replay. No prediction, policy or outcome logic here."""

    def __init__(self, dsn):
        self.dsn = dsn

    @asynccontextmanager
    async def locked(self, org, environment, ticket):
        with psycopg.connect(self.dsn) as conn:
            key = (org, environment, ticket)
            conn.execute("""SELECT id FROM sla_inputs WHERE org=%s AND environment=%s AND id=%s
                            FOR UPDATE""", key).fetchone()

            class Slot:
                async def current(self):
                    row = conn.execute("""SELECT workspace,source_ref,deadline,decision_at,snapshot
                        FROM sla_inputs WHERE org=%s AND environment=%s AND id=%s""", key).fetchone()
                    if not row:
                        return None
                    workspace, source, deadline, clock, payload = row
                    model, version, history_rows = conn.execute("""SELECT model,version,history FROM sla_history
                        WHERE org=%s AND workspace=%s""", (org, workspace)).fetchone()
                    return TicketWindow(org, environment, workspace, ticket, source, deadline, clock,
                                        model, version, payload, tuple(tuple(r) for r in history_rows))

                async def saved(self):
                    entry = conn.execute("SELECT decision FROM sla_decisions WHERE org=%s AND environment=%s AND id=%s",
                                         key).fetchone()
                    return entry[0] if entry else None

                async def save(self, decision):
                    conn.execute("INSERT INTO sla_decisions VALUES (%s,%s,%s,%s)", (*key, Jsonb(decision)))

            yield Slot()


def test_disagreements():
    peers = [(n, 91) for n in range(10)]
    assert warning_reason(60, False, 5, peers) == "deadline"
    assert warning_reason(60, True, 5, peers) == "deadline"
    assert warning_reason(0, True, 5, peers) is None
    assert warning_reason(80, False, 5, peers) is None
    assert warning_reason(80, True, 5, peers) == "early"
    assert warning_reason(81, True, 5, peers) is None
    assert warning_reason(80, True, 5, peers[:-1]) is None
    assert warning_reason(80, True, 5, peers + [(5, 65)]) is None


def test_registered_ticket_warning(storage, monkeypatch, tmp_path):
    proof = Path(os.environ["REPORT"]).parent if "REPORT" in os.environ else tmp_path
    mode = os.environ["F7_MODE"]
    if mode == "final":
        # Never open the reserved window in a standalone or scratch invocation.
        marker = Path(__file__).resolve().parents[2] / "docs/delivery/m1-f7-r2-final.lock"
        assert os.environ.get("CI") == "true" and marker.is_file() and not marker.is_symlink()
        assert os.environ["F7_MARKER"] == "docs/delivery/m1-f7-r2-final.lock"
        assert (proof / "source.txt").read_text().split()[0] == os.environ["F7_CANDIDATE"]
    start, lock = WINDOWS[mode]
    indices = range(start, start + HOLDOUT)
    assert indices.start > 570 and WINDOWS["scratch"][0] + HOLDOUT + 13 == WINDOWS["final"][0]
    sql, db, url = storage
    org = ORG
    foreign, admin, member = (str(uuid4()) for _ in range(3))
    settings = Settings(app_env="test", supabase_url=url, supabase_anon_key="fixture",
                        supabase_service_role_key="fixture", supabase_jwt_secret=secrets.token_hex(32),
                        blob_read_write_token="vercel_blob_rw_fixture_synthetic", blob_store_id="fixture")
    disclosure = training_disclosure(MODEL)
    for tenant, state in ((org, "approved"), (foreign, "approved")):
        consent_state = {SETTINGS_KEY: {MODEL: {"state": state, "actor_id": admin,
                  "scope_digest": disclosure["scope_digest"], "sharing_scope": disclosure["sharing_scope"]}}}
        sql.execute("INSERT INTO organizations VALUES (%s,%s)", (tenant, Jsonb(consent_state)))
        sql.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'admin')", (tenant, admin))
    sql.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'member')", (org, member))

    # Build an in-memory fixture only. No application training, publication or learning jobs.
    samples = history()
    assert digest(samples) == "c8caeebee9a4377758469911df04e5ee5c0ecff99b87063a2cbe854c04b418af"
    peers = []
    for sample in samples:
        record = json.loads(sample["input"])
        peers.append((record["features"]["open_tickets"], record["observed_at"], record["outcome_observed_at"]))
    rows, labels, split = risk_training_rows(samples, include_split=True)
    assert (len(rows), split["training_split"]) == (120, 96)
    model = SlaBreachPredictor()
    asyncio.run(model.train(rows, labels, **split))
    content = model.save()
    artifact = hashlib.sha256(content).hexdigest()
    dataset = digest(samples)
    location = f"https://fixture.private.blob.vercel-storage.com/models/local/v1/{artifact}.pkl"
    sql.execute("""INSERT INTO trained_models VALUES
        ('local',%s,%s,NULL,'classifier','deployed',1,1,NULL,NULL,NULL,now(),now(),NULL)""",
                (org, CATALOG_MODEL_NAMES[MODEL]))
    sql.execute("INSERT INTO model_versions VALUES ('local',1,%s)", (location,))

    def download(request):
        assert request.method == "GET" and str(request.url) == location
        return httpx.Response(200, content=content)

    fetch = Mock(side_effect=download)
    monkeypatch.setattr(registry, "httpx", SimpleNamespace(
        AsyncClient=lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(fetch), **kw)))
    local = registry.ModelRegistry()
    monkeypatch.setattr(registry, "get_settings", lambda: settings)
    monkeypatch.setattr(registry, "get_model_registry", lambda: local)
    for path in ("app.auth.dependencies._get_cached_service_client", "app.ml.training_consent.get_supabase_client",
                 "app.ml.model_catalog.get_supabase_client", "app.ml.registry.get_supabase_client", "app.workflows.repository.get_supabase_client"):
        monkeypatch.setattr(path, lambda *_: db)
    sql.execute("""
        CREATE TABLE sla_inputs(org text,environment text,id text,workspace text,source_ref text,
            deadline text,decision_at text,snapshot jsonb,PRIMARY KEY(org,environment,id));
        CREATE TABLE sla_history(org text,workspace text,model text,version int,history jsonb,
            PRIMARY KEY(org,workspace));
        CREATE TABLE sla_decisions(org text,environment text,id text,decision jsonb,PRIMARY KEY(org,environment,id))
    """)
    sql.execute("INSERT INTO sla_history VALUES (%s,%s,'local',1,%s)", (org, WORKSPACE, Jsonb(peers)))
    held = [snapshot(i) for i in indices]
    assert len(held) == HOLDOUT == len({r["entity_id"] for r in held}) == len({r["source_ref"] for r in held}) == 80
    assert digest(held) == lock and max(r[2] for r in peers) < held[0]["observed_at"]
    assert all(a["observed_at"] < b["observed_at"] for a, b in zip(held, held[1:]))
    version = dict(synthetic=True, protocol="registered-deadline-v2", cohort=mode, history_sha=dataset,
                   snapshots_sha=lock, workspace=WORKSPACE, model_sha=artifact, registry=REF,
                   consent=disclosure["scope_digest"], baseline_minutes=60, threshold=.65,
                   neighbors=10, margin_minutes=10)
    assert PredictiveOperationsEngine.RISK_THRESHOLD == .65
    (proof / "locked-inputs.json").write_bytes(encoded({"seal": version, "snapshots": held}))
    print("SLA sealed", json.dumps(version, sort_keys=True), flush=True)

    def stage(row, *, change=None, clock=None):
        raw = dict(row, workspace_id=WORKSPACE)
        if change:
            change(raw)
        sql.execute("INSERT INTO sla_inputs VALUES (%s,'staging',%s,%s,%s,%s,%s,%s)",
                    (org, row["entity_id"], WORKSPACE, row["source_ref"], row["original_deadline_at"],
                     clock or row["observed_at"], Jsonb(raw)))

    def signed(actor, tenant=org):
        token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                            "exp": int(time.time()) + 300}, settings.supabase_jwt_secret, algorithm="HS256")
        return {"Authorization": "Bearer " + token, "x-org-id": tenant, "x-environment": "staging"}

    app = FastAPI()
    app.include_router(admin_intelligence.router)
    app.dependency_overrides[get_settings] = lambda: settings
    headers = signed(admin)
    challenges = [snapshot(i) for i in range(indices.stop, indices.stop + 13)]
    for row in challenges:
        at = datetime.fromisoformat(row["observed_at"])
        row["original_deadline_at"] = (at + timedelta(minutes=60)).isoformat()
    good = challenges[-1]
    first = PATH.format(good["entity_id"])
    stage(good)
    negative = [
        ("feature_schema", lambda r: r["features"].pop("open_tickets")),
        ("late_feature", lambda r: r["available_at"].update(backlog_ratio=r["original_deadline_at"])),
        ("unexpected_field", lambda r: r.update(expected_output="forbidden")),
        ("source", lambda r: r.pop("source_ref")),
        ("source", lambda r: r.update(source_ref=good["source_ref"])),
        ("source", lambda r: r.update(workspace_id=foreign)),
        ("source", lambda r: r.update(org_id=foreign)),
        ("source", lambda r: r.update(entity_id=good["entity_id"])),
        ("source", lambda r: r.update(original_deadline_at=good["original_deadline_at"])),
        ("invalid_source", lambda r: r["available_at"].update(weekend_load="unknown")),
    ]
    with TestClient(app) as http:
        assert http.post(first, headers=headers).status_code == 404
        app.state.ticket_warning_store = DisposableSource(sql.info.dsn)
        assert http.post(first).status_code == 401
        assert http.post(first, headers=signed(member)).status_code == 403
        assert http.post(first, headers=signed(admin, foreign)).json() == {"abstain": "source"}
        assert http.post(first, headers={**headers, "x-environment": "production"}).json() == {"abstain": "source"}
        summary = http.get(SUMMARY, headers=headers)
        assert summary.status_code == 200 and summary.json()["predictions"][MODEL]["reason"] == "no_features"
        fetch.reset_mock()
        for row, (reason, change) in zip(challenges[:-3], negative, strict=True):
            stage(row, change=change)
            assert http.post(PATH.format(row["entity_id"]), headers=headers).json() == {"abstain": reason}
        for row, reason in zip(challenges[-3:-1], ("expired", "stale"), strict=True):
            stage(row, clock=row["original_deadline_at"] if reason == "expired" else
                  (datetime.fromisoformat(row["observed_at"]) + timedelta(minutes=1)).isoformat())
            assert http.post(PATH.format(row["entity_id"]), headers=headers).json() == {"abstain": reason}
        sql.execute("UPDATE sla_history SET version=2")
        assert http.post(first, headers=headers).json() == {"abstain": "model_version"}
        sql.execute("UPDATE sla_history SET version=1, history=%s", (Jsonb(peers + [(1, good["observed_at"],
                                                                                     good["original_deadline_at"])]),))
        assert http.post(first, headers=headers).json() == {"abstain": "history"}
        sql.execute("UPDATE sla_history SET history=%s", (Jsonb(peers),))
        assert not fetch.called and not sql.execute("SELECT id FROM sla_decisions").fetchall()
        assert not sql.execute("SELECT version FROM model_predictions").fetchall()

        decisions = []
        for row in held:
            stage(row)
            response = http.post(PATH.format(row["entity_id"]), headers=headers)
            assert response.status_code == 200
            body = response.json()
            assert body["replay"] is False
            d = body["decision"]
            window = TicketWindow(org, "staging", WORKSPACE, row["entity_id"], row["source_ref"],
                                  row["original_deadline_at"], row["observed_at"], "local", 1,
                                  dict(row, workspace_id=WORKSPACE), tuple(peers))
            assert d["seal"] == digest([MODEL, version["consent"], asdict(window)])
            assert d["workspace_id"] == WORKSPACE and d["registry"] == REF and d["model"] == MODEL
            assert d["consent"] == version["consent"] and d["advisory_only"] and d["synthetic"] is True
            assert all(d[k] == row[k] for k in ("entity_id", "org_id", "source_ref", "observed_at", "original_deadline_at"))
            baseline = 0 < minutes(row) <= 60
            frozen_peers = [(q, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()/60)
                            for q, start, end in peers]
            assert d["reason"] == frozen_policy(minutes(row), d["risk"] >= .65,
                                                row["features"]["open_tickets"], frozen_peers)
            assert d["model_warning"] == (d["risk"] >= .65)
            assert d["warning"] == (d["reason"] is not None)
            assert not baseline or d["reason"] == "deadline"
            decisions.append({**d, "baseline": baseline})
        assert fetch.called and len(decisions) == HOLDOUT
        sealed = digest(decisions)
        (proof / "synthetic-decisions.json").write_bytes(encoded(decisions))
        print("SLA decisions", sealed, flush=True)
        fetch.reset_mock()

    # A new HTTP client and a new store instance recover the original decisions from SQL.
    app.state.ticket_warning_store = DisposableSource(sql.info.dsn)
    with TestClient(app) as http:
        for item in decisions:
            again = http.post(PATH.format(item["entity_id"]), headers=headers)
            assert again.json() == {"decision": {k:v for k,v in item.items() if k != "baseline"}, "replay": True}
        due = next(d for d in decisions if d["baseline"])
        path = PATH.format(due["entity_id"])
        sql.execute("UPDATE sla_inputs SET decision_at=deadline WHERE id=%s", (due["entity_id"],))
        assert http.post(path, headers=headers).json() == {"abstain": "expired"}
        sql.execute("UPDATE sla_inputs SET decision_at=%s WHERE id=%s", (due["observed_at"], due["entity_id"]))
        sql.execute("UPDATE trained_models SET deployed_version=2 WHERE id='local'")
        assert http.post(path, headers=headers).json() == {"abstain": "model_version"}
        sql.execute("UPDATE trained_models SET deployed_version=1 WHERE id='local'")
        revoked = {SETTINGS_KEY: {MODEL: {"state": "revoked", "actor_id": admin,
                   "scope_digest": disclosure["scope_digest"], "sharing_scope": disclosure["sharing_scope"]}}}
        sql.execute("UPDATE organizations SET settings=%s WHERE id=%s", (Jsonb(revoked), org))
        assert http.post(first, headers=headers).json() == {"abstain": "consent"}
        assert http.post(path, headers=headers).json() == {"abstain": "consent"}
        assert not fetch.called

    with psycopg.connect(sql.info.dsn, autocommit=True) as independent:
        independent.execute("SET default_transaction_read_only=on")
        stored = independent.execute("SELECT decision FROM sla_decisions ORDER BY id").fetchall()
        assert [r[0] for r in stored] == [{k:v for k,v in d.items() if k != "baseline"} for d in decisions]
        logs = independent.execute("SELECT org_id, model_id, version, prediction FROM model_predictions").fetchall()
        assert all(str(tenant) == org and name == "local" and v == 1 for tenant, name, v, _ in logs)
        traces = {d["trace_id"] for d in decisions}
        assert len(logs) == len(traces) == HOLDOUT
        assert {p["execution_evidence"]["trace_id"] for _, _, _, p in logs} == traces
    assert digest(held) == lock and digest(decisions) == sealed
    print("SLA controls passed, 80 scoped decisions, 80 stored executions, 80 replays", flush=True)
    evidence = dict(cohort=mode, synthetic=True, real_labels=0, decisions_sha=sealed,
                    exact_replays=len(decisions), execution_rows=len(logs), trace_ids=sorted(traces))
    (proof / "readback.json").write_bytes(encoded(evidence))
    if mode == "scratch":
        print("Scratch transport and SQL controls only. No evaluation labels opened.", flush=True)
        return

    assert mode == "final"
    from synthetic_sla_cohort import outcome

    # Single label opening, after the two aligned decision vectors and eligibility controls.
    print("SLA open labels", sealed, flush=True)
    labels = [outcome(i) for i in indices]
    assert all(label["synthetic"] is True for label in labels)
    (proof / "synthetic-outcomes.json").write_bytes(encoded(labels))
    baseline = score(decisions, labels, "baseline")
    actual = score(decisions, labels, "warning")
    safe = actual["misses"] <= baseline["misses"] and actual["false_alerts"] <= baseline["false_alerts"]
    gain = (actual["mean_lead_minutes"] > baseline["mean_lead_minutes"]
            or actual["misses"] < baseline["misses"] or actual["false_alerts"] < baseline["false_alerts"])
    report = dict(synthetic=True, cohort=mode, protocol=version["protocol"], baseline=baseline, advisory=actual,
                  synthetic_usefulness=safe and gain, holdout_abstentions=0, excluded_controls=[r for r, _ in negative] + ['expired', 'stale', 'model_version', 'history'],
                  deadline_only=sum(d["baseline"] and not d["model_warning"] for d in decisions),
                  overlap=sum(d["baseline"] and d["model_warning"] for d in decisions),
                  earlier=sum(d["reason"] == "early" for d in decisions),
                  high_deferred=sum(d["model_warning"] and not d["warning"] for d in decisions),
                  exact_replays=HOLDOUT, execution_rows=len(logs), decisions_sha=sealed,
                  outcomes_sha=digest(labels), real_labels=0)
    (proof / "synthetic-report.json").write_bytes(encoded(report))
    print("SLA result", json.dumps(report, sort_keys=True))
    assert report["synthetic_usefulness"], "Frozen synthetic usefulness criterion failed"
