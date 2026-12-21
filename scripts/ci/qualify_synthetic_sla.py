"""A signed, test-only ticket adapter. No product registration or notification sink."""
import asyncio
import hashlib
import json
import os
import secrets
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import jwt
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.auth.dependencies import get_org_context, require_admin
from app.config import Settings, get_settings
from app.ml import registry
from app.ml.bound_risk_training import risk_training_rows
from app.ml.intelligence_training import CATALOG_MODEL_NAMES
from app.ml.model_catalog import infer_catalog_capability
from app.ml.predictive_ops_models import SLA_FEATURE_KEYS, SlaBreachPredictor
from app.ml.training_consent import SETTINGS_KEY, training_disclosure, training_is_approved
from app.routers import admin_intelligence
from app.services.predictive_operations_engine import PredictiveOperationsEngine
from tests.db.test_workflow_forecasts_signed_pg import storage  # noqa: F401
from synthetic_sla_cohort import HISTORY, HOLDOUT, ORG, PROTOCOL, digest, encoded, outcome, snapshot

MODEL = "sla_breach_predictor"
REF = {"model_id": "local", "version": 1}
PATH = "/fixture/pre-breach/"
SUMMARY = "/api/admin/intelligence/predictive-ops/domain/support"


def minutes(row):
    return (datetime.fromisoformat(row["original_deadline_at"]) -
            datetime.fromisoformat(row["observed_at"])).total_seconds() / 60


def refusal(row):
    if set(row) != {"synthetic", "org_id", "entity_id", "source_ref", "observed_at",
                    "original_deadline_at", "features", "available_at"}:
        return "unexpected_field"
    if minutes(row) <= 0:
        return "deadline_passed"
    if set(row["features"]) != set(SLA_FEATURE_KEYS) or set(row["available_at"]) != set(SLA_FEATURE_KEYS):
        return "feature_schema"
    if any(datetime.fromisoformat(t) > datetime.fromisoformat(row["observed_at"])
           for t in row["available_at"].values()):
        return "late_feature"
    return None


def history():
    records = []
    for i in range(HISTORY):
        r, y = snapshot(i), outcome(i)
        assert not refusal(r) and y["synthetic"] and r["synthetic"]
        assert r["entity_id"] == y["entity_id"] and r["source_ref"] == y["source_ref"]
        assert y["outcome_observed_at"] < snapshot(HISTORY)["observed_at"]
        payload = {k: r[k] for k in ("entity_id", "observed_at", "features")}
        payload["outcome_observed_at"] = y["outcome_observed_at"]
        records.append(dict(input=json.dumps(payload), expected_output=y["expected_output"],
                            metadata={"synthetic": True, "source_ref": r["source_ref"]}))
    return records


def score(decisions, labels, arm):
    breaches = misses = false = total_lead = 0
    assert len(labels) == len(decisions) == HOLDOUT
    for decision, label in zip(decisions, labels, strict=True):
        assert decision["entity_id"] == label["entity_id"] and decision["source_ref"] == label["source_ref"]
        assert decision["observed_at"] < label["outcome_observed_at"]
        breached = label["outcome_observed_at"] > decision["original_deadline_at"]
        assert label["expected_output"] == str(int(breached))
        warned = decision[arm]
        assert type(warned) is bool
        if breached:
            breaches += 1
            misses += int(not warned)
            total_lead += minutes(decision) if warned else 0
        else:
            false += int(warned)
    on_time = HOLDOUT - breaches
    assert breaches and on_time
    return dict(breaches=breaches, on_time=on_time, misses=misses, warnings=breaches-misses+false,
                false_alerts=false, false_rate=false/on_time, mean_lead_minutes=total_lead/breaches)


