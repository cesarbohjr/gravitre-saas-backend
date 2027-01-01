"""BE-00: FastAPI application skeleton. Auth baseline, health, CORS, logging."""
import asyncio
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import SettingsNotConfiguredError
from app.core.errors import (
    http_exception_handler,
    ingestion_held_handler,
    settings_not_configured_handler,
    storage_quota_exceeded_handler,
    durable_source_copy_not_approved_handler,
    validation_exception_handler,
)
from app.core.logging import get_logger, request_id_ctx
from app.core.pages_only import ChangeRefused, PagesOnlyMiddleware, change_refused_handler, pages_only
from app.services.ingestion_interlock import IngestionHeldError
from app.services.source_copy_policy import DurableSourceCopyNotApprovedError
from app.services.storage_meter import StorageQuotaExceededError
from app.operator_module import router as operator_router
from app.operators import router as operators_router
from app.routers import (
    agent_memories,
    entity_observations,
    recommendation_feed,
    agent_improvements,
    agent_knowledge_assignments,
    knowledge_fabric,
    agent_tool_permissions,
    agent_identity,
    admin_intelligence,
    admin_chat,
    cognitive_turns,
    cognitive_metrics,
    cognitive_simulation,
    activity,
    mcp_admin,
    ai_system,
    agent_collaboration,
    agent_council,
    agent_interrupts,
    agent_jobs,
    agent_swarm,
    department_subagents,
    watcher_agents,
    assistant,
    auth,
    audit,
    billing,
    billing_sync,
    business_outcomes,
    connector_oauth,
    managed_connector_auth,
    connectors,
    capabilities,
    connected_files,
    marketplace,
    conversations,
    meson,
    decisions,
    departments,
    department_pipelines,
    entitlements,
    extension,
    feedback_mode,
    metrics,
    business_metrics,
    reporting_honesty,
    memory_promotion,
    notifications,
    onboarding,
    optimization,
    optimization_suggestions,
    goals,
    goal_play_selection,
    health,
    held_events,
    org,
    lite,
    ml_models,
    llm_models,
    ml_admin,
    ai_architecture_admin,
    intelligence_engine,
    intelligence_reports,
    intelligence_findings,
    intelligence_packs_plumbing,
    intelligence_visibility,
    intelligence_overview,
    rag,
    rag_enhanced,
    rag_admin,
    scim,
    schedules,
    search,
    sso,
    training,
    voice,
    pipecat_voice,
    workflows,
    sources,
    environments,
    enterprise,
    federation,
    settings,
    storage_settings,
    slack_commands,
    verticals_healthcare,
    verticals_legal,
    verticals_real_estate,
    platform,
    platform_cs_internal,
    plays,
    ops_internal,
    work_objects,
)
from app.routers import (
    hubspot_triggers,
    knowledge_sync,
    workflow_schedules_internal,
    confluence_sync,
    notion_sync,
    google_analytics,
    google_search_console,
    google_ads,
    pagerduty_triggers,
    salesforce_triggers,
    segment_triggers,
    workday_sync,
    voice_gateway,
)
from app.routers.webhooks import (
    freshservice_inbound,
    hubspot_inbound,
    pagerduty_inbound,
    salesforce_inbound,
    segment_inbound,
)
from app.routers import freshservice_triggers, run_cost
from app.routers import settings_api_keys, settings_security
from app.routers import companion_auth
from app.routers.webhooks import stripe as stripe_webhooks
from app.samples.stripe_connect_v2.router import router as stripe_connect_sample_router
from app.routers.webhooks import workflow_triggers

print("Gravitre backend booting...")
logger = get_logger(__name__)


