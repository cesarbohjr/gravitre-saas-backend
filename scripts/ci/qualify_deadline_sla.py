"""A signed, test-only ticket adapter. No product registration or notification sink."""
import asyncio
import hashlib
import json
import os
import secrets
import time
from datetime import datetime, timedelta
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
from synthetic_sla_cohort import HISTORY, HOLDOUT, ORG, START, digest, encoded, outcome, snapshot
from qualify_synthetic_sla import minutes, refusal, score

PROTOCOL = "synthetic-sla-v2"
FRESH = range(204, 284)
LOCK = "520c8994a38f612619daeff84df5d320bd89b03bd104e3405b64c69d55869398"
MODEL = "sla_breach_predictor"
REF = {"model_id": "local", "version": 1}
PATH = "/fixture/pre-breach/"
SUMMARY = "/api/admin/intelligence/predictive-ops/domain/support"


def history():
    records = []
    for i in range(HISTORY):
        r, y = snapshot(i), outcome(i)
        assert not refusal(r) and y["synthetic"] and r["synthetic"]
        assert r["entity_id"] == y["entity_id"] and r["source_ref"] == y["source_ref"]
        assert y["outcome_observed_at"] < (START + timedelta(days=HISTORY)).isoformat()
        payload = {k: r[k] for k in ("entity_id", "observed_at", "features")}
        payload["outcome_observed_at"] = y["outcome_observed_at"]
        records.append(dict(input=json.dumps(payload), expected_output=y["expected_output"],
                            metadata={"synthetic": True, "source_ref": r["source_ref"]}))
    return records


def policy(remaining, high, queue, peers):
    """For eligible snapshots only. One reason per ticket, with deadline precedence."""
    if remaining <= 0:
        return None
    if remaining <= 60:
        return "deadline"
    if high and len(peers) >= 10:
        nearest = sorted(peers, key=lambda p: abs(p[0] - queue))[:10]
        if min(duration for _, duration in nearest) > remaining + 10:
            return "early"
    return None


def test_disagreements():
    peers = [(n, 91) for n in range(10)]
    assert policy(60, False, 5, peers) == "deadline"
    assert policy(60, True, 5, peers) == "deadline"
    assert policy(0, True, 5, peers) is None
    assert policy(80, False, 5, peers) is None
    assert policy(80, True, 5, peers) == "early"
    assert policy(81, True, 5, peers) is None
    assert policy(80, True, 5, peers[:-1]) is None
    assert policy(80, True, 5, peers + [(5, 65)]) is None


