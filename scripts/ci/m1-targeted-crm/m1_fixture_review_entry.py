"""Harness only: bind the product's signed-in pending-step dependency."""
import asyncio
import json
import os
from types import SimpleNamespace
from contextvars import ContextVar
from urllib.parse import urlsplit

from fixture_nexus_attestor_transport import load_fixture_attestor
from app.services.nexus_goal_policy_entry_candidate import PendingReviewRoute, compose_goal_review

async def _no_learned_review(*_a):
    raise AssertionError("the cold-start fixture must not invoke adaptive model selection")


def install_fixture_review_entry(api, config, base, org_id, environment_id):
    import psycopg
    from supabase import create_client
    from app.config import get_settings
    from app.connectors.action_catalog.tool_aliases import resolve_registry_action
    from app.outcome_packs.registry import play_asset
    from app.services.catalog_write_authority import invoke_action_requires_write_approval
    from app.services.decision_intelligence_service import ScopedRecommendationOption, _ScopedRecommendationAnswer
    from app.services.model_router import TaskType, get_model_router
    from app.services.objective_capability_composer import execution_requests, load_objective, org_context
    from app.services.objective_execution_scope import active_environment_id
    from app.services.objective_qualification_scope import allows_verified_reuse
    from app.services.providers.provider_tool_router import resolve_provider_for_model
    from app.services.tool_service import list_registered_actions

    if os.environ.get("S2_STAND_IN_MODEL")!="1":
        raise RuntimeError("only the registered loopback fixture model is allowed")
    local_url=urlsplit(os.environ.get("OPENAI_BASE_URL",""))
    if local_url.scheme!="http" or local_url.hostname!="127.0.0.1" or not local_url.port:
        raise RuntimeError("fixture model is not loopback")
    attestor=load_fixture_attestor(os.environ["MSP_LOCAL_CONFIG"],supabase_url=base,
        branch=os.environ.get("M1_TEST_REF"),runner=os.environ.get("M1_TEST_RUNNER"),connect=psycopg.connect)
    client=create_client(base,config["SERVICE_ROLE_KEY"])
    settings=get_settings()
    router=get_model_router()

    def eligible(target):
        return (target.org_id,target.environment_id,target.environment)==(org_id,environment_id,"staging") and (
            allows_verified_reuse(client,target.org_id,target.environment,settings,
                                  active_environment=active_environment_id))

    trace = {}
    real_attestor = attestor

    class TracedAttestor:
        def rpc(self, name, args):
            run = args.get("p_run") if isinstance(args,dict) else None
            if run not in trace:
                raise ValueError("attestor lacks scoped trace")
            state = trace[run]
            state["attestation_requested"] = True
            def execute():
                try:
                    result = real_attestor.rpc(name,args).execute()
                except Exception:
                    state["attestation_error"] = True
                    raise
                # FixtureAttestor returns only after leaving the transaction.
                state["attestation_committed"] = result.data is True
                return result
            return SimpleNamespace(execute=execute)

    attestor = TracedAttestor()

    async def route(target):
        state = trace[target.run_id]
        state["review_invoked"] = True
        if not await asyncio.to_thread(eligible,target):
            return None
        model=router._resolve_model(TaskType.DECISION_REASONING)
        approved_provider=resolve_provider_for_model(model)
        if approved_provider!="openai":
            return None  # fixture only provides the explicitly configured loopback adapter
        state["route_resolved"] = True
        return PendingReviewRoute(org_id,"staging",environment_id,model,approved_provider,model)

    def owned_inputs(target):
        if not eligible(target):
            return None
        goal=load_objective(client,target.org_id,target.objective_id)
        plan=(goal or {}).get("plan") or {}
        if plan.get("id")!=target.plan_revision:
            return None
        installs=org_context(client,target.org_id,environment_name=target.environment)["playInstallations"]
        rows=execution_requests(plan.get("proposed_steps") or [],installs,target.objective_id)
        runnable={r["playKey"] for r in rows if r.get("state")=="runnable"}
        pending=client.table("workflow_runs").select("parameters").eq("org_id",target.org_id).eq(
            "id",target.run_id).eq("environment_id",target.environment_id).limit(2).execute().data or []
        if len(pending)!=1:
            return None
        play=(pending[0].get("parameters") or {}).get("play") or {}
        if play.get("objective_id")!=target.objective_id or play.get("run_id")!=target.play_run_id:
            return None
        asset_actions=set(list_registered_actions())
        def declared(key):
            asset=play_asset(key)
            return [] if asset is None else asset.write_actions
        return dict(saved_goal=goal,selected_play=play.get("key"),runnable_keys=runnable,
          play_writes=declared,option_type=ScopedRecommendationOption,
          canonical_action=lambda key:resolve_registry_action(key,asset_actions),
          is_governed_write=invoke_action_requires_write_approval)

    async def load(target):
        result = await asyncio.to_thread(owned_inputs,target)
        trace[target.run_id]["scoped_inputs_loaded"] = isinstance(result,dict)
        return result

    async def complete(org,model,options):
        if len(options)!=1: return None
        return await router.complete(TaskType.DECISION_REASONING,json.dumps([
           {"recommendation_id":o.recommendation_id,"evidence":o.evidence_summary} for o in options]),
           system_prompt="Confirm the identity of the one eligible advisory option.",
           response_format=_ScopedRecommendationAnswer,org_id=org,model_override=model,use_cache=False,max_tokens=96)

    current_run = ContextVar("fixture_review_run")
    async def traced_complete(org,model,options):
        state = trace[current_run.get()]
        state["shortlist_reached_model"] = True
        state["single_option"] = len(options)==1
        try:
            result = await complete(org,model,options)
        except Exception:
            state["model_error"] = True
            raise
        state["moderated_response"] = bool(
            getattr(result,"model_call_id",None) and isinstance(getattr(result,"parsed",None),dict))
        return result

    reviewer=compose_goal_review(resolve_route=route,load_shortlist_inputs=load,
        learned_review=_no_learned_review,complete_advisory=traced_complete,attestor=attestor)

    async def review(target):
        trace.setdefault(target.run_id,{})
        token=current_run.set(target.run_id)
        try:
            return await reviewer(target)
        finally:
            current_run.reset(token)

    api.state.goal_recommendation_reviewer=review
    return trace