def _import_pipecat_stack() -> bool:
    """Synchronous pipecat import warmup — module-level so it is directly
    unit-testable (see test_main_pipecat_warmup.py) without needing a running
    event loop or the full FastAPI lifespan. Returns True iff pipecat (and this
    app's own pipeline module) imported cleanly; never raises.

    No-reply/no-audio regression fix (2026-09-06). Root cause, confirmed live:
    `pipecat`'s own import (triggered lazily by `_pipecat_import_available()`
    inside `GET /api/voice/status`, or by the WS handler's own
    `from pipecat.pipeline.runner import PipelineRunner`) is expensive on a
    cold worker — a real production trace showed a user's first
    `GET /api/voice/status` after a fresh deploy took **12,880ms** (warm
    calls: ~300ms). The browser's `getVoiceStatus()` has an 8s client timeout
    (`apiFetch(..., { timeoutMs: 8_000 })`); a timeout there makes
    `shouldUsePipecatVoice()` receive a null status and silently fall back,
    for the rest of that session, to the legacy HTTP `<audio>`-element duplex
    path — which is exactly the path that then surfaced as "no reply / audio"
    plus repeated "Audio playback failed during voice reply" toasts in the
    live trace correlated to this report.

    Fix: eagerly import pipecat, and `app.services.pipecat_voice.pipeline`
    (which transitively imports the actual Pipeline/ElevenLabsTTSService/
    WebSocket-transport submodules the live WS handler needs), once, in a
    background thread, at process startup — never inline in a request. A
    failed/slow import here only delays this worker's readiness by a few
    seconds at deploy time; it can never again cost a live user's voice
    session its Pipecat routing decision.
    """
    try:
        import pipecat  # noqa: F401
    except ImportError:
        logger.info("pipecat_warmup_skipped reason=not_installed")
        return False
    try:
        from app.services.pipecat_voice import pipeline  # noqa: F401
    except Exception as exc:  # noqa: BLE001 — warmup best-effort, never fatal
        logger.warning("pipecat_warmup_pipeline_import_failed error=%s", exc)
        return False
    return True


async def _warm_pipecat_imports() -> None:
    """Async lifespan wrapper: gate on the feature flag, run the (blocking)
    import off the event loop thread, never raise into startup.
    """
    from app.config import get_settings

    if not bool(getattr(get_settings(), "voice_pipecat_enabled", False)):
        return
    await asyncio.to_thread(_import_pipecat_stack)


def _log_billing_startup_config() -> None:
    """Log billing configuration warnings at startup (observability only)."""
    try:
        from app.config import get_settings

        settings = get_settings()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Billing configuration check skipped: %s", str(exc))
        return

    stripe_key = (settings.stripe_secret_key or "").strip()
    if settings.app_env == "prod" and stripe_key and not stripe_key.startswith("sk_live_"):
        logger.warning("Billing configuration: STRIPE_SECRET_KEY appears to be a test key in production")
    if not stripe_key:
        logger.warning("Billing configuration: STRIPE_SECRET_KEY is missing")

    meter_name = (settings.stripe_meter_event_name or "").strip()
    if not meter_name:
        logger.warning("Billing configuration: STRIPE_METER_EVENT_NAME is missing")

    metered = [
        settings.stripe_metered_price_id_node,
        settings.stripe_metered_price_id_control,
        settings.stripe_metered_price_id_command,
    ]
    missing_metered = sum(1 for value in metered if not (value or "").strip())
    if not (settings.internal_api_secret or "").strip():
        logger.warning(
            "INTERNAL_API_SECRET is missing — internal cron endpoints "
            "(billing/sync-usage, knowledge/sync-due, workflows/schedules/dispatch-due, "
            "ops/rollup-daily, ops/connector-health) are unprotected"
        )

    logger.info(
        "Billing configuration: Stripe=%s, Metered prices=%s, Usage sync=%s",
        "configured" if stripe_key else "missing",
        "all set" if missing_metered == 0 else f"{missing_metered} missing",
        "scheduled via GitHub Actions and in-process scheduler",
    )


public_app_url = (os.environ.get("NEXT_PUBLIC_APP_URL") or "").strip()
staging_origin = (os.environ.get("STAGING_ORIGIN") or "").strip()
allowed_origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "https://gravitre.app",
    "https://www.gravitre.app",
    # Desktop app webview (macOS/Linux, Windows) and its dev server.
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "http://localhost:1420",
]
if public_app_url:
    allowed_origins.append(public_app_url.rstrip("/"))
if staging_origin:
    allowed_origins.append(staging_origin.rstrip("/"))

