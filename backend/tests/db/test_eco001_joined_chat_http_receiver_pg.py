"""ECO-001 joined HTTP Chat -> governed invoke -> independent receiver -> SQL ledger.

The mounted FastAPI route, signed JWT verification, real Chat execution adapter,
ToolContext, tool_service.invoke_tool and Postgres claim/finalize are exercised.
The provider is an isolated *test* process, not a third-party live account.
The durable variants additionally exercise the actual claim/replay, connector run
finalizer, conversation outcome builders, declared entity verifier and core SQL
writers, then relay the actual terminal outbox to a durable synthetic consumer.
Supabase and conversation persistence use narrow SQL transport adapters; HITL
lookup, vendor credentials/read transport and optional channels are adapted.
This is not production, real HubSpot, production CAS/RLS or physical voice proof.
"""
from __future__ import annotations

import json
import os
from contextlib import ExitStack
from dataclasses import replace
import time
import urllib.request
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import psycopg
from psycopg.types.json import Jsonb
import pytest
from fastapi.testclient import TestClient

from app.auth.dependencies import get_environment_context, get_org_context
from app.config import Settings, get_settings
from app.main import app
from app.routers import assistant
from app.services import chat_connector_execution_service, conversation_state_service, tool_service
from app.services.chat_connector_execution_service import ChatConnectorExecutionService, ConnectorActionPlan
from app.services.tool_registry import get_tool_registry
from app.services.tool_types import NormalizedResult
from app.services.write_invoke_idempotency import WriteClaimResult, WriteFinalizeResult
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_write_invoke_idempotency_pg import BOOTSTRAP_SQL, ORG_A
from tests.db.test_autonomous_independent_write_pg import IndependentFixture
from tests.db.write_recovery_context_fixture import AUTH_ROLE_SQL, CONTEXT_SQL, bind_recovery_context

pytestmark = requires_pg
ACTION = "hubspot.contacts.create"
CONVERSATION = "joined-chat-conversation"
ACTOR = "44444444-4444-4444-8444-444444444444"


class ScopedQuery:
    def __init__(self):
        self.filters = []
        self.owner_authorized = False

    def select(self, *_):
        return self

    def eq(self, name, value):
        self.filters.append((name, value))
        return self

    def limit(self, *_):
        return self

    def execute(self):
        required = {"id": CONVERSATION, "org_id": ORG_A, "user_id": ACTOR}
        self.owner_authorized = (
            all(item in self.filters for item in required.items())
            and all(required.get(key, value) == value for key, value in self.filters)
        )
        return SimpleNamespace(data=[{"id": CONVERSATION}] if self.owner_authorized else [])


class OrgSettingsQuery:
    def __init__(self):
        self.filters = []

    def select(self, *_):
        return self

    def eq(self, name, value):
        self.filters.append((name, value))
        return self

    def limit(self, *_):
        return self

    def execute(self):
        assert ("id", ORG_A) in self.filters
        return SimpleNamespace(data=[{"settings": {}}])


class ScopedDb:
    def __init__(self):
        self.lookups = []

    @property
    def owner_checks(self):
        return sum(query.owner_authorized for query in self.lookups)

    def table(self, table):
        if table == "organizations":
            return OrgSettingsQuery()
        assert table == "conversations", "Unexpected Supabase read at the tested boundary"
        query = ScopedQuery()
        self.lookups.append(query)
        return query


class DurableScopedDb(ScopedDb):
    """Conversation ownership transport plus unmodified canonical SQL repository."""
    def __init__(self, pg):
        super().__init__()
        from tests.master_qa.canonical_pg_repository import PgRepositoryClient
        self.canonical = PgRepositoryClient(pg)

    def table(self, table):
        if table in {"organizations", "conversations"}:
            return super().table(table)
        return self.canonical.table(table)

    def rpc(self, name, params):
        return self.canonical.rpc(name, params)


