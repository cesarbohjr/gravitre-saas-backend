"""Provider-free PCM -> signed SLA Rescue -> approval -> BusinessOutcome.

Only the speech/model boundary and external services are simulated. The model
adapter maps exactly one committed spoken request to the normal signed Goal
execute endpoint. It has no approval capability. This does not test live NLU.
Run in the isolated job, which provides a disposable SDK installation and PG.
"""
import asyncio
import base64
import json
import math
import os
import struct
import time
from concurrent.futures import Future
from itertools import islice
from pathlib import Path
from uuid import uuid4

import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.routers import business_outcomes as outcomes, pipecat_voice as voice
from app.services.business_outcome.projector import project_business_outcome
from app.services.verified_play_learning import deliver_verified_play_learning
from tests.db import test_installed_sla_rescue_pg as sla
from tests.db.test_installed_sla_rescue_pg import (
    ACCOUNT, ACTIVITY, CONNECTOR, ENV_ID, ENVIRONMENT, ORG, PLAY, READ,
    REQUESTER, REVIEWER, VENDOR, WF, WRITE, pack_definition,
)

pytestmark = sla.requires_pg
COMMAND = "Run the SLA rescue play for ticket forty two and ask for approval"
HEARD = "Run the SLA rescue play for ticket 42 and ask for approval"  # A spoken record number arrives as its digits (spoken_ids.py).


def pcm_request(patch, http, headers, path, client, settings):
    from app.operators import agent_intelligence
    from app.services import shared_turn_preparation as turns
    from app.services.pipecat_voice import pipeline
    from app.services.pipecat_voice.stt_factory import STT_FLUX
    from app.services.speculative_execution import block_if_speculative, is_speculative
    from tests.e2e import pipecat_voice_harness_server as audio

    result = Future()
    committed = []
    conversation = str(uuid4())
    patch.setattr(audio, "USER_ID", REQUESTER)
    patch.setattr(audio, "USER_UTTERANCE", COMMAND)
    patch.setattr(audio, "STATE", {"pcm_bytes_in": 0})
    patch.setattr(sla.repository, "get_supabase_client", lambda _: client)
    patch.setattr(voice, "get_settings", lambda: settings)
    patch.setattr(voice, "get_supabase_client", lambda _: client)
    patch.setattr(voice, "assert_voice_org_enabled", lambda *_a, **_k: {})
    patch.setattr(voice, "resolve_seat_context", lambda *_a, **_k: None)
    patch.setattr(voice, "assert_agent_voice_use", lambda *_a, **_k: None)
    patch.setattr("app.services.chat_turn_cancel_service.clear_stop", lambda *_a, **_k: None)
    patch.setattr(turns, "build_turn_system_prompt", lambda *a, **k: "Use this workspace only.")

    async def local_moderation(*args, **kwargs):
        # Same local external guardrail boundary as the PCM browser harness.
        return None

    patch.setattr(turns, "enforce_turn_guardrails", local_moderation)
    build = pipeline.build_pipecat_voice_task
    builds = []

    def with_audio(**kw):
        builds.append((kw["user_id"], kw["org_id"], kw["conversation_id"]))
        return build(**kw, stt_service=audio.ScriptedFluxSTT(), tts_service=audio.ToneTTS(),
                     stt_service_info={"stt_provider_key": STT_FLUX, "stt_provider": "fixture"})

    patch.setattr(pipeline, "build_pipecat_voice_task", with_audio)

    class SpokenPlanner:
        async def execute_task_streaming(self, **kw):
            # Decline speculative planning before touching the result channel.
            # The normal coordinator must deliver a committed turn instead.
            block_if_speculative("start installed Play")
            try:
                assert not is_speculative() and kw["spoken_mode"]
                assert (kw["user_id"], kw["org_id"], kw["conversation_id"]) == (REQUESTER, ORG, conversation)
                assert kw["query"].strip().rstrip(".").casefold() == HEARD.casefold()
                assert audio.STATE["pcm_bytes_in"] >= audio.FINAL_AFTER_BYTES
                committed.append(kw["conversation_id"])
                assert len(committed) == 1
                response = await asyncio.to_thread(http.post, path, json={}, headers=headers)
                result.set_result(response)
            except Exception as exc:
                if not result.done():
                    result.set_exception(exc)
                raise
            yield audio.AssistantStreamComplete(
                full_content="Request received.", tool_results=[], react_result=None,
                model="fixture", message_id=str(uuid4()))

    patch.setattr(agent_intelligence, "get_agent_intelligence", SpokenPlanner)
    url = f"/api/voice/pipecat/ws?org_id={ORG}&conversation_id={conversation}"
    denied = []
    for case, target, auth, error in (
        ("missing_token", url, {}, "auth"),
        ("invalid_token", url, {"Authorization": "Bearer invalid"}, "auth"),
        ("expired_token", url, signed(REQUESTER, settings, age=3600), "auth"),
        ("wrong_org", url.replace(ORG, sla.OTHER_ORG), {**headers, "x-org-id": sla.OTHER_ORG}, "forbidden"),
    ):
        with http.websocket_connect(target, headers=auth) as ws:
            assert ws.receive_json()["error_class"] == error
            close = ws.receive()
            assert close["type"] == "websocket.close" and close["code"] == 1008
        assert not builds and not committed
        denied.append(case)
    with http.websocket_connect(url, headers=headers) as ws:
        assert ws.receive_json()["type"] == "session.ready"
        assert not committed
        samples = struct.pack("<320h", *(round(4000 * math.sin(math.pi * i / 16)) for i in range(320)))
        for _ in range(50):
            ws.send_json({"type": "audio", "pcm16_b64": base64.b64encode(samples).decode("ascii")})
            time.sleep(0.02)
        response = result.result(timeout=25)
    assert builds == [(REQUESTER, ORG, conversation)] and committed == [conversation]
    assert response.status_code == 200 and response.json()["started"] == [PLAY], response.status_code
    return audio.STATE["pcm_bytes_in"], dict(route=voice.pipecat_voice_ws.__name__, acceptedSessions=len(builds),
                                               deniedBeforePipeline=denied, membership="disposable_postgresql")