@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.core.logging import setup_logging

    setup_logging(os.environ.get("LOG_LEVEL"))
    from app.workflows.audit import by_itself_from_here

    by_itself_from_here()  # Every scheduler below starts from this task. A request never does.
    # Most route handlers are plain `def` (blocking supabase-py I/O), which
    # Starlette runs in AnyIO's worker-thread pool. Its default of 40 threads
    # is low for one process serving every tab's parallel page-load requests.
    try:
        import anyio.to_thread

        anyio.to_thread.current_default_thread_limiter().total_tokens = int(
            os.environ.get("GRAVITRE_THREADPOOL_SIZE", "100")
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("threadpool_resize_failed error=%s", exc)
    # What ``asyncio.to_thread`` uses, at its usual size. Work of a typed chat gives way to open pages.
    asyncio.get_running_loop().set_default_executor(PagesFirstPool(min(32, (os.cpu_count() or 1) + 4), thread_name_prefix="gravitre-default"))
    from app.services.connector_registration_contract import (
        assert_registration_contract,
        registration_contract_summary,
    )
    from app.services.connector_registry_verification import (
        assert_registry_contract,
        registry_violation_summary,
    )

    registry_summary = registry_violation_summary()
    contract_summary = registration_contract_summary()
    logger.info(
        "Connector registration contract: orphans=%s api_import_exceptions=%s pending_schema=%s",
        contract_summary["orphanHandlersRemaining"],
        contract_summary["apiImportExceptionsRemaining"],
        contract_summary["pendingWorkflowSchemaRemaining"],
    )
    if registry_summary["errors"]:
        logger.error(
            "Connector registry contract failed: %s errors (%s)",
            registry_summary["errors"],
            registry_summary.get("byCode"),
        )
        if os.environ.get("CONNECTOR_REGISTRY_STRICT", "").strip().lower() in {"1", "true", "yes"}:
            assert_registry_contract()
            assert_registration_contract()
    elif registry_summary["warnings"]:
        logger.warning(
            "Connector registry contract warnings: %s (%s)",
            registry_summary["warnings"],
            registry_summary.get("byCode"),
        )
    # Background loops: hourly usage-sync (idempotent Stripe metering) + the
    # durable async agent-job worker. Both are gated by env flags.
    from app.billing.usage_scheduler import start_usage_sync_scheduler, stop_usage_sync_scheduler
    from app.data.source_sync_scheduler import (
        start_source_sync_scheduler,
        stop_source_sync_scheduler,
    )
    from app.knowledge.sync_scheduler import (
        start_knowledge_sync_scheduler,
        stop_knowledge_sync_scheduler,
    )
    from app.operators.agent_jobs import start_agent_job_worker, stop_agent_job_worker
    from app.workflows.schedule_scheduler import (
        start_workflow_schedule_scheduler,
        stop_workflow_schedule_scheduler,
    )
    from app.connectors.health_scheduler import (
        start_connector_health_scheduler,
        stop_connector_health_scheduler,
    )
    from app.schedulers.company_intelligence_scheduler import (
        start_company_intelligence_scheduler,
        stop_company_intelligence_scheduler,
    )
    from app.schedulers.standing_investigator_scheduler import (
        start_standing_investigator_scheduler,
        stop_standing_investigator_scheduler,
    )
    from app.schedulers.domain_event_relay_scheduler import (
        start_domain_event_relay_scheduler,
        stop_domain_event_relay_scheduler,
    )
    from app.schedulers.held_events_scheduler import start_held_events_scheduler, stop_held_events_scheduler
    from app.schedulers.write_recovery_scheduler import (
        start_write_recovery_scheduler,
        stop_write_recovery_scheduler,
    )
    from app.schedulers.stale_run_recovery_scheduler import (
        start_stale_run_recovery_scheduler,
        stop_stale_run_recovery_scheduler,
    )
    from app.schedulers.knowledge_retention_scheduler import (
        start_knowledge_retention_scheduler,
        stop_knowledge_retention_scheduler,
    )
    from app.schedulers.cache_erasure_scheduler import (
        start_cache_erasure_scheduler, stop_cache_erasure_scheduler,
    )
    from app.schedulers.audit_retention_scheduler import (
        start_audit_retention_scheduler,
        stop_audit_retention_scheduler,
    )
    from app.schedulers.operator_alert_scheduler import start_operator_alert_scheduler, stop_operator_alert_scheduler
    from app.schedulers.storage_meter_scheduler import (
        start_storage_meter_scheduler,
        stop_storage_meter_scheduler,
    )
    from app.schedulers.prediction_labeling_scheduler import (
        start_prediction_labeling_scheduler,
        stop_prediction_labeling_scheduler,
    )
    from app.schedulers.entity_behavior_signals_scheduler import (
        start_entity_behavior_signals_scheduler,
        stop_entity_behavior_signals_scheduler,
    )
    from app.schedulers.rag_ingest_pilot_scheduler import (
        start_rag_ingest_pilot_scheduler,
        stop_rag_ingest_pilot_scheduler,
    )
    from app.schedulers.ops_notifications_scheduler import (
        start_ops_notifications_scheduler,
        stop_ops_notifications_scheduler,
    )
    from app.schedulers.memory_promotion_scheduler import (
        start_memory_expiration_scheduler,
        start_memory_promotion_scheduler,
        stop_scheduler as stop_memory_scheduler,
    )
    from app.schedulers.cache_warming_scheduler import (
        start_cache_warming_scheduler,
        stop_cache_warming_scheduler,
    )
    from app.schedulers.workflow_failure_prediction_scheduler import (
        start_workflow_failure_prediction_scheduler,
        stop_workflow_failure_prediction_scheduler,
    )
    from app.schedulers.capability_marketplace_sync_scheduler import (
        start_capability_marketplace_sync_scheduler,
        stop_capability_marketplace_sync_scheduler,
    )
    from app.workers.workflow_worker import start_workflow_run_worker, stop_workflow_run_worker
    from app.workers.isolated_workflow_supervisor import (
        start_isolated_workflow_worker, stop_isolated_workflow_worker,
    )

    from app.schedulers.startup_plan import jobs_run_here, learning_scheduler_plan, refuse_unsafe_second_process

    here = jobs_run_here()
    if not here:
        from app.config import get_settings

        refuse_unsafe_second_process(get_settings())
        logger.info("background jobs are off in this process: it answers requests only")
    temporal_host = (os.environ.get("TEMPORAL_HOST") or "").strip()
    use_temporal = bool(temporal_host)

    app.state.usage_sync_task = start_usage_sync_scheduler() if here else None
    app.state.knowledge_sync_task = start_knowledge_sync_scheduler() if here else None
    app.state.source_sync_task = start_source_sync_scheduler() if here else None
    from app.services.intelligence_overview_sweep_worker import start_overview_sweep_worker
    app.state.intelligence_overview_sweep_task = start_overview_sweep_worker() if here else None
    app.state.workflow_schedule_task = start_workflow_schedule_scheduler() if here else None
    app.state.connector_health_task = start_connector_health_scheduler() if here else None
    app.state.workflow_failure_prediction_task = start_workflow_failure_prediction_scheduler() if here else None
    app.state.capability_marketplace_sync_task = start_capability_marketplace_sync_scheduler() if here else None
    learning_plan = learning_scheduler_plan(use_temporal=use_temporal)
    if not here:
        app.state.temporal_worker_task = None
    elif use_temporal:
        logger.info(
            "Temporal enabled — company intelligence and marketplace installs use "
            "durable workflows; memory promotion + outcome measurement stay on the "
            "in-process tick (no Temporal starter drives them)"
        )
        from app.temporal.worker import start_temporal_worker

        app.state.temporal_worker_task = asyncio.create_task(start_temporal_worker())
    else:
        logger.warning(
            "TEMPORAL_HOST not set — durable workflow execution disabled. "
            "Company intelligence, marketplace installs, and outcome measurement "
            "will use asyncio fallback (no retry on restart)."
        )
        app.state.temporal_worker_task = None
    app.state.company_intelligence_task = (
        start_company_intelligence_scheduler() if here and learning_plan["company_intelligence"] else None
    )
    # Sole periodic driver of Play measurement / objective replanning
    # (measure_outcomes_due) in BOTH modes — see app/schedulers/startup_plan.py.
    app.state.memory_promotion_task = (
        start_memory_promotion_scheduler() if here and learning_plan["memory_promotion"] else None
    )
    # N-13: best-effort column existence check; background, never blocks or fails startup.
    from app.core.schema_check import start_startup_schema_check

    app.state.schema_check_task = start_startup_schema_check() if not pages_only() else None
    # Standing investigators: asyncio tick (Temporal-friendly service entry also available).
    app.state.standing_investigator_task = start_standing_investigator_scheduler() if here else None
    app.state.ops_notifications_task = start_ops_notifications_scheduler() if here else None
    # Phase 2A outbox relay; returns None unless DOMAIN_EVENT_RELAY_ENABLED=true.
    app.state.domain_event_relay_task = start_domain_event_relay_scheduler() if here else None
    # Phase 2C retention prune; returns None unless KNOWLEDGE_RETENTION_PRUNE_ENABLED=true.
    app.state.knowledge_retention_task = start_knowledge_retention_scheduler() if here else None
    # Audit/telemetry retention; returns None while AUDIT_RETENTION_DAYS and
    # TELEMETRY_RETENTION_DAYS are 0 (keep forever). Dry run unless AUDIT_RETENTION_DRY_RUN=false.
    app.state.audit_retention_task = start_audit_retention_scheduler() if here else None
    app.state.operator_alert_task = start_operator_alert_scheduler() if here else None
    app.state.cache_erasure_task = start_cache_erasure_scheduler() if here else None
    # Daily per-org storage snapshot; returns None unless STORAGE_METER_ENABLED=true.
    app.state.storage_meter_task = start_storage_meter_scheduler() if here else None
    app.state.prediction_labeling_task = start_prediction_labeling_scheduler() if here else None
    app.state.stale_run_recovery_task = start_stale_run_recovery_scheduler() if here else None
    app.state.write_recovery_task = start_write_recovery_scheduler() if here else None
    app.state.held_events_task = start_held_events_scheduler() if here else None
    # Customer ingestion stays inert until source lifecycle is enforced; log what is held back.
    try:
        from app.config import get_settings as _ingestion_settings
        from app.services.ingestion_interlock import log_ingestion_interlock

        log_ingestion_interlock(_ingestion_settings())
    except Exception as exc:  # noqa: BLE001
        logger.warning("customer_ingestion_interlock_check_failed error=%s", type(exc).__name__)
    app.state.entity_behavior_signals_task = start_entity_behavior_signals_scheduler() if here else None
    # Phase 2D indexing pilot; returns None unless RAG_WORKER_PILOT_ENABLED=true with org ids.
    app.state.rag_ingest_pilot_task = start_rag_ingest_pilot_scheduler() if here else None
    app.state.memory_expiration_task = start_memory_expiration_scheduler() if here else None
    app.state.cache_warming_task = start_cache_warming_scheduler() if here else None

    async def _warm_unified_tool_embeds() -> None:
        from app.config import get_settings
        from app.services.unified_turn_tool_retrieval import warm_tool_document_embeddings

        await asyncio.to_thread(warm_tool_document_embeddings, settings=get_settings())

    from app.config import get_settings as _get_settings_lifespan

    if not _get_settings_lifespan().disable_ai and not pages_only():
        await _warm_unified_tool_embeds()

    # Load the dialogue style examples once at startup (~20 ms of JSON) so the
    # first chat or voice turn does not pay for it.
    try:
        from app.services.pipecat_voice.dialogue_library import select_fewshots

        await asyncio.to_thread(select_fewshots, "light", "hello")
    except Exception:  # noqa: BLE001 - warmup is best effort
        logger.debug("dialogue_library_warmup_failed", exc_info=True)

    # Voice warmups are optimization only and must never hold Railway readiness.
    # A cold Pipecat import previously cost the first live voice request ~13s, so
    # still give it a short bounded head start. If it exceeds that window, let
    # the worker become healthy while the import thread finishes in background.
    try:
        if not pages_only():
            await asyncio.wait_for(_warm_pipecat_imports(), timeout=15.0)
    except TimeoutError:
        logger.warning("pipecat_warmup_timeout continuing_startup=true")

    async def _warm_voice_perceive_tts() -> None:
        from app.config import get_settings
        from app.services.voice_session_service import warm_perceive_tts_cache

        settings = get_settings()
        if pages_only() or not (settings.elevenlabs_api_key or "").strip():
            return
        ok = await asyncio.to_thread(warm_perceive_tts_cache, settings)
        if ok:
            logger.info("voice_perceive_tts_warmup_ok")
        else:
            logger.debug("voice_perceive_tts_warmup_skipped")

    # External TTS warming can be slow or provider-limited. Never await it before
    # lifespan yields: health/readiness must represent the app, not ElevenLabs.
    app.state.voice_perceive_warmup_task = asyncio.create_task(
        _warm_voice_perceive_tts()
    )

    app.state.agent_job_task = start_agent_job_worker() if here else None
    app.state.workflow_run_task = start_workflow_run_worker() if here else None
    app.state.isolated_workflow_worker_task = start_isolated_workflow_worker() if here else None
    _log_billing_startup_config()
    from app.auth.access_news import start_access_news, stop_access_news
    start_access_news(_get_settings_lifespan().redis_url)
    from app.core.memory_cleanup import set_startup_objects_aside
    set_startup_objects_aside()
    from app.services.notification_live_bus import let_go_when_told_to_stop
    from app.core.logging import write_logs_from_their_own_thread
    stop_log_thread = write_logs_from_their_own_thread()
    try:
        with let_go_when_told_to_stop():
            yield
    finally:
        from app.core.off_loop import finish_kept_work
        await finish_kept_work()
        stop_access_news()
        await stop_usage_sync_scheduler(getattr(app.state, "usage_sync_task", None))
        await stop_knowledge_sync_scheduler(getattr(app.state, "knowledge_sync_task", None))
        await stop_source_sync_scheduler(getattr(app.state, "source_sync_task", None))
        from app.services.intelligence_overview_sweep_worker import stop_overview_sweep_worker
        await stop_overview_sweep_worker(getattr(app.state, "intelligence_overview_sweep_task", None))
        await stop_workflow_schedule_scheduler(getattr(app.state, "workflow_schedule_task", None))
        await stop_connector_health_scheduler(getattr(app.state, "connector_health_task", None))
        await stop_workflow_failure_prediction_scheduler(
            getattr(app.state, "workflow_failure_prediction_task", None)
        )
        await stop_capability_marketplace_sync_scheduler(
            getattr(app.state, "capability_marketplace_sync_task", None)
        )
        await stop_company_intelligence_scheduler(getattr(app.state, "company_intelligence_task", None))
        await stop_standing_investigator_scheduler(
            getattr(app.state, "standing_investigator_task", None)
        )
        await stop_ops_notifications_scheduler(getattr(app.state, "ops_notifications_task", None))
        await stop_domain_event_relay_scheduler(getattr(app.state, "domain_event_relay_task", None))
        await stop_knowledge_retention_scheduler(getattr(app.state, "knowledge_retention_task", None))
        await stop_cache_erasure_scheduler(getattr(app.state, "cache_erasure_task", None))
        await stop_audit_retention_scheduler(getattr(app.state, "audit_retention_task", None))
        await stop_operator_alert_scheduler(getattr(app.state, "operator_alert_task", None))
        await stop_storage_meter_scheduler(getattr(app.state, "storage_meter_task", None))
        await stop_prediction_labeling_scheduler(getattr(app.state, "prediction_labeling_task", None))
        await stop_stale_run_recovery_scheduler(getattr(app.state, "stale_run_recovery_task", None))
        await stop_write_recovery_scheduler(getattr(app.state, "write_recovery_task", None))
        await stop_held_events_scheduler(getattr(app.state, "held_events_task", None))
        await stop_entity_behavior_signals_scheduler(getattr(app.state, "entity_behavior_signals_task", None))
        await stop_rag_ingest_pilot_scheduler(getattr(app.state, "rag_ingest_pilot_task", None))
        await stop_memory_scheduler(getattr(app.state, "memory_promotion_task", None))
        schema_check_task = getattr(app.state, "schema_check_task", None)
        if schema_check_task is not None and not schema_check_task.done():
            schema_check_task.cancel()
        temporal_task = getattr(app.state, "temporal_worker_task", None)
        if temporal_task is not None:
            temporal_task.cancel()
            try:
                await temporal_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # noqa: BLE001
                logger.warning("temporal worker stop error: %s", exc)
        await stop_memory_scheduler(getattr(app.state, "memory_expiration_task", None))
        await stop_cache_warming_scheduler(getattr(app.state, "cache_warming_task", None))
        await stop_agent_job_worker(getattr(app.state, "agent_job_task", None))
        voice_warmup_task = getattr(app.state, "voice_perceive_warmup_task", None)
        if voice_warmup_task is not None and not voice_warmup_task.done():
            voice_warmup_task.cancel()
            try:
                await voice_warmup_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # noqa: BLE001
                logger.debug("voice_perceive_warmup_stop_skipped error=%s", exc)
        await stop_isolated_workflow_worker(
            getattr(app.state, "isolated_workflow_worker_task", None))
        await stop_workflow_run_worker(getattr(app.state, "workflow_run_task", None))
        stop_log_thread()


app = FastAPI(
    title="Gravitre API",
    description="BE-00 — Foundation & Auth Baseline",
    version="0.1.0",
    lifespan=lifespan,
)

from app.observability.apm import init_sentry, setup_prometheus

try:
    from app.config import get_settings as _get_settings_for_apm

    _apm_settings = _get_settings_for_apm()
    init_sentry(_apm_settings.app_env)
except Exception as exc:  # noqa: BLE001
    logger.warning("APM initialization skipped: %s", exc)

setup_prometheus(app)


@app.get("/")
def root() -> dict:
    return {"status": "running"}


app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(SettingsNotConfiguredError, settings_not_configured_handler)
app.add_exception_handler(IngestionHeldError, ingestion_held_handler)
# Subclass of IngestionHeldError; its own handler answers 402 STORAGE_QUOTA_EXCEEDED.
app.add_exception_handler(StorageQuotaExceededError, storage_quota_exceeded_handler)
# Subclass of IngestionHeldError; DATA-RETENTION-001 refusals answer 403 DURABLE_SOURCE_COPY_NOT_APPROVED.
app.add_exception_handler(DurableSourceCopyNotApprovedError, durable_source_copy_not_approved_handler)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, HTTPException):
        return await http_exception_handler(request, exc)
    logger.error(
        "Unhandled exception path=%s error=%s",
        request.url.path,
        exc,
        exc_info=True,
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "success": False,
            "error": "An unexpected error occurred. Our team has been notified.",
            "code": "INTERNAL_ERROR",
            "details": {},
        },
    )


