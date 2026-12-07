"""Actual router/selector/application reader against disposable PostgreSQL."""
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import psycopg
import pytest

from app.config import Settings
from app.services.intelligence_router import IntelligenceRouter
from app.services.model_selector import ModelSelector
from app.services.nexus_scoped_llm_reader import (
    LLMReadScope, capture_scoped_llm_control, choose_scoped_llm, read_scoped_llm_choice,
)
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_domain_event_outbox_pg import BOOTSTRAP_SQL, ORG
from tests.db.write_recovery_context_fixture import AUTH_ROLE_SQL

pytestmark = requires_pg
OTHER = "77777777-7777-4777-8777-777777777777"
SANDBOX = "55555555-5555-4555-8555-555555555555"
OTHER_ENV = "66666666-6666-4666-8666-666666666666"
OTHER_ORG_ENV = "88888888-8888-4888-8888-888888888888"
SEGMENT = "sales:objective_review"
TASK = {"department": "sales", "intent": "objective_review", "risk_level": "low"}


@pytest.fixture
def scoped_pg():
    # Exact production environment columns/constraints used by the reader;
    # omit unrelated RAG tables/policies in the disposable cluster.
    with pg_cluster(BOOTSTRAP_SQL, AUTH_ROLE_SQL, """
        CREATE TABLE public.environments (
            id uuid PRIMARY KEY, org_id uuid NOT NULL REFERENCES public.organizations(id),
            name text NOT NULL, is_active boolean NOT NULL DEFAULT true, UNIQUE(org_id,name)
        );
        """, (MIGRATIONS / "20261203003900_nexus_exact_scope_state_reader.sql").read_text()) as pg:
        pg.psql(f"""
            INSERT INTO public.organizations VALUES ('{OTHER}');
            INSERT INTO public.environments VALUES
              ('{SANDBOX}','{ORG}','sandbox',true),
              ('{OTHER_ENV}','{ORG}','other',true),
              ('{OTHER_ORG_ENV}','{OTHER}','sandbox',true);
            INSERT INTO public.nexus_scoped_llm_state VALUES
              ('{SANDBOX}','model-selector','v2','{SEGMENT}','llm:standard',5,0,1,now()+interval '1 hour'),
              ('{SANDBOX}','model-selector','v2','{SEGMENT}','llm:fast',5,0,1.05,now()+interval '1 hour'),
              ('{OTHER_ENV}','model-selector','v2','{SEGMENT}','llm:standard',5,0,1,now()+interval '1 hour'),
              ('{OTHER_ENV}','model-selector','v2','{SEGMENT}','llm:reasoning',5,0,2,now()+interval '1 hour'),
              ('{OTHER_ORG_ENV}','model-selector','v2','{SEGMENT}','llm:reasoning',5,0,2,now()+interval '1 hour');
        """)
        yield pg


class PgTransport:
    """Replace PostgREST transport, not the SQL scope predicate or ranking."""

    def __init__(self, pg):
        self.pg, self.calls = pg, []

    def rpc(self, name, params):
        keys = {
            "read_nexus_scoped_llm_state": (
                "p_org_id", "p_environment_id", "p_environment", "p_consumer", "p_policy_version", "p_segment_key",
            ),
            "capture_nexus_scoped_llm_control": ("p_org_id", "p_environment_id", "p_policy_version", "p_segment_key"),
        }[name]
        self.calls.append(params)

        def execute():
            with psycopg.connect(host=self.pg.host, port=self.pg.port, dbname="postgres", user="postgres") as cx:
                with cx.cursor() as cur:
                    cur.execute("SET LOCAL ROLE service_role")
                    cur.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
                    placeholders = ",".join("%s" for _ in keys)
                    cur.execute(f"SELECT public.{name}({placeholders})", tuple(params[k] for k in keys))
                    return SimpleNamespace(data=cur.fetchone()[0])

        return SimpleNamespace(execute=execute)