def setup(patch, client, settings):
    sla.local_services(patch, client, triggered=False)
    noop = lambda *a, **kw: None
    patch.setattr(sla.goals, "shared_service_client", lambda *a, **kw: client)
    for mod in (outcomes, sla.workflows):
        patch.setattr(mod, "get_supabase_client", lambda _: client)
    for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started",
                 "emit_execute_rejected", "require_feature", "write_audit_event"):
        patch.setattr(sla.workflows, name, noop)
    for mod in ("app.billing.service", "app.marketplace.service", "app.routers.workflows"):
        patch.setattr(mod + ".get_plan_for_org", lambda *a, **kw: {"workflow_runs_included": 0})
    patch.setattr(sla.repository, "mirror_legacy_run_to_contract", noop)
    patch.setattr("app.services.approval_record_service.finalize_contract_approval", noop)
    patch.setattr("app.services.transparency_service.record_human_override", noop)
    patch.setattr("app.connectors.rate_limit.enforce_rate_limit", noop)
    patch.setattr("app.workflows.audit.write_audit_event", noop)

    async def advisory(_target):
        return None

    async def analysis(*args, **kwargs):
        return {"source_output": {"answer": json.dumps({"status": "resolved"}), "summary": "analysis",
                                  "tool_calls": []}, "summary": "analysis"}

    patch.setattr(sla.handlers, "execute_agent_step_with_handoff", analysis)
    app = FastAPI()
    app.state.goal_recommendation_reviewer = advisory
    for mod in (sla.goals, sla.workflows, sla.plays, outcomes, voice):
        app.include_router(mod.router)
    app.dependency_overrides[sla.goals.get_settings] = lambda: settings
    return app


def signed(actor, settings, *, age=0):
    now = int(time.time()) - age
    token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                        "iat": now, "exp": now + 300}, settings.supabase_jwt_secret, algorithm="HS256")
    return {"Authorization": "Bearer " + token, "x-org-id": ORG, "x-environment": ENVIRONMENT}