# Dev-safe CORS: single-origin proxy preferred (see docs). Bearer token model: credentials=false.
from app.core.page_first import PagesFirstMiddleware, PagesFirstPool
from app.core.stage_clock import StageClock, start_clock
from app.middleware.api_rate_limit import ApiRateLimitMiddleware
from app.middleware.billing_gate import billing_access_gate_middleware

app.add_middleware(ApiRateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Request-Id",
        "X-Api-Version",
        "Accept-Version",
        "X-Environment",
        "X-Org-Id",
    ],
)


def _normalize_version(raw: str | None) -> str | None:
    if not raw:
        return None
    value = raw.strip().lower()
    if not value:
        return None
    if value.startswith("v"):
        value = value[1:]
    if not value:
        return None
    return f"v{value}"


@app.middleware("http")
async def api_versioning(request: Request, call_next):
    supported_versions = {"v1"}
    default_version = "v1"
    path = request.scope.get("path") or ""
    path_version: str | None = None

    if path.startswith("/api/v"):
        remainder = path[len("/api/"):]  # v1/... or verticals/...
        segment = remainder.split("/", 1)[0]
        # Only /api/v1/... is versioned — not /api/verticals, /api/vendors, etc.
        if len(segment) >= 2 and segment[0] == "v" and segment[1].isdigit():
            path_version = _normalize_version(segment)
            if not path_version or path_version not in supported_versions:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content={"detail": "Unsupported API version"},
                )
            suffix = remainder[len(segment):]  # includes leading "/" if present
            new_path = "/api" + suffix
            request.scope["path"] = new_path
            request.scope["raw_path"] = new_path.encode("utf-8")

    header_version = _normalize_version(
        request.headers.get("x-api-version") or request.headers.get("accept-version")
    )
    if header_version and header_version not in supported_versions:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": "Unsupported API version"},
        )
    if path_version and header_version and path_version != header_version:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": "API version mismatch"},
        )

    resolved = header_version or path_version or default_version
    response = await call_next(request)
    if path.startswith("/api") or path.startswith("/api/v"):
        response.headers["x-api-version"] = resolved
    return response