def test_synthetic_pre_breach(storage, monkeypatch, tmp_path):
    proof = Path(os.environ["REPORT"]).parent if "REPORT" in os.environ else tmp_path
    sql, db, url = storage
    org = ORG
    foreign, admin, member = (str(uuid4()) for _ in range(3))
    settings = Settings(app_env="test", supabase_url=url, supabase_anon_key="fixture",
                        supabase_service_role_key="fixture", supabase_jwt_secret=secrets.token_hex(32),
                        blob_read_write_token="vercel_blob_rw_fixture_synthetic", blob_store_id="fixture")
    disclosure = training_disclosure(MODEL)
    for tenant, state in ((org, "approved"), (foreign, "approved")):
        policy = {SETTINGS_KEY: {MODEL: {"state": state, "actor_id": admin,
                  "scope_digest": disclosure["scope_digest"], "sharing_scope": disclosure["sharing_scope"]}}}
        sql.execute("INSERT INTO organizations VALUES (%s,%s)", (tenant, Jsonb(policy)))
        sql.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'admin')", (tenant, admin))
    sql.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'member')", (org, member))

    # Build an in-memory fixture only. No application training, publication or learning jobs.
    samples = history()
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


    # Immutable local snapshots, never user-provided rows. Controls are outside both splits.
    held = [snapshot(i) for i in range(HISTORY, HISTORY + HOLDOUT)]
    controls = [snapshot(i) for i in range(HISTORY + HOLDOUT, HISTORY + HOLDOUT + 4)]
    controls[0]["features"].pop("open_tickets")
    controls[1]["available_at"]["backlog_ratio"] = controls[1]["original_deadline_at"]
    controls[2]["expected_output"] = "forbidden"
    controls[3]["original_deadline_at"] = controls[3]["observed_at"]
    snapshots = {r["entity_id"]: encoded(r) for r in held + controls}
    assert len(snapshots) == HOLDOUT + 4
    assert set(snapshots).isdisjoint(snapshot(i)["entity_id"] for i in range(HISTORY))
    assert PredictiveOperationsEngine.RISK_THRESHOLD == .65
    version = dict(synthetic=True, protocol=PROTOCOL, history_sha=dataset, snapshots_sha=digest(held),
                   model_sha=artifact, registry=REF, consent=disclosure["scope_digest"],
                   baseline_minutes=60, threshold=.65)
    (proof / "synthetic-inputs.json").write_bytes(encoded({"seal": version, "snapshots": held}))
    print("SYNTHETIC sealed", json.dumps(version, sort_keys=True), flush=True)

    app = FastAPI()
    app.include_router(admin_intelligence.router)
    app.dependency_overrides[get_settings] = lambda: settings
    engine = PredictiveOperationsEngine(settings)
    cache, traces = {}, set()

    @app.get(PATH + "{ticket}")
    async def evaluate(ticket: str, org_id: str = Depends(get_org_context), auth=Depends(require_admin)):
        assert auth[1] == org_id
        row = json.loads(snapshots[ticket])
        assert row["synthetic"] is True
        if row["org_id"] != org_id:
            return {"abstain": "workspace"}
        if not await training_is_approved(org_id, MODEL, settings):
            return {"abstain": "consent"}
        reason = refusal(row)
        if reason:
            return {"abstain": reason}
        key = digest([version, row])
        if key in cache:
            return {"decision": cache[key], "replay": True}

        result = await infer_catalog_capability(
            org_id, MODEL, {"inputs": [row["features"]]}, settings=settings, source="predictive_operations")
        assert result["status"] == "ok" and result["advisory_only"] and not result["used_fallback"]
        assert result["registry_ref"] == REF and result["model"] == MODEL
        execution = result["execution_evidence"]
        assert execution["recorded"] and execution["trace_id"] not in traces
        traces.add(execution["trace_id"])
        card, = result["predictions"]
        assert card["status"] == "ok" and card["advisory_only"] and card["model"] == MODEL
        pack = {"support": {"predictions": {MODEL: card}}}
        alerts = await engine.generate_early_warning_alerts(
            org_id, domains=["support"], persist_suggestions=False, precomputed=pack)
        assert len(alerts) == int(card["risk_score"] >= version["threshold"])
        if alerts:
            assert alerts[0]["advisory_only"] and alerts[0]["model"] == MODEL
        decision = {k: row[k] for k in ("entity_id", "org_id", "source_ref", "observed_at",
                                        "original_deadline_at", "synthetic")}
        decision.update(seal=key, risk=card["risk_score"], warning=bool(alerts),
                        baseline=minutes(row) <= version["baseline_minutes"])
        cache[key] = decision
        return {"decision": decision, "replay": False}

    def signed(actor, tenant=org):
        token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                            "exp": int(time.time()) + 300}, settings.supabase_jwt_secret, algorithm="HS256")
        return {"Authorization": "Bearer " + token, "x-org-id": tenant}

    with TestClient(app) as http:
        headers = signed(admin)
        first = PATH + held[0]["entity_id"]
        assert http.get(first).status_code == 401
        assert http.get(first, headers=signed(member)).status_code == 403
        assert http.get(first, headers=signed(admin, foreign)).json() == {"abstain": "workspace"}
        # Keep the real registered domain summary as a separate negative control.
        summary = http.get(SUMMARY, headers=headers)
        assert summary.status_code == 200 and summary.json()["predictions"][MODEL]["reason"] == "no_features"
        fetch.reset_mock()
        reasons = ["feature_schema", "late_feature", "unexpected_field", "deadline_passed"]
        for row, reason in zip(controls, reasons, strict=True):
            assert http.get(PATH + row["entity_id"], headers=headers).json() == {"abstain": reason}
        assert not cache and not traces and not fetch.called
        decisions = []
        for row in held:
            response = http.get(PATH + row["entity_id"], headers=headers)
            assert response.status_code == 200
            body = response.json()
            assert body["replay"] is False and body["decision"]["seal"] == digest([version, row])
            decisions.append(body["decision"])
        assert fetch.called and len(cache) == len(traces) == HOLDOUT
        assert digest(held) == version["snapshots_sha"]
        sealed = digest(decisions)
        (proof / "synthetic-decisions.json").write_bytes(encoded(decisions))
        print("SYNTHETIC decisions", sealed, flush=True)
        fetch.reset_mock()
        for item in decisions:
            again = http.get(PATH + item["entity_id"], headers=headers)
            assert again.json() == {"decision": item, "replay": True}
        # Withdraw only the disposable fixture consent. A cached result must not be served.
        revoked = {SETTINGS_KEY: {MODEL: {"state": "revoked", "actor_id": admin,
                   "scope_digest": disclosure["scope_digest"], "sharing_scope": disclosure["sharing_scope"]}}}
        sql.execute("UPDATE organizations SET settings=%s WHERE id=%s", (Jsonb(revoked), org))
        assert http.get(first, headers=headers).json() == {"abstain": "consent"}
        assert not fetch.called and len(cache) == HOLDOUT

    logs = sql.execute("SELECT org_id, model_id, version, prediction FROM model_predictions").fetchall()
    assert len(logs) == HOLDOUT
    assert all(str(tenant) == org and name == "local" and v == 1 for tenant, name, v, _ in logs)
    assert {p["execution_evidence"]["trace_id"] for _, _, _, p in logs} == traces
    assert digest(decisions) == sealed
    labels = [outcome(i) for i in range(HISTORY, HISTORY + HOLDOUT)]
    baseline = score(decisions, labels, "baseline")
    actual = score(decisions, labels, "warning")
    better = (actual["mean_lead_minutes"] > baseline["mean_lead_minutes"]
              and actual["misses"] <= baseline["misses"] and actual["false_rate"] <= baseline["false_rate"])
    report = dict(synthetic=True, protocol=PROTOCOL, baseline=baseline, advisory=actual,
                  synthetic_usefulness=better, holdout_abstentions=0, excluded_controls=reasons,
                  exact_replays=HOLDOUT, execution_rows=len(logs), decisions_sha=sealed,
                  outcomes_sha=digest(labels), real_labels=0)
    (proof / "synthetic-outcomes.json").write_bytes(encoded(labels))
    (proof / "synthetic-report.json").write_bytes(encoded(report))
    print("SYNTHETIC result", json.dumps(report, sort_keys=True))