def sdk(db, reader, calls, before_readback, observations):
    def observe(ctx, params, action):
        assert (ctx.org_id, str(ctx.connector_id), params["ticket_id"]) == (ORG, CONNECTOR, "42")
        calls.append(action)

    def read(ctx, params):
        observe(ctx, params, READ)
        if calls == [READ, ACTIVITY, WRITE, READ]:
            before_readback()
        account, ticket, state, due, resolved = reader.execute(
            "SELECT account,ticket,state,due_by,resolved_at FROM fixture_source WHERE connector=%s AND ticket=%s",
            (ctx.connector_id, params["ticket_id"])).fetchone()
        observations.append((str(ctx.connector_id), account, ticket, state))
        return sla.NormalizedResult(True, READ, {"ticket": {
            "id": ticket, "status": state, "due_by": due.isoformat(), "stats": {"resolved_at": resolved.isoformat() if resolved else None}}},
            connector_id=ctx.connector_id, measurement_source={"account": account, "connector_id": str(ctx.connector_id),
                                                             "environment": ctx.environment_name, "record_id": ticket})

    def history(ctx, params):
        observe(ctx, params, ACTIVITY)
        return sla.NormalizedResult(True, ACTIVITY, {"activities": []}, connector_id=ctx.connector_id)

    def update(ctx, params):
        observe(ctx, params, WRITE)
        assert params["status"] == "resolved"
        assert reader.execute("SELECT id::text,approval_status FROM workflow_runs").fetchall() == [
            (str(ctx.run_id), "approved")]
        assert db.execute("UPDATE fixture_source SET state=%s,writes=writes+1 WHERE connector=%s AND ticket=%s",
                          (params["status"], ctx.connector_id, params["ticket_id"])).rowcount == 1
        return sla.NormalizedResult(True, WRITE, {"id": params["ticket_id"]}, connector_id=ctx.connector_id)

    sla.register_from_manifest(
        sla.manifest(), {"tickets.get": read, "tickets.activities": history, "tickets.update": update},
        planner_bindings=sla.BINDINGS,
        readiness=lambda _client, org, row, *_a, **_k: org == ORG and str(row["id"]) == CONNECTOR,
        measurement_identity=lambda _client, org, row: ACCOUNT if (
            org == ORG and str(row["id"]) == CONNECTOR and row["environment"] == ENVIRONMENT) else None)


class EvidenceClient(sla.InstalledClient):
    """Add the bounded PostgREST IN read using the same disposable SQL transport."""

    def table(self, name):
        query = super().table(name)
        if name == "intelligence_outcome_events":
            def in_(column, values):
                assert query.row is None and not query.ordering and not query.cap
                batch = sla._PgQuery(self.db, name, lambda: None)
                for key, op, value in query.filters:
                    assert op == "="
                    batch.eq(key, value)
                return batch.in_(column, values)

            query.in_ = in_
        return query