class SqlConversationState:
    """SQL transport adapter; production claim, outcome builders and merge execute.

    This does not certify production PostgREST/RLS or its concurrent CAS RPC.
    Each state mutation below takes a real SQL row lock in the disposable DB.
    """
    def __init__(self, pg, state):
        self.pg = pg
        pg.psql("CREATE TABLE public.qa_chat_state (id text, org_id uuid, state jsonb, PRIMARY KEY(id, org_id))")
        with self.connect() as conn:
            conn.execute("INSERT INTO public.qa_chat_state VALUES (%s,%s,%s)",
                         (CONVERSATION, ORG_A, Jsonb(state)))

    def connect(self):
        return psycopg.connect(host=self.pg.host, port=self.pg.port, dbname="postgres", user="postgres")

    async def get_task_state(self, conversation_id, org_id, **_kwargs):
        with self.connect() as conn:
            row = conn.execute("SELECT state FROM public.qa_chat_state WHERE id=%s AND org_id=%s",
                               (conversation_id, org_id)).fetchone()
        assert row is not None
        return row[0]

    async def update_task_state_from(self, conversation_id, org_id, build, **_kwargs):
        from app.services.conversation_state_service import ConversationStateService
        with self.connect() as conn:
            row = conn.execute("SELECT state FROM public.qa_chat_state WHERE id=%s AND org_id=%s FOR UPDATE",
                               (conversation_id, org_id)).fetchone()
            assert row is not None
            patch_value = build(row[0])
            state = ConversationStateService._merge_task_state(row[0], patch_value) if patch_value else row[0]
            conn.execute("UPDATE public.qa_chat_state SET state=%s WHERE id=%s AND org_id=%s",
                         (Jsonb(state), conversation_id, org_id))
        return state

    async def update_task_state(self, conversation_id, org_id, updates, **kwargs):
        return await self.update_task_state_from(conversation_id, org_id, lambda _: updates, **kwargs)

    async def compare_and_set_pending_status(self, conversation_id, org_id, *, expected_status, updates, **_kwargs):
        accepted = []
        def claim(state):
            if (state.get("pending_task") or {}).get("status") != expected_status:
                return None
            accepted.append(True)
            return updates
        await self.update_task_state_from(conversation_id, org_id, claim)
        return bool(accepted)


@pytest.mark.parametrize("journey", ["ledger", "durable", "cancel_before_verify", "revoked_before_dispatch", "foreign_actor", "voice_readback", "voice_session", "voice_pcm_session", pytest.param(
    "voice_chromium_session", marks=pytest.mark.skipif(os.getenv("GRAVITRE_PCM_CORE_CHROMIUM") != "1",
                                                   reason="isolated browser PCM acceptance only"))])