async def _log_when_sent(body, request: Request, request_id: str, start: float, clock: StageClock):
    ended = "cut_off"
    try:
        async for part in body:
            yield part
        ended = "sent"
    finally:
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info("%s %s stream %s %.2fms%s", request.method, request.url.path, ended, duration_ms, clock,
                    extra={"request_id": request_id})


@app.middleware("http")
async def request_tracing(request: Request, call_next):
    from app.services.conversation_write_guard import (
        clear_request_actor,
        set_smoke_run_context,
    )

    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    request_id_ctx.set(request_id)
    smoke_header = (
        request.headers.get("x-gravitre-smoke-run")
        or request.headers.get("x-gravitree-smoke-run")
        or ""
    ).strip().lower()
    set_smoke_run_context(smoke_header in {"1", "true", "yes", "on"})
    clock = start_clock()
    start = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        set_smoke_run_context(False)
        clear_request_actor()
    duration_ms = (time.perf_counter() - start) * 1000
    logger.info(
        "%s %s %s %.2fms%s",
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
        clock,
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": round(duration_ms, 2),
        },
    )
    if response.headers.get("content-type", "").startswith("text/event-stream"):
        # The line above is only the wait for the first byte. This one is the whole answer.
        response.body_iterator = _log_when_sent(response.body_iterator, request, request_id, start, clock)
    # Always set x-request-id for traceability
    if "x-request-id" not in response.headers:
        response.headers["x-request-id"] = request_id
    return response