def continuity(http, owner, client, settings, reader, goal, run, sha, folder, calls, patch):
    """Record signed HTTP responses and independent PG evidence without enriching either body."""
    from datetime import UTC, datetime, timedelta

    scope = {"orgId": ORG, "environment": ENV_ID}
    progress = f"/api/goals/objectives/{goal}/progress"
    readout = f"/api/business-outcomes/{run}"
    stages = []
    refusals = []
    # Match the existing installed SLA fixture's measurement clock. Store real
    # UTC capture times separately from the simulated scheduler's as-of input.
    assert reader.execute("SELECT id::text FROM environments WHERE org_id=%s AND name=%s AND is_active",
                          (ORG, ENVIRONMENT)).fetchall() == [(ENV_ID,)]

    def get(path, *, org=ORG):
        request = str(uuid4())
        response = http.get(path, headers={**owner, "x-org-id": org, "x-request-id": request})
        sent = response.request
        assert sent.headers["x-request-id"] == request and sent.headers["x-environment"] == ENVIRONMENT
        assert sent.headers["authorization"] == owner["Authorization"]
        ctx = dict(captureId=str(uuid4()), requestId=sent.headers["x-request-id"], recordedBy="signed-pcm-sla",
                   transport="http", timeZone="UTC", authenticated=True, orgId=sent.headers["x-org-id"],
                   environment=ENV_ID, method=sent.method, path=sent.url.path,
                   capturedAt=datetime.now(UTC).isoformat(timespec="milliseconds"))
        if org != ORG:
            assert response.status_code == 403
            refusals.append(dict(case="wrong_workspace", capture=dict(
                context=ctx, status=response.status_code, body=response.json())))
            return
        assert response.status_code == 200, response.status_code
        body = response.json()
        item = dict(context=ctx, status=response.status_code, body=body)
        if path == readout:
            item.update(answerKind="outcome_readout", body=body["businessOutcome"])
        return item

    def stage(phase):
        time.sleep(.005)  # Front compares millisecond timestamps.
        main = get(progress)
        voice = get(readout)
        assert main["body"]["objectiveId"] == goal
        assert voice["body"]["runId"] == run
        total = main["body"]["attributedToObjective"].get(sla.METRIC)
        assert total == (None if phase == "before_measurement" else 1), (phase, total)
        print("continuity", phase, "total", total, "links", "linkedRecords" in main["body"],
              "readout goal", "objectiveId" in voice["body"], "receipt", "receiptId" in voice["body"])
        records = main["body"]["linkedRecords"]
        assert records["status"] == "available" and records["truncated"] is False
        print("Linked readback", phase, main["body"]["attributionStatus"], len(records["runs"]))
        link, = records["runs"]
        assert link["runId"] == run and link["approvalStatus"] == "approved"
        assert reader.execute("SELECT id::text FROM play_runs WHERE org_id=%s AND %s=ANY(workflow_run_ids)",
                              (ORG, run)).fetchall() == [(link["playRunId"],)]
        assert voice["body"]["objectiveId"] == goal and voice["body"]["environmentId"] == ENV_ID
        if phase == "before_measurement":
            assert link["verifiedOutcomes"] is None and "receiptId" not in voice["body"]
        else:
            if main["body"]["attributionStatus"] != "available":
                from app.services.objective_performance_intelligence import qualified_objective_decisions
                _, reasons = qualified_objective_decisions(
                    client, ORG, ENVIRONMENT, ENV_ID, {goal}, events(), tick - timedelta(days=1), tick)
                print("Receipt exclusions", sorted(reasons))
            assert main["body"]["attributionStatus"] == "available"
            effect, = link["verifiedOutcomes"]
            assert effect["result"] == "success" and effect["outcomeId"] == decision["id"]
            assert voice["body"]["receiptId"] == effect["receiptId"] == receipt["receiptId"]
        stages.append(dict(label=phase, scope=scope, originatingGoalId=goal, runId=run, metricKey=sla.METRIC,
                           goals={goal: main["body"]}, voiceOutcome=voice["body"],
                           evidence=dict(phase=phase, goal=main, voice=voice)))

    def events():
        return [r[0] for r in reader.execute(
            "SELECT to_jsonb(e.*) FROM intelligence_outcome_events e WHERE org_id=%s AND workflow_run_id=%s "
            "AND outcome_event='play_business_result' ORDER BY id", (ORG, run)).fetchall()]

    action, = events()
    receipt = action["metadata"]["governed_receipt"]
    assert receipt["runId"] == run
    assert reader.execute("SELECT id::text FROM write_invoke_idempotency WHERE org_id=%s "
                          "AND authority_run_id=%s AND status='completed' AND dispatch_claim_generation=claim_generation",
                          (ORG, run)).fetchall() == [(receipt["receiptId"],)]
    for path in (progress, readout):
        get(path, org=sla.OTHER_ORG)
    stage("before_measurement")
    from app.services import objective_run_readback

    tick = datetime.now(UTC) + timedelta(hours=3)
    # Evaluate the reader at the same simulated observation time as the scheduler.
    patch.setattr(objective_run_readback, "_now", lambda: tick)
    reread = sla.measurement.tool_reader(client, ORG, settings=settings, environment_name=ENVIRONMENT,
                                         connector_id=CONNECTOR)

    def measure():
        return sla.measurement.measure_actioned_row(client, ORG, action, reader=reread, now=tick).as_dict()

    # The approved status change cannot establish when the ticket resolved.
    n = len(calls)
    assert measure()["verified"] == 0 and calls[n:] == [READ] and events() == [action]
    assert reader.execute("UPDATE fixture_source SET resolved_at=clock_timestamp() WHERE connector=%s "
                          "AND account=%s AND ticket='42' AND state='resolved' AND writes=1 AND resolved_at IS NULL",
                          (CONNECTOR, ACCOUNT)).rowcount == 1
    n = len(calls)
    assert measure()["verified"] == 1 and calls[n:] == [READ]
    settled = events()
    decision, = [e for e in settled if e["metadata"]["verification_state"] == "VERIFIED SUCCESS"]
    assert len(settled) == 2 and decision["metadata"]["governed_receipt"] == receipt
    assert decision["metadata"]["verified_from_actioned_outcome_id"] == action["id"]
    stage("after_attestation")
    assert measure()["verified"] == 0 and events() == settled
    assert calls[-1] == READ
    stage("after_replay")
    assert calls.count(WRITE) == 1
    evidence = dict(provenance="joined", source=sha, timeZone="UTC", measurementAsOf=tick.isoformat(),
                    stages=stages, refusals=refusals)
    (folder / "continuity.json").write_text(json.dumps(evidence))