def test_locked_deadline_policy(storage, monkeypatch, tmp_path):
    proof = Path(os.environ["REPORT"]).parent if "REPORT" in os.environ else tmp_path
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
        start = datetime.fromisoformat(record["observed_at"])
        end = datetime.fromisoformat(record["outcome_observed_at"])
        peers.append((record["features"]["open_tickets"], (end - start).total_seconds()/60))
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


    # Only the next unused block. No v1 evaluation rows, controls or outcome generation.
    held = [snapshot(i) for i in FRESH]
    assert len(held) == HOLDOUT == 80 and digest(held) == LOCK
    version = dict(synthetic=True, protocol=PROTOCOL, history_sha=dataset, snapshots_sha=LOCK,
                   model_sha=artifact, registry=REF, consent=disclosure["scope_digest"],
                   baseline_minutes=60, threshold=.65, neighbors=10, margin_minutes=10)
    assert PredictiveOperationsEngine.RISK_THRESHOLD == version["threshold"]
    (proof / "locked-inputs.json").write_bytes(encoded({"seal": version, "snapshots": held}))
    print("V2 sealed", json.dumps(version, sort_keys=True), flush=True)

    # Unscored challenges. Make every negative otherwise due, including foreign/revoked reads.
    controls = [snapshot(i) for i in range(284, 292)]
    for row in controls:
        at = datetime.fromisoformat(row["observed_at"])
        row["original_deadline_at"] = (at + timedelta(minutes=60)).isoformat()
    sources = {r["entity_id"]: r["source_ref"] for r in held + controls}
    controls[0]["features"].pop("open_tickets")
    controls[1]["available_at"]["backlog_ratio"] = controls[1]["original_deadline_at"]
    controls[2]["expected_output"] = "forbidden"
    controls[3]["original_deadline_at"] = controls[3]["observed_at"]
    controls[4].pop("source_ref")
    controls[5]["source_ref"] = controls[6]["source_ref"]
    snapshots = {r["entity_id"]: encoded(r) for r in held + controls}
    clocks = {r["entity_id"]: r["observed_at"] for r in held + controls}
    assert len(snapshots) == len(set(sources.values())) == HOLDOUT + len(controls)
    clocks[controls[6]["entity_id"]] = controls[6]["original_deadline_at"]

    app = FastAPI()
    app.include_router(admin_intelligence.router)
    app.dependency_overrides[get_settings] = lambda: settings
    engine = PredictiveOperationsEngine(settings)
    cache, traces, warnings = {}, set(), set()

    @app.get(PATH + "{ticket}")
    async def evaluate(ticket: str, org_id: str = Depends(get_org_context), auth=Depends(require_admin)):
        assert auth[1] == org_id
        if ticket not in snapshots:
            return {"abstain": "source"}
        row = json.loads(snapshots[ticket])
        if row.get("entity_id") != ticket or row.get("source_ref") != sources[ticket]:
            return {"abstain": "source"}
        assert row["synthetic"] is True
        if row["org_id"] != org_id:
            return {"abstain": "workspace"}
        if not await training_is_approved(org_id, MODEL, settings):
            return {"abstain": "consent"}
        reason = refusal(row)
        if reason:
            return {"abstain": reason}
        if clocks[ticket] >= row["original_deadline_at"]:
            return {"abstain": "expired"}
        if clocks[ticket] != row["observed_at"]:
            return {"abstain": "stale"}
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
        if not await training_is_approved(org_id, MODEL, settings):
            return {"abstain": "consent"}
        reason = policy(minutes(row), bool(alerts), row["features"]["open_tickets"], peers)
        if reason:
            assert ticket not in warnings
            warnings.add(ticket)
        decision.update(seal=key, risk=card["risk_score"], model_warning=bool(alerts),
                        warning=reason is not None, reason=reason,
                        baseline=minutes(row) <= version["baseline_minutes"])
        assert not decision["baseline"] or decision["reason"] == "deadline"
        cache[key] = decision
        return {"decision": decision, "replay": False}

    def signed(actor, tenant=org):
        token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                            "exp": int(time.time()) + 300}, settings.supabase_jwt_secret, algorithm="HS256")
        return {"Authorization": "Bearer " + token, "x-org-id": tenant}

    with TestClient(app) as http:
        headers = signed(admin)
        first = PATH + controls[-1]["entity_id"]
        assert http.get(first).status_code == 401
        assert http.get(first, headers=signed(member)).status_code == 403
        assert http.get(first, headers=signed(admin, foreign)).json() == {"abstain": "workspace"}
        # Keep the real registered domain summary as a separate negative control.
        summary = http.get(SUMMARY, headers=headers)
        assert summary.status_code == 200 and summary.json()["predictions"][MODEL]["reason"] == "no_features"
        fetch.reset_mock()
        reasons = ["feature_schema", "late_feature", "unexpected_field", "deadline_passed",
                   "source", "source", "expired"]
        for row, reason in zip(controls[:-1], reasons, strict=True):
            assert http.get(PATH + row["entity_id"], headers=headers).json() == {"abstain": reason}
        assert not cache and not traces and not warnings and not fetch.called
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
        print("V2 decisions", sealed, flush=True)
        fetch.reset_mock()
        for item in decisions:
            again = http.get(PATH + item["entity_id"], headers=headers)
            assert again.json() == {"decision": item, "replay": True}
        assert warnings == {item["entity_id"] for item in decisions if item["warning"]}
        assert len(warnings) == sum(item["warning"] for item in decisions)
        due = next(item for item in decisions if item["baseline"])
        cached = PATH + due["entity_id"]
        clocks[due["entity_id"]] = due["original_deadline_at"]
        assert http.get(cached, headers=headers).json() == {"abstain": "expired"}
        clocks[due["entity_id"]] = due["observed_at"]
        # Withdraw only the disposable fixture consent. A cached result must not be served.
        revoked = {SETTINGS_KEY: {MODEL: {"state": "revoked", "actor_id": admin,
                   "scope_digest": disclosure["scope_digest"], "sharing_scope": disclosure["sharing_scope"]}}}
        sql.execute("UPDATE organizations SET settings=%s WHERE id=%s", (Jsonb(revoked), org))
        assert http.get(first, headers=headers).json() == {"abstain": "consent"}
        assert http.get(cached, headers=headers).json() == {"abstain": "consent"}
        assert not fetch.called and len(cache) == HOLDOUT

    logs = sql.execute("SELECT org_id, model_id, version, prediction FROM model_predictions").fetchall()
    assert len(logs) == HOLDOUT
    assert all(str(tenant) == org and name == "local" and v == 1 for tenant, name, v, _ in logs)
    assert {p["execution_evidence"]["trace_id"] for _, _, _, p in logs} == traces
    assert digest(decisions) == sealed
    assert digest(held) == LOCK and all(
        item["seal"] == digest([version, row])
        for item, row in zip(decisions, held, strict=True))
    # Single label opening, after the two aligned decision vectors and eligibility controls.
    print("V2 open labels", sealed, flush=True)
    labels = [outcome(i) for i in FRESH]
    (proof / "synthetic-outcomes.json").write_bytes(encoded(labels))
    baseline = score(decisions, labels, "baseline")
    actual = score(decisions, labels, "warning")
    safe = actual["misses"] <= baseline["misses"] and actual["false_alerts"] <= baseline["false_alerts"]
    gain = (actual["mean_lead_minutes"] > baseline["mean_lead_minutes"]
            or actual["misses"] < baseline["misses"] or actual["false_alerts"] < baseline["false_alerts"])
    report = dict(synthetic=True, protocol=PROTOCOL, baseline=baseline, advisory=actual,
                  synthetic_usefulness=safe and gain, holdout_abstentions=0, excluded_controls=reasons,
                  deadline_only=sum(d["baseline"] and not d["model_warning"] for d in decisions),
                  overlap=sum(d["baseline"] and d["model_warning"] for d in decisions),
                  earlier=sum(d["reason"] == "early" for d in decisions),
                  high_deferred=sum(d["model_warning"] and not d["warning"] for d in decisions),
                  exact_replays=HOLDOUT, execution_rows=len(logs), decisions_sha=sealed,
                  outcomes_sha=digest(labels), real_labels=0)
    (proof / "synthetic-report.json").write_bytes(encoded(report))
    print("V2 result", json.dumps(report, sort_keys=True))