def test_signed_approved_chat_http_matches_independent_receiver_and_durable_ledger(tmp_path, journey):
    settings = Settings(
        app_env="dev", supabase_url="https://test.supabase.co",
        supabase_anon_key="anon-test", supabase_service_role_key="service-role-test",
        supabase_jwt_secret="jwt-secret-test", write_authority_mode="enforce",
        write_invoke_idempotency_enabled=True,
        private_connector_runtime_enabled=False,
    )
    now = int(time.time())
    token = jwt.encode(
        {"sub": ACTOR, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
         "iat": now, "exp": now + 300},
        settings.supabase_jwt_secret, algorithm="HS256",
    )
    plan = ConnectorActionPlan(
        tool_name="hubspot_contacts_create", invoke_action=ACTION,
        integration="hubspot", kind="write", label="Create contact",
        args={"properties": {"firstname": "Joined QA"}},
        requires_approval=True,
    )
    approved = {
        **ChatConnectorExecutionService.plan_to_dict(plan),
        "_approval_queue_id": "eco001-joined-chat-approval",
        "hitl_action_kind": "write",
    }
    readback_revision = None
    if journey in {"voice_readback", "voice_session", "voice_pcm_session", "voice_chromium_session"}:
        from app.services.approval_action_binding import bind_plan_dict
        old = bind_plan_dict({**approved, "args": {"properties": {"firstname": "Superseded QA"}}})
        approved = bind_plan_dict(approved)
        readback_revision = old["approval_action_id"]
        assert readback_revision != approved["approval_action_id"]
    state = {"pending_task": {
        "type": "connector_action", "status": "awaiting_confirm",
        "params": approved,
    }}
    if journey == "revoked_before_dispatch":
        state["pending_task"]["status"] = "cancelled"
    elif journey == "foreign_actor":
        state["pending_task"]["actor_id"] = "55555555-5555-4555-8555-555555555555"
    store = MagicMock()
    store.get_task_state = AsyncMock(return_value=state)
    store.update_task_state = AsyncMock(return_value=state)
    store.update_task_state_from = AsyncMock(return_value=state)
    db = ScopedDb()
    receiver = IndependentFixture(
        tmp_path / "eco001-joined-chat-provider.sqlite3",
        b"<h1>Independent QA</h1>", capability="eco001-joined-chat-cap",
    )
    migration = (MIGRATIONS / "20261016032018_write_invoke_idempotency.sql").read_text()
    grants = (MIGRATIONS / "20261016032029_write_invoke_idempotency_grants.sql").read_text()
    try:
        from tests.master_qa.canonical_pg_repository import canonical_pg_cluster
        durable = journey != "ledger"
        cluster = canonical_pg_cluster() if durable else pg_cluster(BOOTSTRAP_SQL, migration, grants)
        with cluster as pg:
            pg.psql(AUTH_ROLE_SQL)
            if durable:
                pg.psql(f"INSERT INTO public.organizations VALUES ('{ORG_A}')")
                # Production supports the nonterminal verification state; the
                # older minimal fixture omitted it. Do not relax other states.
                pg.psql("ALTER TABLE public.workflow_runs DROP CONSTRAINT workflow_runs_status_check")
                pg.psql("ALTER TABLE public.workflow_runs ADD CONSTRAINT workflow_runs_status_check CHECK (status IN ('running','completed','failed','cancelled','pending_approval','awaiting_approval','paused','partial_success','flagged_for_review','verification_inconclusive','verifying'))")
                pg.psql(migration); pg.psql(grants)
            # The recovery-context ALTER must run only after the ledger
            # migration; the canonical durable fixture creates it here,
            # whereas the minimal fixture created it at pg_cluster startup.
            pg.psql(CONTEXT_SQL)
            if durable:
                from tests.master_qa.test_canonical_repository_persistence_pg import _core_effect_tables
                _core_effect_tables(pg)
                db = DurableScopedDb(pg)
                store = SqlConversationState(pg, state)
            keys = []
            verification_work = []

            def claim(_client, *, org_id, idempotency_key, **_kw):
                assert org_id == ORG_A
                keys.append(idempotency_key)
                # Use the approved Chat action, not the generic PostgreSQL
                # fixture's hardcoded hubspot.contacts.update. Recovery must
                # reject action mismatches before any provider dispatch.
                with psycopg.connect(host=pg.host, port=pg.port,
                                     dbname="postgres", user="postgres") as conn:
                    conn.execute("SET ROLE service_role")
                    result = conn.execute(
                        "SELECT public.claim_write_invoke_idempotency("
                        "%s::uuid,%s,%s,%s,%s)",
                        (org_id, idempotency_key, ACTION, "joined-chat-approval", 60),
                    ).fetchone()
                row = result[0]
                return WriteClaimResult(
                    outcome=row["outcome"], claim_token=row.get("claim_token"),
                    status=row.get("status"), reason=row.get("reason"),
                    replay=NormalizedResult(success=True, action=ACTION, data={"id": "1"})
                    if row["outcome"] == "replay" else None,
                )

            def finalize(_client, *, org_id, idempotency_key, claim_token, status, **_kw):
                assert org_id == ORG_A and status == "completed"
                with psycopg.connect(host=pg.host, port=pg.port,
                                     dbname="postgres", user="postgres") as conn:
                    conn.execute("SET ROLE service_role")
                    result = conn.execute(
                        "SELECT public.finalize_write_invoke_idempotency("
                        "%s::uuid,%s,%s::uuid,%s,%s)",
                        (org_id, idempotency_key, claim_token, status,
                         Jsonb({"success": True, "action": ACTION,
                                "data": {"id": "1"}})),
                    ).fetchone()
                row = result[0]
                return WriteFinalizeResult(outcome=row["outcome"])

            def bind(_client, **kwargs):
                assert kwargs["connector_id"] == "isolated-qa"
                return bind_recovery_context(pg, **kwargs)

            def provider(_ctx, _params):
                assert db.owner_checks >= db.required_owner_checks
                request = urllib.request.Request(
                    receiver.origin + "/write",
                    data=json.dumps({"cap": "eco001-joined-chat-cap"}).encode(),
                    headers={"Content-Type": "application/json"}, method="POST",
                )
                with urllib.request.urlopen(request, timeout=7) as response:
                    assert response.status == 204
                return NormalizedResult(
                    success=True, action=ACTION, data={"id": "1"},
                )

            async def registry_invoke(*, ctx, invoke_action, args, tool_name, **_kwargs):
                assert invoke_action == ACTION and tool_name == plan.tool_name
                # The production Chat approval handoff must carry the exact
                # tenant-owned connector chosen before the durable claim.
                assert ctx.connector_id == "isolated-qa"
                observed = tool_service.invoke_tool(ctx, invoke_action, args)
                return {
                    "success": observed.success, "connector_id": "isolated-qa",
                    "result": observed.data or {},
                }

            connector = ChatConnectorExecutionService(settings)
            connector._state = store
            registry = get_tool_registry()
            connector._registry = registry
            if not durable:
                connector._claim_write_before_invoke = AsyncMock(return_value=None)
                connector._replay_existing_write_result = AsyncMock(return_value=None)
                connector._finalize_connector_outcome = MagicMock()
            connector._persist_recent_connector_invocation = AsyncMock()
            if not durable:
                connector._persist_canonical_write_outcome = AsyncMock()
            connector._record_outcomes = AsyncMock()
            connector._session_updates_after_execution = MagicMock(return_value={})
            connector._summarize_result = MagicMock(return_value="Created joined QA contact")
            connector._external_url = MagicMock(return_value=None)
            policy = MagicMock()
            policy.can_approve.return_value = True
            policy_service = MagicMock()
            policy_service.resolve.return_value = policy
            proof = MagicMock()
            proof.ok = True
            proof.compiled_parameters = dict(plan.args)
            proof.user_message.return_value = ""

            def read_record(ctx, action, params):
                assert action == "hubspot.contacts.get"
                assert ctx.org_id == ORG_A and ctx.environment_name == "synthetic"
                record_id = params.get("contact_id") or params.get("id")
                request = urllib.request.Request(receiver.origin + "/records/" + str(record_id),
                    headers={"X-QA-Capability": "eco001-joined-chat-cap"})
                with urllib.request.urlopen(request, timeout=7) as response:
                    payload = json.load(response)
                return NormalizedResult(success=True, action=action, data=payload)

            app.dependency_overrides.clear()
            app.dependency_overrides[get_org_context] = lambda: ORG_A
            app.dependency_overrides[get_environment_context] = lambda: "synthetic"
            app.dependency_overrides[get_settings] = lambda: settings
            try:
                with ExitStack() as patch_stack:
                    for context in (
                    patch.object(assistant, "get_supabase_client", return_value=db),
                    patch.object(conversation_state_service, "get_conversation_state_service", return_value=store),
                    patch.object(chat_connector_execution_service, "get_chat_connector_execution_service", return_value=connector),
                    patch("app.workflows.policy.get_user_role", return_value="admin"),
                    patch("app.services.org_membership.list_member_org_ids", return_value=[ORG_A]),
                    patch("app.services.hitl_policy_service.get_hitl_policy_service", return_value=policy_service),
                    patch.object(assistant, "_persist_conversation_turn", return_value=(True, "qa-message")),
                    patch("app.services.response_composer.compose_user_reply",
                          new_callable=AsyncMock, return_value="Created joined QA contact"),
                    patch.object(registry, "execute_invoke_action", side_effect=registry_invoke),
                    patch("app.services.object_resolution.revalidate_bound_targets", return_value=None),
                    patch("app.services.write_preflight.compile_write_for_context", return_value=proof),
                    patch("app.services.write_preflight.enforce_invoke_write_preflight",
                          side_effect=lambda _ctx, _action, params: params),
                    patch.object(tool_service, "_resolve_tool_executor", return_value=provider),
                    patch.object(tool_service, "assert_agent_tool_permission"),
                    patch.object(tool_service, "_write_tool_audit"),
                    patch("app.services.conversation_write_guard.assert_org_write_allowed"),
                    patch("app.services.hipaa_service.enforce_hipaa_for_tool_invoke"),
                    patch("app.services.agent_guardrail_limits.enforce_agent_guardrail_limits"),
                    patch("app.services.capability_availability.is_capability_action", return_value=False),
                    patch("app.capability_ontology.resolver.resolve_capability_invoke_action", return_value=None),
                    patch("app.services.write_invoke_idempotency.claim_write_invoke", side_effect=claim),
                    patch("app.services.write_invoke_idempotency.finalize_write_invoke", side_effect=finalize),
                    patch("app.services.write_invoke_idempotency.bind_write_recovery_context", side_effect=bind),
                    patch("app.connectors.repository.get_connector_by_type",
                          return_value={"id": "isolated-qa", "vendor": "hubspot", "org_id": ORG_A}),
                    ):
                        patch_stack.enter_context(context)
                    if durable:
                        for context in (
                            patch("app.services.write_success_verification._dispatch_background",
                                  side_effect=lambda work, _name: verification_work.append(work)),
                            patch("app.services.sealed_read_execution.invoke_compiled_read", side_effect=read_record),
                            patch("app.workflows.audit._get_org_pii_mode", return_value="standard"),
                            patch("app.workflows.audit._schedule_siem_dispatch"),
                            patch("app.services.notification_preference_service.channel_enabled", return_value=False),
                        ):
                            patch_stack.enter_context(context)
                    # Middleware imports its own settings/client/membership aliases.
                    # Route only that client to the disposable SQL fixture; keep
                    # the real JWT, membership selection, entitlement and cache.
                    from app.middleware import billing_gate
                    from tests.e2e.joined_billing_gate import ScopedBillingClient
                    billing = ScopedBillingClient(pg, ACTOR, ORG_A)
                    patch_stack.enter_context(patch.object(billing_gate, "get_settings", return_value=settings))
                    patch_stack.enter_context(patch.object(billing_gate, "get_supabase_client", return_value=billing))
                    billing_gate.forget_user(ACTOR)
                    patch_stack.callback(billing_gate.forget_user, ACTOR)
                    http = TestClient(app)
                    def confirm():
                        # Every request must revalidate ownership before provider
                        # dispatch. Core channels may perform additional lookups;
                        # their count is not an authorization contract.
                        db.required_owner_checks = db.owner_checks + 1
                        response = http.post(f"/api/assistant/conversation/{CONVERSATION}/execute",
                            json={"confirm": True}, headers={"Authorization": f"Bearer {token}"})
                        assert db.owner_checks >= db.required_owner_checks
                        return response
                    if journey in {"voice_pcm_session", "voice_chromium_session"}:
                        # Prove the stable test client did not merely turn a
                        # network error into the middleware's permissive path.
                        billing.set_billing_status("cancelled")
                        blocked = http.post(f"/api/assistant/conversation/{CONVERSATION}/execute",
                            json={"confirm": True}, headers={"Authorization": f"Bearer {token}"})
                        assert blocked.status_code == 402 and blocked.json()["error"] == "plan_required"
                        assert receiver.writes == 0 and not keys
                        assert billing.reads == ["organization_members", "org_billing", "organizations"]
                        billing.set_billing_status("active")
                        billing_gate.forget_user(ACTOR)
                        billing.reads.clear()
                    if journey == "voice_readback":
                        from app.services.approval_expectation import bind_expected_approval
                        from app.services.spoken_write_approval import classify_spoken_write_approval

                        # Exercise the production Voice read-back binding at the
                        # Core boundary, not a browser or acoustic simulation.
                        for readback in ("", readback_revision):
                            with bind_expected_approval(readback):
                                spoken = classify_spoken_write_approval("yes", task_state=state)
                                assert not spoken.invoke_allowed
                                refused = confirm()
                            assert refused.status_code == 200, refused.text
                            assert refused.json()["success"] is False, refused.json()
                            assert receiver.writes == 0 and keys == [] and verification_work == []
                            for table in ("workflow_runs", "runs", "write_invoke_idempotency", "domain_event_outbox"):
                                assert pg.value(f"SELECT count(*) FROM public.{table}") == "0"

                        with bind_expected_approval(approved["approval_action_id"]):
                            held = classify_spoken_write_approval("Yes, wait. Hold on.", task_state=state)
                            assert held.decision == "hold_commit" and not held.invoke_allowed
                            assert receiver.writes == 0
                            spoken = classify_spoken_write_approval("yes", task_state=state)
                            assert spoken.invoke_allowed
                            responses = [confirm()]
                    elif journey == "voice_session":
                        from copy import deepcopy
                        from app.operators.stream_events import AssistantStreamComplete
                        from app.services.approval_expectation import expected_approval
                        from tests.services.pipecat_voice import test_interrupt_intents as voice

                        # The real Voice turn processor produces the revision
                        # context. Test transport substitutes for speech-to-text;
                        # the HTTP authority, durable write and readback stay real.
                        prior_state = deepcopy(state)
                        prior_state["pending_task"]["params"] = old
                        current_readback = [prior_state]
                        responses = []

                        async def invoke_from_turn(**_kwargs):
                            bound = expected_approval()
                            assert bound is not None
                            assert bound.approval_action_id == approved["approval_action_id"]
                            responses.append(confirm())
                            yield AssistantStreamComplete(
                                full_content="Submitted for verification.",
                                tool_results=[], react_result=None, model="test",
                            )

                        with patch.multiple(voice, ORG=ORG_A, USER=ACTOR, CONV=CONVERSATION), patch(
                            "app.services.pipecat_voice.cognitive_llm.load_revision_task_state",
                            new=AsyncMock(side_effect=lambda *_a, **_kw: current_readback[0]),
                        ), patch(
                            "app.services.pipecat_voice.cognitive_llm.confirmation_hold_seconds", return_value=0.0,
                        ), patch(
                            "app.services.pipecat_voice.voice_latency_metrics._write",
                        ):
                            spoken = voice._Harness(True, conversation_id=CONVERSATION)
                            spoken._stream = invoke_from_turn

                            async def replay_dialogue():
                                await spoken.turn("yes")
                                assert spoken.session.approval_read_back_id == readback_revision
                                assert not responses and receiver.writes == 0
                                current_readback[0] = state
                                await spoken.turn("yes", "yes")
                                assert spoken.session.approval_read_back_id == approved["approval_action_id"]
                                assert not responses and receiver.writes == 0
                                await spoken.turn("yes", "yes", "yes")

                            spoken.run(replay_dialogue)
                        assert len(responses) == 1
                    elif journey in {"voice_pcm_session", "voice_chromium_session"}:
                        from tests.e2e.pcm_governed_core_socket import exercise_pcm_socket

                        prior_state = {"pending_task": {**state["pending_task"], "params": old}}
                        responses = exercise_pcm_socket(
                            settings=settings, org=ORG_A, actor=ACTOR, conversation=CONVERSATION,
                            old_state=prior_state, current_state=state,
                            approved_revision=approved["approval_action_id"], invoke_core=confirm,
                            write_count=lambda: receiver.writes, browser=journey == "voice_chromium_session",
                        )
                        assert billing.reads == ["organization_members", "org_billing", "organizations"]
                    else:
                        responses = [confirm()]
                    if journey in {"revoked_before_dispatch", "foreign_actor"}:
                        responses.append(confirm())
                        assert all(response.status_code == 200 for response in responses)
                        assert all(response.json()["success"] is False for response in responses)
                        assert receiver.writes == 0
                        assert keys == []
                        for table in ("workflow_runs", "runs", "write_invoke_idempotency", "domain_event_outbox",
                                      "audit_logs", "audit_events", "notifications", "intelligence_outcome_events"):
                            assert pg.value(f"SELECT count(*) FROM public.{table}") == "0"
                        return
                    if durable:
                        assert responses[0].status_code == 200, responses[0].text
                        assert receiver.writes == 1
                        assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"
                        assert pg.value("SELECT status FROM public.workflow_runs") == "verifying"
                        assert pg.value("SELECT status FROM public.runs") == "running"
                        assert pg.value("SELECT count(*) FROM public.domain_event_outbox") == "0"
                        assert len(verification_work) == 1
                        run_id = pg.value("SELECT id FROM public.workflow_runs")
                        if journey in {"voice_session", "voice_pcm_session", "voice_chromium_session"}:
                            from app.routers import business_outcomes

                            patch_stack.enter_context(patch.object(business_outcomes, "get_supabase_client", return_value=db))
                            outcome_url = f"/api/business-outcomes/{run_id}"
                            headers = {"Authorization": f"Bearer {token}"}
                            before = http.get(outcome_url, headers=headers)
                            assert before.status_code == 200, before.text
                            waiting_dto = before.json()["businessOutcome"]
                            assert waiting_dto["id"] == run_id and waiting_dto["status"] != "completed"
                            assert (waiting_dto["sections"].get("verification") or {}).get("verified") is not True
                        if journey == "cancel_before_verify":
                            from app.services.execution_outcome import finalize_execution_outcome
                            finalize_execution_outcome(db, org_id=ORG_A, run_id=run_id,
                                status="cancelled", source="api", actor_id=ACTOR)
                        # Execute the real scheduled verifier body, retaining the
                        # real entity GET adapter and canonical finalizer.
                        verification_work.pop()()
                        expected = "cancelled" if journey == "cancel_before_verify" else "completed"
                        assert pg.value("SELECT status FROM public.workflow_runs") == expected
                        assert pg.value("SELECT status FROM public.runs") == expected
                        assert pg.value("SELECT count(*) FROM public.domain_event_outbox") == "1"
                        assert pg.value("SELECT parameters->>'outcome_finalized' FROM public.workflow_runs") == "true"
                        for table in ("audit_logs", "audit_events", "notifications", "intelligence_outcome_events"):
                            assert pg.value(f"SELECT count(*) FROM public.{table}") == "1"
                        assert pg.value("SELECT count(*) FROM public.workflow_steps") == "1"
                        assert pg.value("SELECT count(*) FROM public.run_steps") == "1"
                        assert pg.value("SELECT jsonb_array_length(state->'execution_observations') FROM public.qa_chat_state") == "1"
                        if journey in {"durable", "voice_readback", "voice_session", "voice_pcm_session", "voice_chromium_session"}:
                            assert pg.value("SELECT parameters->'verification'->>'verified' FROM public.workflow_runs") == "true"
                            assert pg.value("SELECT state->'pending_task'->>'lifecycle' FROM public.qa_chat_state") == "COMPLETED"
                        if journey in {"voice_session", "voice_pcm_session", "voice_chromium_session"}:
                            after = http.get(outcome_url, headers=headers)
                            assert after.status_code == 200, after.text
                            done_dto = after.json()["businessOutcome"]
                            assert done_dto["id"] == waiting_dto["id"] == run_id
                            assert done_dto["status"] == "completed"
                            assert done_dto["sections"]["verification"]["verified"] is True, done_dto["sections"]["verification"]
                            try:
                                app.dependency_overrides[get_environment_context] = lambda: "different-environment"
                                assert http.get(outcome_url, headers=headers).status_code == 404
                            finally:
                                app.dependency_overrides[get_environment_context] = lambda: "synthetic"
                        assert pg.value("SELECT environment FROM public.workflow_runs") == "synthetic"
                        # Consume the event actually emitted by the HTTP-origin
                        # run's terminal transaction, not a separately seeded event.
                        from app.services import domain_events as events
                        from tests.db.test_domain_event_outbox_pg import _PsqlRpcClient
                        pg.psql("CREATE TABLE public.qa_chat_consumer_effect (event_id bigint PRIMARY KEY)")
                        saved_handlers = {key: list(value) for key, value in events._handlers.items()}
                        events.reset_domain_event_handlers_for_tests()
                        def consume(_client, event):
                            pg.psql(f"INSERT INTO public.qa_chat_consumer_effect VALUES ({int(event['id'])})")
                        events.register_domain_event_handler(events.EVENT_EXECUTION_OUTCOME_FINALIZED,
                                                             "joined-chat-sql-consumer", consume)
                        try:
                            relay = events.DomainEventRelay(_PsqlRpcClient(pg), worker_id="joined-chat-relay")
                            assert relay.run_once().delivered == 1
                            assert relay.run_once().claimed == 0
                        finally:
                            events.reset_domain_event_handlers_for_tests()
                            events._handlers.update(saved_handlers)
                        assert pg.value("SELECT count(*) FROM public.qa_chat_consumer_effect") == "1"
                        assert pg.value("SELECT status FROM public.domain_event_outbox") == "delivered"
                        if journey in {"voice_session", "voice_pcm_session", "voice_chromium_session"}:
                            from app.services.nexus_verified_receipt_evidence import admit_verified_receipt_evidence
                            from app.services.core_governed_decision_repository import DecisionScope

                            # Front may show this verified write, but the unchanged
                            # Nexus gate must not treat it as a learned business
                            # outcome merely because it has the same run/receipt.
                            pg.psql("""CREATE TABLE public.environments (
                                id uuid PRIMARY KEY, org_id uuid NOT NULL REFERENCES public.organizations(id),
                                name text NOT NULL, is_active boolean NOT NULL DEFAULT true,
                                UNIQUE(org_id,name)
                            )""")
                            env_id = "81c7ae19-ec1b-4a7f-b4d5-857bd2fd1cc4"
                            pg.psql(f"INSERT INTO public.environments VALUES ('{env_id}','{ORG_A}','synthetic',true)")
                            for migration_name in (
                                "20261128150000_run_write_dispatch_commit.sql",
                                "20261203003051_core_governed_decision_link.sql",
                                "20261203005517_nexus_durable_core_handoff.sql",
                                "20261203015033_nexus_verified_receipt_evidence.sql",
                            ):
                                pg.psql((MIGRATIONS / migration_name).read_text())
                            receipt_id = pg.value("SELECT id::text FROM public.write_invoke_idempotency "
                                                  "WHERE status='completed'")
                            outcome_id = pg.value("SELECT id::text FROM public.intelligence_outcome_events")
                            assert receipt_id and outcome_id
                            assert pg.value("SELECT count(*) FROM public.core_governed_decision_links") == "0"
                            scope = DecisionScope(ORG_A, "synthetic", "model-selector", "v2",
                                                  "sales:objective_review", "llm:standard")
                            with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
                                with cx.transaction(force_rollback=True):
                                    cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")

                                    class AdmissionSql:
                                        def rpc(self, name, values):
                                            assert name == "admit_nexus_verified_receipt_evidence"
                                            return SimpleNamespace(execute=lambda: SimpleNamespace(data=cx.execute(
                                                "SELECT public.admit_nexus_verified_receipt_evidence(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                                                tuple(values[k] for k in (
                                                    "p_org_id", "p_environment_id", "p_environment", "p_consumer",
                                                    "p_policy_version", "p_segment_key", "p_selected_key",
                                                    "p_receipt_id", "p_measured_id",
                                                )),
                                            ).fetchone()[0]))

                                    assert admit_verified_receipt_evidence(
                                        AdmissionSql(), scope, environment_id=env_id,
                                        receipt_id=receipt_id, measured_id=outcome_id,
                                    ) == "rejected"
                                    assert cx.execute("SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence").fetchone()[0] == 0
                            from pathlib import Path

                            evidence_path = os.environ.get("GRAVITRE_VOICE_FRONT_EVIDENCE")
                            if evidence_path:
                                # These are the two authenticated HTTP responses
                                # from the same completed synthetic Core run, not
                                # hand-authored examples or a second run.
                                Path(evidence_path).write_text(json.dumps({
                                    "sourceSha": os.environ["GRAVITRE_VOICE_FRONT_SOURCE_SHA"],
                                    "providerMode": "synthetic",
                                    "nexusAdmission": "rejected_no_governed_measurement",
                                    "voiceIngress": ({"voice_pcm_session": "pcm_websocket",
                                                      "voice_chromium_session": "chromium_pcm"}.get(journey, "scripted_text")),
                                    "pending": waiting_dto,
                                    "completed": done_dto,
                                }) + "\n", encoding="utf-8")
                    responses.append(confirm())
                    if durable:
                        assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"
                        assert pg.value("SELECT count(*) FROM public.domain_event_outbox") == "1"
                        assert pg.value("SELECT status FROM public.workflow_runs") == expected
                assert all(r.status_code == 200 for r in responses), [
                    (r.status_code, r.text) for r in responses
                ]
                assert all(r.json()["success"] for r in responses)
                assert all(r.json()["history_persisted"] for r in responses)
                assert keys and len(keys) == (1 if durable else 2)
                if not durable:
                    assert keys[0] == keys[1]
                assert receiver.pid != __import__("os").getpid()
                assert receiver.writes == 1, "Duplicate Chat confirmation reached provider"
                assert pg.value(
                    "SELECT status FROM public.write_invoke_idempotency "
                    f"WHERE org_id='{ORG_A}' AND idempotency_key='{keys[0]}'"
                ) == "completed", "Provider effect has no matching durable completed ledger"
                assert pg.value(
                    "SELECT count(*) FROM public.write_invoke_idempotency "
                    f"WHERE org_id='{ORG_A}' AND idempotency_key='{keys[0]}'"
                ) == "1"
                policy.can_approve.assert_called()
            finally:
                app.dependency_overrides.clear()
    finally:
        receiver.close()