def capture(http, headers, run):
    response = http.get(f"/api/business-outcomes/{run}", headers=headers)
    assert response.status_code == 200, response.status_code
    dto = response.json()["businessOutcome"]
    assert dto["id"] == run
    return dto

@pytest.mark.parametrize("state", ["pending_approval", "awaiting_approval", "running", "verifying"])
def test_run_link_cannot_verify_a_pending_request(state):
    run = str(uuid4())
    dto = project_business_outcome(
        org_id=ORG, run={"id": run, "status": state, "approval_status": "pending"},
        execution_result={"success": False, "result_url": f"/runs/{run}"},
    ).to_dict()
    assert dto["status"] == state
    assert "verified" not in dto["lifecycleStatesReached"]
    assert (dto["sections"].get("verification") or {}).get("verified") is not True


def test_readback_does_not_hide_durable_confirmation_pending():
    run = str(uuid4())
    outcome = project_business_outcome(
        org_id=ORG, run={"id": run, "status": "verifying"},
        execution_result={"success": True, "result_url": f"/runs/{run}",
                          "structured": {"durable_confirmation_pending": True,
                                         "verification": {"required": True, "verified": True}}},
    ).to_dict()
    assert outcome["status"] == "verifying"
    assert "verified" not in outcome["lifecycleStatesReached"]
    section = outcome["sections"]["verification"]
    assert section["verified"] is False and section["method"] == "durable_run_confirmation_pending"