@pytest.mark.asyncio
async def test_planner_uses_only_exact_scoped_state(scoped_pg, monkeypatch):
    settings = Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
                        domain_adaptive_learning_enabled=False)
    transport = PgTransport(scoped_pg)
    monkeypatch.setattr("app.services.model_selector.get_supabase_client", lambda _: transport)
    monkeypatch.setattr("app.services.intelligence_overview_policy.load_overview_policy", lambda *_: {})
    legacy_calls = []

    def forbidden(*args, **kwargs):
        legacy_calls.append(args)
        raise AssertionError("no legacy input in scoped selection")

    monkeypatch.setattr("app.services.model_selector.get_strategy_performance_ledger", forbidden)
    monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service", forbidden)
    monkeypatch.setattr("app.services.meta_learning_service.get_meta_learning_service", forbidden)
    selector = ModelSelector(settings)
    router = IntelligenceRouter.__new__(IntelligenceRouter)
    router.settings, router._model_selector = settings, selector
    scope = LLMReadScope(SANDBOX, "sandbox", "v2")

    async def later(s=scope, org=ORG, task=TASK):
        choice, _ = await router._select_model_and_overview(org, task, scoped_llm=s)
        return choice["llm_tier"]

    # Low-sensitivity fallback already resolves the low-cost model. A fast
    # label on that same model is not a distinct governed choice.
    assert await later() == "standard"
    unchanged, no_decision = await selector.select_scoped_llm_with_decision(ORG, TASK, scope)
    assert no_decision is None
    assert unchanged["llm_model"] == selector._router.resolve_scoped_llm_tier("fast")
    scoped_pg.psql(f"""
        INSERT INTO public.nexus_scoped_llm_state VALUES
          ('{SANDBOX}','model-selector','v2','{SEGMENT}','llm:reasoning',5,0,2,now()+interval '1 hour');
    """)
    assert await later() == "reasoning"
    different, decision = await selector.select_scoped_llm_with_decision(ORG, TASK, scope)
    assert decision is not None and decision.scope.selected_key == "llm:reasoning"
    assert different["llm_model"] == selector._router.resolve_scoped_llm_tier("reasoning")
    assert different["llm_model"] != unchanged["llm_model"]
    assert transport.calls[-1] == {
        "p_org_id": ORG, "p_environment_id": SANDBOX, "p_environment": "sandbox",
        "p_consumer": "model-selector", "p_policy_version": "v2", "p_segment_key": SEGMENT,
    }
    assert await later(replace(scope, environment="Sandbox")) == "standard"
    assert await later(replace(scope, environment="sandbox ")) == "standard"
    assert await later(replace(scope, environment="other")) == "standard"
    assert await later(replace(scope, environment_id=OTHER_ENV)) == "standard"
    assert await later(replace(scope, environment="other", environment_id=OTHER_ENV)) == "reasoning"
    assert await later(replace(scope, environment_id=OTHER_ORG_ENV)) == "standard"
    assert await later(org=OTHER) == "standard"
    assert await later(replace(scope, policy_version="v1")) == "standard"
    assert await later(task={**TASK, "department": "service"}) == "standard"
    checked = len(transport.calls)
    assert await later(task={**TASK, "intent": "objective_suggestions"}) == "standard"
    assert await later(task={**TASK, "risk_level": "high"}) == "standard"
    assert len(transport.calls) == checked  # Ineligible work never opens the state reader.
    scoped_pg.psql(f"UPDATE public.environments SET is_active=false WHERE id='{SANDBOX}';")
    assert await later() == "standard"
    scoped_pg.psql(f"UPDATE public.environments SET is_active=true WHERE id='{SANDBOX}';"
                   f"UPDATE public.nexus_scoped_llm_state SET valid_until=now()-interval '1 hour' "
                   f"WHERE environment_id='{SANDBOX}' AND strategy_key IN ('llm:fast','llm:reasoning');")
    assert await later() == "standard"
    assert scoped_pg.value(
        "SELECT has_function_privilege('authenticated',"
        "'public.read_nexus_scoped_llm_state(uuid,uuid,text,text,text,text)','EXECUTE')::text"
    ) == "false"
    assert scoped_pg.value(
        "SELECT has_table_privilege('service_role','public.nexus_scoped_llm_state','INSERT')::text"
    ) == "false"
    monkeypatch.setattr(transport, "rpc", forbidden)
    assert await later() == "standard"  # Outage never falls back to broad storage.
    assert len(legacy_calls) == 1  # Only the intentionally failed exact RPC.


@pytest.mark.asyncio
async def test_control_capture_has_database_time_and_does_not_reread_later_state(scoped_pg):
    pg = scoped_pg
    pg.psql((MIGRATIONS / "20261206203800_capture_nexus_scoped_control.sql").read_text())
    pg.psql(f"UPDATE public.environments SET name='synthetic' WHERE id='{SANDBOX}';")
    reader = PgTransport(pg)
    scope = LLMReadScope(SANDBOX, "synthetic", "v2")
    kwargs = {"org_id": ORG, "segment_key": SEGMENT}
    frozen = await capture_scoped_llm_control(reader, scope, **kwargs)
    assert frozen is not None and frozen.captured_at.utcoffset() is not None
    assert frozen.eligible(ORG, scope, SEGMENT, frozen.captured_at)
    assert not frozen.eligible(ORG, scope, SEGMENT, frozen.captured_at - timedelta(microseconds=1))
    assert choose_scoped_llm(frozen.as_rows(), "llm:standard") == "llm:fast"
    sealed = frozen.fingerprint()
    pg.psql(f"""INSERT INTO public.nexus_scoped_llm_state VALUES
              ('{SANDBOX}','model-selector','v2','{SEGMENT}','llm:reasoning',30,0,2,now()+interval '1 hour');""")
    assert await read_scoped_llm_choice(reader, scope, **kwargs, default_key="llm:standard") == "llm:reasoning"
    updated = await capture_scoped_llm_control(reader, scope, **kwargs)
    assert updated is not None and updated.captured_at > frozen.captured_at and updated.fingerprint() != sealed
    assert choose_scoped_llm(frozen.as_rows(), "llm:standard") == "llm:fast"
    assert not updated.eligible(ORG, scope, SEGMENT, frozen.captured_at)
    assert await capture_scoped_llm_control(reader, scope, org_id=OTHER, segment_key=SEGMENT) is None
    assert await capture_scoped_llm_control(reader, replace(scope, environment_id=OTHER_ENV), **kwargs) is None
    pg.psql(f"UPDATE public.environments SET is_active=false WHERE id='{SANDBOX}';")
    assert await capture_scoped_llm_control(reader, scope, **kwargs) is None
    assert pg.value(
        "SELECT has_function_privilege('authenticated',"
        "'public.capture_nexus_scoped_llm_control(uuid,uuid,text,text)','EXECUTE')::text"
    ) == "false"