@app.middleware("http")
async def billing_access_gate(request: Request, call_next):
    return await billing_access_gate_middleware(request, call_next)


app.add_middleware(PagesOnlyMiddleware)  # Does nothing unless this process answers pages only.
app.add_middleware(PagesFirstMiddleware)  # Outermost: a page counts as waiting from its arrival.
app.add_exception_handler(ChangeRefused, change_refused_handler)


app.include_router(health.router)
app.include_router(auth.router)
# Desktop app and browser extension sessions, separate from the web session.
app.include_router(companion_auth.router)
app.include_router(sso.router)
app.include_router(org.router)
app.include_router(org.organizations_router)
# MSP grants are storage-only until tenant isolation acceptance; no inherited access.
from app.routers import msp_delegations
app.include_router(msp_delegations.router)
# MSP partner program: wholesale billing, client workspaces, rebilling.
from app.routers import msp_program
app.include_router(msp_program.router)
app.include_router(billing.router)
# Public promo codes + founder-offer ops (platform admin), same /api/billing prefix.
from app.routers import billing_promotions
app.include_router(billing_promotions.router)
app.include_router(billing_sync.internal_router)
app.include_router(billing_sync.admin_router)
app.include_router(business_outcomes.router)
app.include_router(work_objects.router)
app.include_router(ops_internal.router)
app.include_router(knowledge_sync.internal_router)
app.include_router(knowledge_sync.admin_router)
app.include_router(knowledge_sync.customer_router)
app.include_router(knowledge_sync.webhook_router)
app.include_router(workflow_schedules_internal.router)
app.include_router(platform_cs_internal.router)
app.include_router(connectors.router)
app.include_router(connectors.connectors_router)
app.include_router(capabilities.router)
app.include_router(plays.router)
app.include_router(connected_files.router)
app.include_router(connector_oauth.router)
app.include_router(managed_connector_auth.router)
app.include_router(business_metrics.router)
app.include_router(marketplace.router)
app.include_router(rag.router)
app.include_router(rag_admin.router)
app.include_router(search.router)
app.include_router(training.router)
app.include_router(schedules.router)
app.include_router(sources.router)
app.include_router(workflows.router)
app.include_router(held_events.router)
app.include_router(workflows.approvals_router)
app.include_router(workflows.runs_router)
app.include_router(audit.router)
app.include_router(metrics.router)
app.include_router(reporting_honesty.router)
app.include_router(notifications.router)
app.include_router(activity.router)
app.include_router(onboarding.router)
app.include_router(lite.router)
app.include_router(departments.router)
app.include_router(department_pipelines.router)
app.include_router(entitlements.router)
app.include_router(extension.router)
app.include_router(environments.router)
app.include_router(settings_security.router)
app.include_router(settings_api_keys.router)
app.include_router(settings.router)
app.include_router(storage_settings.router)
app.include_router(entity_observations.router)
app.include_router(recommendation_feed.router)
app.include_router(enterprise.router)
app.include_router(platform.router)
app.include_router(federation.router)
app.include_router(verticals_healthcare.router)
app.include_router(verticals_legal.router)
app.include_router(verticals_real_estate.router)
app.include_router(stripe_webhooks.router)
app.include_router(stripe_connect_sample_router)
app.include_router(hubspot_inbound.router)
app.include_router(salesforce_inbound.router)
app.include_router(pagerduty_inbound.router)
app.include_router(workflow_triggers.router)
app.include_router(hubspot_triggers.router)
app.include_router(salesforce_triggers.router)
app.include_router(pagerduty_triggers.router)
app.include_router(notion_sync.router)
app.include_router(confluence_sync.router)
app.include_router(workday_sync.router)
app.include_router(google_analytics.router)
app.include_router(google_search_console.router)
app.include_router(google_ads.router)
app.include_router(segment_triggers.router)
app.include_router(segment_inbound.router)
app.include_router(freshservice_triggers.router)
app.include_router(freshservice_inbound.router)
app.include_router(run_cost.router)
app.include_router(decisions.router)
app.include_router(agent_council.router)
app.include_router(agent_collaboration.router)
app.include_router(agent_swarm.router)
app.include_router(department_subagents.router)
app.include_router(watcher_agents.router)
app.include_router(rag_enhanced.router)
app.include_router(optimization.router)
app.include_router(goals.router)
app.include_router(goal_play_selection.router)
app.include_router(scim.router)
app.include_router(ml_models.router)
app.include_router(llm_models.router)
app.include_router(ml_admin.router)
app.include_router(ai_architecture_admin.router)
app.include_router(intelligence_engine.router)
app.include_router(intelligence_reports.router)
app.include_router(intelligence_findings.router)
app.include_router(intelligence_packs_plumbing.router)
app.include_router(intelligence_visibility.router)
app.include_router(intelligence_overview.router)
app.include_router(ai_system.router)
app.include_router(assistant.router)
app.include_router(voice.router)
app.include_router(pipecat_voice.router)
app.include_router(voice_gateway.router)
app.include_router(voice_gateway.twilio_router)
app.include_router(conversations.router)
app.include_router(meson.router)
app.include_router(agent_interrupts.router)
app.include_router(agent_jobs.router)
app.include_router(slack_commands.router)
app.include_router(operator_router.router)
app.include_router(operators_router.router)
app.include_router(operators_router.agents_router)
app.include_router(agent_memories.router)
app.include_router(agent_knowledge_assignments.router)
app.include_router(agent_improvements.router)
app.include_router(knowledge_fabric.router)
app.include_router(knowledge_fabric.internal_router)
app.include_router(admin_intelligence.router)
app.include_router(admin_chat.router)
app.include_router(cognitive_turns.router)
app.include_router(cognitive_metrics.router)
app.include_router(cognitive_simulation.router)
app.include_router(mcp_admin.router)
app.include_router(optimization_suggestions.router)
app.include_router(feedback_mode.router)
app.include_router(memory_promotion.router)
app.include_router(agent_tool_permissions.router)
app.include_router(agent_identity.router)
app.include_router(operators_router.sessions_router)