def test_signed_pcm_to_separately_verified_play(monkeypatch, pack_definition):
    sha = os.environ["GRAVITRE_JOINED_SOURCE_SHA"]
    folder = Path(os.environ["GRAVITRE_PLAY_JOIN_DIR"])
    migrations = ("20261116160849_atomic_workflow_run_parameters.sql",
                  "20261116161807_atomic_outcome_and_monotonic_receipts.sql",
                  "20261206202000_bind_workflow_run_environment_at_insert.sql",
                  "20261012024141_domain_event_outbox.sql", "20261013020000_domain_event_claim_handled_types.sql")
    with sla.pg_cluster(*sla.s1._schema(), sla.SCHEMA_ADDITIONS, sla.SCHEMA,
                        *((sla.MIGRATIONS / name).read_text() for name in migrations)) as pg:
        config = dict(host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True)
        with psycopg.connect(**config) as db, psycopg.connect(**config) as reader:
            pg.meter = pg.review_probe = None
            client = EvidenceClient(db, pg)
            db.execute("ALTER TABLE run_approvals ADD COLUMN IF NOT EXISTS created_at timestamptz DEFAULT now()")
            for statement in islice(sla.projection_schema(), 4):
                db.execute(statement)
            db.execute("SET request.jwt.claim.role='service_role'")
            db.execute("CREATE TABLE IF NOT EXISTS conversations(id uuid, org_id uuid, user_id uuid,last_summary text)")
            db.execute("INSERT INTO organizations VALUES (%s,NULL)", (ORG,))
            db.execute("INSERT INTO environments VALUES (%s,%s,%s,true)", (ENV_ID, ORG, ENVIRONMENT))
            for actor in (REQUESTER, REVIEWER):
                db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, actor))
            db.execute("ALTER TABLE organization_members ADD COLUMN created_at timestamptz DEFAULT now()")
            db.execute("INSERT INTO connectors(id,org_id,environment,vendor,type,status) VALUES (%s,%s,%s,%s,%s,'active')",
                       (CONNECTOR, ORG, ENVIRONMENT, VENDOR, VENDOR))
            db.execute("INSERT INTO fixture_source VALUES (%s,%s,'42','open',now()+interval '2 hours',NULL,0)",
                       (CONNECTOR, ACCOUNT))
            settings = sla.Settings(app_env="dev", supabase_url="http://127.0.0.1:1",
                                    supabase_anon_key="fixture", supabase_service_role_key="fixture",
                                    supabase_jwt_secret=uuid4().hex + uuid4().hex,
                                    connector_secrets_encryption_key="a" * 64,
                                    disable_execute=False, disable_connectors=False).model_copy(update={
                                        "voice_pipecat_enabled": True, "voice_keyterms_v1": False,
                                        "voice_pipecat_stt_fallback_enabled": False})
            app = setup(monkeypatch, client, settings)
            http = TestClient(app)
            calls = []
            observed = []
            snapshots = []

            def read_during_verification():
                states = reader.execute(
                    "SELECT status,dispatch_committed_at IS NOT NULL,dispatch_claim_generation=claim_generation "
                    "FROM write_invoke_idempotency WHERE org_id=%s AND authority_run_id=%s",
                    (ORG, run)).fetchall()
                print("Receipt boundary", states, reader.execute(
                    "SELECT status FROM workflow_steps WHERE run_id=%s ORDER BY step_index", (run,)).fetchall())
                assert states == [("completed", True, True)]
                steps = reader.execute(
                    "SELECT to_jsonb(s.*) FROM workflow_steps s WHERE org_id=%s AND run_id=%s ORDER BY step_index",
                    (ORG, run)).fetchall()
                active, = [s for s, in steps if s["status"] == "running"]
                gate, = [s for s, in steps if (s.get("output_snapshot") or {}).get("seal_spent_by") == active["id"]]
                assert gate["status"] == "completed" and gate["output_snapshot"]["approved"] is True
                observed.append(capture(http, owner, run))

                stored, = reader.execute(
                    "SELECT to_jsonb(w.*) FROM workflow_runs w WHERE org_id=%s AND id=%s",
                    (ORG, run)).fetchone()
                snapshots.append((stored, [s for s, in steps]))
                assert reader.execute(
                    "SELECT to_jsonb(s.*) FROM workflow_steps s WHERE org_id=%s AND run_id=%s ORDER BY step_index",
                    (ORG, run)).fetchall() == steps

            source_reads = []
            sdk(db, reader, calls, read_during_verification, source_reads)
            owner, reviewer = signed(REQUESTER, settings), signed(REVIEWER, settings)
            created = http.post("/api/goals/objectives", headers=owner,
                                json={"statement": "Improve SLA compliance", "definitionConfirmed": True})
            assert created.status_code == 200, created.status_code
            goal = created.json()["objectiveId"]
            client.table("play_installations").insert({
                "id": str(uuid4()), "org_id": ORG, "environment_name": ENVIRONMENT, "play_key": PLAY,
                "operating_mode": "ACT WITH APPROVAL", "status": "active"}).execute()
            db.execute("INSERT INTO workflow_defs VALUES (%s,%s,'SLA Rescue',%s,now())",
                       (WF, ORG, Jsonb({"play": {"key": PLAY, "version": "1"}})))
            db.execute("INSERT INTO workflow_active_versions VALUES (%s,%s,%s,NULL)", (ORG, WF, ENVIRONMENT))
            version = sla.activate(db, bound=True)

            def links():
                return reader.execute("SELECT to_jsonb(workflow_run_ids) FROM play_runs WHERE org_id=%s",
                                      (ORG,)).fetchall()

            def votes():
                return reader.execute("SELECT run_id::text,approver_id::text FROM run_approvals").fetchall()

            def source():
                return reader.execute("SELECT state,writes FROM fixture_source WHERE connector=%s AND account=%s "
                                      "AND ticket='42'", (CONNECTOR, ACCOUNT)).fetchone()

            assert not links() and not votes() and source() == ("open", 0)
            count, voice_auth = pcm_request(monkeypatch, http, owner, f"/api/goals/objectives/{goal}/execute",
                                client, settings)
            (run, state, params, installed), = reader.execute(
                "SELECT id::text,status,parameters,workflow_version_id::text FROM workflow_runs WHERE org_id=%s",
                (ORG,)).fetchall()
            assert state == "pending_approval" and installed == version
            assert params["play"]["objective_id"] == goal and params["_core_objective_environment"] == ENV_ID
            reservations = links()
            assert reservations == [([run],)] and not votes() and not calls and source() == ("open", 0)
            assert not reader.execute("SELECT 1 FROM intelligence_outcome_events").fetchall()
            pending = capture(http, owner, run)
            assert pending["title"] != "Completed work"
            report = dict(schema="gravitre.voice-play-pending.v1", sourceSha=sha, pcmBytes=count,
                          playReservations=len(reservations), approvalVotes=len(votes()),
                          businessOutcome="NOT_MEASURED", pendingOutcome=pending)
            (folder / "pending.json").write_text(json.dumps(report))
            print("PCM admitted, one linked reservation, no votes, no effect, pending projection",
                  pending["status"], (pending.get("sections", {}).get("verification") or {}).get("verified"))

            path = f"/api/workflows/runs/{run}"
            assert http.post(path + "/approve", headers=owner, json={}).status_code == 403
            assert not votes()
            start = http.post(path + "/approve", headers=reviewer, json={})
            assert start.status_code == 200 and start.json()["status"] == "awaiting_approval", start.status_code
            assert votes() == [(run, REVIEWER)] and calls == [READ, ACTIVITY]
            assert source() == ("open", 0)
            approved = {"decision": "approved"}
            assert http.post(path + "/resume", headers=owner, json=approved).status_code == 403
            assert source() == ("open", 0)
            finish = http.post(path + "/resume", headers=reviewer, json=approved)
            assert finish.status_code == 200 and finish.json()["status"] == "completed", finish.status_code
            assert http.post(path + "/resume", headers=reviewer, json=approved).status_code == 400
            assert links() == reservations and votes() == [(run, REVIEWER)]
            assert calls == [READ, ACTIVITY, WRITE, READ] and source() == ("resolved", 1)
            assert reader.execute("SELECT status,connector_id::text,invoke_action,dispatch_committed_at IS NOT NULL "
                                  "FROM write_invoke_idempotency WHERE org_id=%s AND authority_run_id=%s",
                                  (ORG, run)).fetchall() == [("completed", CONNECTOR, WRITE, True)]
            (event, verification), = reader.execute(
                "SELECT id::text,metadata->>'verification_state' FROM intelligence_outcome_events "
                "WHERE org_id=%s AND workflow_run_id=%s", (ORG, run)).fetchall()
            assert verification == "ACTIONED"
            assert deliver_verified_play_learning(client, ORG, event) == "ineligible"
            assert source_reads == [(CONNECTOR, ACCOUNT, "42", "open"), (CONNECTOR, ACCOUNT, "42", "resolved")]
            (write_step, snapshot), = reader.execute(
                "SELECT id::text,output_snapshot FROM workflow_steps WHERE org_id=%s AND run_id=%s "
                "AND step_id='sla-approved-status-update' AND status='completed'", (ORG, run)).fetchall()
            proof = snapshot["verification"]
            assert proof["verified"] is True and proof["method"] == "sdk_field_assert"
            assert (proof["action"], proof["read_action"], proof["resource_id"]) == (WRITE, READ, "42")
            assert proof["compared"] == [{"field": "status", "match": True, "observed_present": True}]
            completed = capture(http, owner, run)
            print("Stored SDK check", proof["method"], "projected",
                  (completed["sections"].get("verification") or {}).get("method"))
            (folder / "core-step.json").write_text(json.dumps({
                "source_sha": sha, "pending": pending, "completed": completed,
                "writeStepId": write_step, "sourceStates": [r[3] for r in source_reads],
                "sourceCheck": proof["method"], "readAction": proof["read_action"],
            }))
            assert completed["status"] == "completed"
            assert "verified" in completed["lifecycleStatesReached"]
            assert completed["sections"]["verification"]["method"] == "core_step_readback"
            assert completed["sections"]["verification"]["verified"] is True
            final = dict(schema="gravitre.voice-play-verified.v1", sourceSha=sha, pending=pending, completed=completed,
                         separateApprovalVotes=len(votes()), externalFixtureEffects=source()[1],
                         independentReadback=True, nexusAdmission="rejected_no_governed_measurement")
            (folder / "final.json").write_text(json.dumps(final))
            print("Separate reviewer, sealed write confirmation, one verified readback, replay refused, no learning")
            waiting, = observed
            print("Source readback boundary", waiting["status"],
                  (waiting.get("sections", {}).get("verification") or {}).get("verified"),
                  voice_auth["deniedBeforePipeline"])
            assert "verified" not in waiting["lifecycleStatesReached"]
            assert (waiting["sections"].get("verification") or {}).get("verified") is not True
            assert waiting["title"] != "Completed work"
            if waiting["status"] == "verifying":
                voice_report = dict(sourceSha=sha, providerMode="synthetic", voiceIngress="pcm_websocket",
                                    voiceAuth=voice_auth, pending=waiting, completed=completed,
                                    nexusAdmission=final["nexusAdmission"])
                (folder / "voice.json").write_text(json.dumps(voice_report))
            continuity(http, owner, client, settings, reader, goal, run, sha, folder, calls, monkeypatch)
            assert links() == reservations and votes() == [(run, REVIEWER)] and source() == ("resolved", 1)
            assert waiting["status"] == "verifying"

            # On the same signed GET, keep completion, approval, URL and receipt
            # intact while withholding or contradicting just the persisted proof.
            # No modified response enters the Web evidence files.
            reads = list(calls)
            for case, replacement in (
                ("absent", None),
                ("foreign_record", {**proof, "resource_id": "43", "entity_id": "43"}),
                ("wrong_read", {**proof, "read_action": ACTIVITY}),
                ("unobserved", {**proof, "compared": [{**proof["compared"][0], "observed_present": False}]}),
                ("unmatched", {**proof, "compared": [{**proof["compared"][0], "match": False}]}),
            ):
                changed = snapshot.copy()
                if replacement is None:
                    changed.pop("verification")
                else:
                    changed["verification"] = replacement
                with db.transaction(force_rollback=True):
                    assert db.execute(
                        "UPDATE workflow_steps SET output_snapshot=%s WHERE org_id=%s AND run_id=%s AND id=%s",
                        (Jsonb(changed), ORG, run, write_step)).rowcount == 1
                    denied = capture(http, owner, run)
                    assert denied["status"] == "completed" and denied["id"] == completed["id"]
                    assert "verified" not in denied["lifecycleStatesReached"], case
                    section = denied["sections"]["verification"]
                    assert section["verified"] is False and section["method"] == "core_step_unproven", case
                    print("Signed step refusal", case)
            assert reader.execute(
                "SELECT output_snapshot FROM workflow_steps WHERE org_id=%s AND run_id=%s AND id=%s",
                (ORG, run, write_step)).fetchone() == (snapshot,)
            restored = capture(http, owner, run)
            assert restored["sections"]["verification"] == completed["sections"]["verification"]
            assert calls == reads and source() == ("resolved", 1) and votes() == [(run, REVIEWER)]

            # Keep the malformed-storage control outside the SDK call. Even
            # if it fails, the signed journey and its readback remain real.
            from app.services import objective_outcome_receipts as receipts
            from app.services.objective_run_readback import awaiting_sealed_readback

            (stored, in_flight), = snapshots
            assert awaiting_sealed_readback(client, ORG, stored, in_flight)
            row = receipts.committed_receipt_row(client, ORG, run, WRITE)
            with monkeypatch.context() as negative:
                malformed = {**row, "original_args": list(row["original_args"].items())}
                negative.setattr(receipts, "committed_receipt_row", lambda *a: malformed)
                assert not awaiting_sealed_readback(client, ORG, stored, in_flight)
