"""BE-00: Config and environment wiring. Loads from .env; no secrets in code."""

from functools import lru_cache

from pydantic import AliasChoices, Field, ValidationError, field_validator
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.connectors.secret_key import validate_connector_secrets_encryption_key
from app.public_urls import (
    PRODUCTION_APP_URL,
    is_legacy_platform_host,
    normalize_public_url,
)


class Settings(BaseSettings):
    # Initial Objective continuation uses canonical approvals; activation is opt-in.
    objective_initial_continuation_enabled: bool = False
    # Scheduled continuation of later revisions is a second, separate opt-in.
    objective_scheduled_continuation_enabled: bool = False
    # Research qualification is separate from continuation and learning approval.
    objective_source_research_qualification_enabled: bool = False
    objective_source_research_org_id: str | None = None
    objective_source_research_environment_id: str | None = None

    # Explicit disposable scope; this never enables learning in a deployed workspace.
    objective_verified_reuse_qualification_enabled: bool = False
    objective_verified_reuse_qualification_org_id: str | None = None
    objective_verified_reuse_qualification_environment_id: str | None = None

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),  # repo root or backend/
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_env: str = "dev"
    supabase_url: str
    supabase_anon_key: str
    supabase_service_role_key: str
    supabase_jwt_secret: str  # Legacy HS256 secret; ES256 tokens verified via JWKS

    @field_validator("supabase_anon_key", "supabase_service_role_key", mode="before")
    @classmethod
    def _normalize_supabase_api_key(cls, value):
        # Secrets copied from a file/form may retain a final newline. HTTP/2
        # can normalize this while the canonical HTTP/1.1 pool rejects it as
        # LocalProtocolError. Normalize token boundaries once, before clients
        # are constructed; internal whitespace/control bytes are never valid.
        if not isinstance(value, str):
            return value
        token = value.strip()
        if not token or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in token):
            raise ValueError("Supabase API credentials must be nonempty single-line tokens")
        return token
    # JWT validation: issuer must match (e.g. https://<project-ref>.supabase.co/auth/v1)
    supabase_jwt_issuer: str = ""
    # Optional; default "authenticated" used if empty
    supabase_jwt_audience: str = "authenticated"
    # Clock skew leeway in seconds for exp/iat (30–60s recommended)
    supabase_jwt_leeway_seconds: int = 60

    @property
    def supabase_url_stripped(self) -> str:
        return self.supabase_url.rstrip("/")

    @property
    def jwt_issuer(self) -> str:
        """Issuer for JWT verification; derived from URL if not set."""
        if self.supabase_jwt_issuer:
            return self.supabase_jwt_issuer.rstrip("/")
        return f"{self.supabase_url_stripped}/auth/v1"

    @property
    def jwt_audience(self) -> str:
        return (
            self.supabase_jwt_audience or "authenticated"
        ).strip() or "authenticated"

    @property
    def embedding_model(self) -> str:
        """Single embedding model source of truth.

        Prefer DEFAULT_EMBEDDING_MODEL while keeping backward compatibility with
        OPENAI_EMBEDDING_MODEL for existing deployments.
        """
        return (
            (self.default_embedding_model or "").strip()
            or (self.openai_embedding_model or "").strip()
            or "text-embedding-3-small"
        )

    # BE-10: Embedding provider (OpenAI); single model per deployment
    openai_api_key: str = ""
    # Anthropic/Google ARE wired into the ModelRouter multi-provider failover
    # (see MODEL_TIERS + providers/). These keys enable those providers.
    anthropic_api_key: str = ""
    google_api_key: str = ""
    default_embedding_model: str = "text-embedding-3-small"
    openai_embedding_model: str = "text-embedding-3-small"
    openai_embedding_dimension: int = 1536
    rag_chunk_size: int = 2048
    rag_chunk_overlap: int = 256
    rag_chunk_min_tokens: int = 256
    rag_chunk_max_tokens: int = 512
    rag_chunk_overlap_tokens: int = 64
    rag_chunk_strategy: str = "semantic"
    rag_top_k: int = 8
    # Hybrid RAG (STA-150): vector+BM25 candidates, cross-encoder rerank.
    rag_hybrid_candidate_k: int = 20
    rag_rerank_score_threshold: float = 0.3
    # Contextual chunk enrichment: situate each chunk before embedding it, so a
    # passage stays findable after chunking strips its referents. Costs one model
    # call per document at ingest. Default off: it changes what gets embedded, so
    # turning it on means existing chunks are enriched and new ones are not until
    # a reindex, and that mixed state should be entered deliberately.
    rag_contextual_enrichment_enabled: bool = False
    rag_cross_encoder_enabled: bool = True
    rag_disable_cross_encoder: bool = False
    rag_cross_encoder_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    domain_retrieval_policy_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "DOMAIN_RETRIEVAL_POLICY_ENABLED", "domain_retrieval_policy_enabled"
        ),
    )
    domain_adaptive_learning_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "DOMAIN_ADAPTIVE_LEARNING_ENABLED", "domain_adaptive_learning_enabled"
        ),
    )
    audio_transcription_model: str = Field(
        default="gpt-4o-mini-transcribe",
        validation_alias=AliasChoices(
            "AUDIO_TRANSCRIPTION_MODEL", "audio_transcription_model"
        ),
    )
    intelligence_visibility_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "INTELLIGENCE_VISIBILITY_ENABLED", "intelligence_visibility_enabled"
        ),
    )
    # Unified turn reasoning (Phase 1 shadow — parallel to classical pipeline).
    unified_turn_shadow_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_SHADOW_ENABLED", "unified_turn_shadow_enabled"
        ),
    )
    unified_turn_shadow_max_tools: int = Field(
        default=32,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_SHADOW_MAX_TOOLS", "unified_turn_shadow_max_tools"
        ),
    )
    # Phase 4 cutover — when true, unified-turn outcomes serve the user (classical = rollback).
    unified_turn_live_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_LIVE_ENABLED", "unified_turn_live_enabled"
        ),
    )
    # Typed LIVE answers stream as checked sentences (typed_live_stream.py).
    # False restores the whole-reply typed path.
    typed_live_streaming_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "TYPED_LIVE_STREAMING_ENABLED", "typed_live_streaming_enabled"
        ),
    )
    # Convergence P1 — LIVE proposal executes classically without a second model tool-choice.
    convergence_p1_single_selection_v1: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "CONVERGENCE_P1_SINGLE_SELECTION_V1",
            "convergence_p1_single_selection_v1",
        ),
    )
    # Convergence P2 — skip Composer LLM for already-complete canned sealed READ drafts.
    convergence_p2_canned_literal_v1: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "CONVERGENCE_P2_CANNED_LITERAL_V1",
            "convergence_p2_canned_literal_v1",
        ),
    )
    # Convergence P3 — origin-aware PCM interrupt (probe ≠ user barge-in).
    convergence_p3_pcm_origin_v1: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "CONVERGENCE_P3_PCM_ORIGIN_V1",
            "convergence_p3_pcm_origin_v1",
        ),
    )
    # Convergence P4 — required live evidence before JIT/KF for CEO/ops NL.
    convergence_p4_evidence_plan_v1: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "CONVERGENCE_P4_EVIDENCE_PLAN_V1",
            "convergence_p4_evidence_plan_v1",
        ),
    )
    # Convergence P5 — workflow child Observations inherit parent plan/conversation.
    convergence_p5_workflow_child_identity_v1: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "CONVERGENCE_P5_WORKFLOW_CHILD_IDENTITY_V1",
            "convergence_p5_workflow_child_identity_v1",
        ),
    )
    # CognitiveTurnKernel kill-switch — when false, pre-ACT stages return a skipped minimal context.
    cognitive_turn_kernel_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "COGNITIVE_TURN_KERNEL_ENABLED", "cognitive_turn_kernel_enabled"
        ),
    )
    # Evidence-sufficiency replan loop: evaluate whether retrieval actually answers
    # the question, and retrieve from a different source when it does not.
    # Kill-switch returns the single-pass behaviour exactly.
    evidence_sufficiency_loop_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "EVIDENCE_SUFFICIENCY_LOOP_ENABLED", "evidence_sufficiency_loop_enabled"
        ),
    )
    # Hard bound on ADDITIONAL retrieval rounds beyond the first pass. Clamped
    # to 0..3 at the call site; unbounded iteration is never permitted.
    evidence_sufficiency_max_rounds: int = Field(
        default=2,
        validation_alias=AliasChoices(
            "EVIDENCE_SUFFICIENCY_MAX_ROUNDS", "evidence_sufficiency_max_rounds"
        ),
    )
    # Cross-source contradiction detection over the retrieved evidence set.
    evidence_contradiction_check_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "EVIDENCE_CONTRADICTION_CHECK_ENABLED",
            "evidence_contradiction_check_enabled",
        ),
    )
    # Shared cross-source ranking. Shadow computes diagnostics while preserving
    # the legacy prompt; active switches unified-turn prompt assembly to the
    # ranked, deduplicated, token-budgeted output.
    cross_source_context_engine_shadow_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "CROSS_SOURCE_CONTEXT_ENGINE_SHADOW_ENABLED",
            "cross_source_context_engine_shadow_enabled",
        ),
    )
    cross_source_context_engine_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "CROSS_SOURCE_CONTEXT_ENGINE_ENABLED",
            "cross_source_context_engine_enabled",
        ),
    )
    cross_source_context_token_budget: int = Field(
        default=12_000,
        validation_alias=AliasChoices(
            "CROSS_SOURCE_CONTEXT_TOKEN_BUDGET",
            "cross_source_context_token_budget",
        ),
    )
    # Re-check that each org RAG chunk's document still exists and is active right
    # before it enters the prompt, so a deleted or revoked document cannot come back
    # from the 5-minute retrieval cache. Rows also keep document id and updated time.
    cross_source_context_liveness_v1: bool = False
    # Rank current evidence above stale: freshness from updated/effective dates,
    # superseded or expired rows left out, dates shown on each source, and a
    # near-duplicate rule (one excerpt contained in another) on top of exact dedup.
    cross_source_context_freshness_v1: bool = False
    # 3.0 Plus account inputs to the active engine (account_context_sources.py), one
    # flag each; read only on active-ranking turns that name a filed account.
    # Observations: customer quotes (text only) and Gravitre's trend reading, under
    # the org's customer-context consent and only from still-connected vendors.
    # Replaces the separate account card on those turns.
    context_engine_observations_v1: bool = False
    # Measured behaviour signals plus the rule-based health status built from them.
    context_engine_account_signals_v1: bool = False
    # Work linked to the account (proposals, Plays work, goals) with truthful status.
    context_engine_work_state_v1: bool = False
    # Unified live turns compile the unified reasoning context (agent_intelligence).
    # Only consulted when unified_turn_live_enabled is on; false skips the compile.
    context_compiler_unified_live_v1: bool = True
    # Task-shaped turns: semantic tool retrieval (Phase 0 Future). Social keeps keyword narrow.
    unified_turn_embedding_tool_retrieval: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_EMBEDDING_TOOL_RETRIEVAL",
            "unified_turn_embedding_tool_retrieval",
        ),
    )
    unified_turn_task_max_tools: int = Field(
        default=16,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_TASK_MAX_TOOLS", "unified_turn_task_max_tools"
        ),
    )
    unified_turn_tool_embed_local: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_TOOL_EMBED_LOCAL",
            "unified_turn_tool_embed_local",
        ),
    )
    unified_turn_tool_embed_model: str = Field(
        default="all-MiniLM-L6-v2",
        validation_alias=AliasChoices(
            "UNIFIED_TURN_TOOL_EMBED_MODEL",
            "unified_turn_tool_embed_model",
        ),
    )
    unified_turn_tool_query_cache_ttl_sec: int = Field(
        default=300,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_TOOL_QUERY_CACHE_TTL_SEC",
            "unified_turn_tool_query_cache_ttl_sec",
        ),
    )
    # Enable semantic tool retrieval when connected catalog reaches this size.
    # FINAL (2026-07-25, local query embed): at 70 tools, embedding wins end-to-end wall
    # (487ms vs keyword 840ms on email_intent, prod 81ff4a26) with embed_query_ms≈19 in-process.
    # Remote OpenAI query embed (~427ms) never beat keyword; local SentenceTransformer fixed that.
    # Threshold 40 matches original architecture gate — validated at 70 tools post-fix.
    unified_turn_embed_min_catalog_tools: int = Field(
        default=40,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_EMBED_MIN_CATALOG_TOOLS",
            "unified_turn_embed_min_catalog_tools",
        ),
    )
    # MODEL_TIERS key for task/mixed unified calls (e.g. low → gpt-5.4-mini). Empty = gpt-4o-mini.
    unified_turn_task_model_tier: str = Field(
        default="",
        validation_alias=AliasChoices(
            "UNIFIED_TURN_TASK_MODEL_TIER",
            "unified_turn_task_model_tier",
        ),
    )
    # QA-only: allow X-Gravitre-QA-Force-Tool / UNIFIED_TURN_QA_FORCE_TOOL when set per request.
    unified_turn_qa_hooks_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_QA_HOOKS_ENABLED",
            "unified_turn_qa_hooks_enabled",
        ),
    )
    # The audit log also keeps what each Chat answer said. Off: an answer can quote a document, and the log outlives it.
    # The operators' live check scripts (scripts/verify-unified-turn-*.py) read the words there and need it on while they run.
    unified_turn_audit_keeps_words: bool = Field(default=False, validation_alias=AliasChoices("UNIFIED_TURN_AUDIT_KEEPS_WORDS", "unified_turn_audit_keeps_words"))
    # G.5.2 — progressive schema loading on A1/A2 (stubs + search_catalog_tools).
    # Candidate narrowing unchanged; full input_schema loaded on demand.
    unified_turn_progressive_schemas: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_PROGRESSIVE_SCHEMAS",
            "unified_turn_progressive_schemas",
        ),
    )
    # Preload top-N narrowed connector tools with full schemas so high-confidence
    # turns skip the search_catalog_tools model round (dominant 20s+ TTFT tail).
    unified_turn_progressive_preload_top: int = Field(
        default=2,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_PROGRESSIVE_PRELOAD_TOP",
            "unified_turn_progressive_preload_top",
        ),
    )
    unified_turn_progressive_preload_min_similarity: float = Field(
        default=0.2,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_PROGRESSIVE_PRELOAD_MIN_SIMILARITY",
            "unified_turn_progressive_preload_min_similarity",
        ),
    )
    # Hard cap per progressive model stream round (create + consume).
    unified_turn_stream_timeout_s: float = Field(
        default=20.0,
        validation_alias=AliasChoices(
            "UNIFIED_TURN_STREAM_TIMEOUT_S",
            "unified_turn_stream_timeout_s",
        ),
    )
    rag_uploads_bucket: str = "rag-uploads"
    rag_store_raw_files: bool = True
    # Phase 2 — durable chat artifacts (md/docx/csv/pdf/html) for file-reference chips
    chat_artifacts_bucket: str = "chat-artifacts"

    # Independently reviewed federation infrastructure. Missing material means
    # dormant; these are deployment credentials, never customer feature toggles.
    federated_runtime_url: str = ""
    federated_runtime_ca_file: str = ""
    federated_runtime_cert_file: str = ""
    federated_runtime_key_file: str = ""
    federated_audit_public_key: str = ""
    federated_audit_manifest: str = ""
    federated_node_registry_file: str = ""
    federated_consent_service_url: str = ""
    federated_consent_service_secret: str = ""
    chat_store_hosted_files: bool = True
    blob_read_write_token: str = ""
    blob_store_id: str = ""
    ml_default_classifier: str = "random_forest"
    ml_anomaly_contamination: float = 0.1
    ml_forecast_horizon: int = 7
    redis_url: str = ""
    # Circuit breaker state backend: auto (Redis when REDIS_URL set, else memory),
    # memory (always per-process), redis (require Redis — falls back on error).
    circuit_breaker_backend: str = "auto"

    # IN-00: 32-byte connector secret key as 64-char hex (node backend/scripts/generate-connector-encryption-key.mjs)
    connector_secrets_encryption_key: str = ""
    # Phase 15: AES-256-GCM key for connector/source config (32-byte base64 or raw)
    encryption_key: str = ""
    # Signed webhook triggers: how many X-Forwarded-For entries, counted from the
    # right, were appended by our own proxies (0 = trust only the socket peer).
    webhook_trusted_proxy_hops: int = 0

    # MCP stdio runs a command on the backend host. Off: no org can register or run a
    # stdio MCP server, and existing stdio rows are refused at discovery and call time.
    # Only an operator running a single-tenant deployment should turn this on.
    mcp_stdio_transport_enabled: bool = False
    # Off: admin-added MCP servers must resolve to public addresses (no loopback,
    # private, link-local or reserved ranges), checked again right before each use.
    # Single-tenant deployments with MCP servers inside their own network can opt in.
    mcp_allow_private_network_servers: bool = False

    # Gravitre core DB URL (optional; Supabase used for default storage)
    database_url: str = ""

    # Stripe Billing (MVP)
    billing_reconciliation_enabled: bool = False
    commercial_offers_enabled: bool = (
        False  # enable only after production migration and billing QA
    )
    # Public promo codes only exist once a platform admin creates them (Stripe
    # Coupon + PromotionCode), so the feature is on by default. Off: no new
    # codes, no promo field at checkout, and Stripe's own code entry is hidden.
    promotion_codes_enabled: bool = True
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_id_starter: str = ""
    stripe_price_id_growth: str = ""
    stripe_price_id_scale: str = ""
    stripe_price_id_node_monthly: str = ""
    stripe_price_id_node_annual: str = ""
    stripe_price_id_control_monthly: str = ""
    stripe_price_id_control_annual: str = ""
    stripe_price_id_command_monthly: str = ""
    stripe_price_id_command_annual: str = ""
    # MSP partner program: wholesale Prices the MSP pays per active client
    # (env STRIPE_PRICE_ID_MSP_{NODE,CONTROL,COMMAND}_WHOLESALE). Empty = not set up.
    stripe_price_id_msp_node_wholesale: str = ""
    stripe_price_id_msp_control_wholesale: str = ""
    stripe_price_id_msp_command_wholesale: str = ""
    # Optional annual MSP wholesale catalog; the existing monthly IDs stay unchanged.
    stripe_price_id_msp_node_wholesale_annual: str = ""
    stripe_price_id_msp_control_wholesale_annual: str = ""
    stripe_price_id_msp_command_wholesale_annual: str = ""
    public_app_url: str = Field(
        default="",
        validation_alias=AliasChoices("NEXT_PUBLIC_APP_URL", "PUBLIC_APP_URL"),
    )
    # Public API base for OAuth callbacks (defaults to same host as app in dev)
    api_public_url: str = ""

    # Nango long-tail connector infrastructure. Secret key is backend-only.
    nango_secret_key: str = Field(
        default="",
        validation_alias=AliasChoices(
            "NANGO_SECRET_KEY", "NANGO_API_KEY", "nango_secret_key"
        ),
    )
    nango_api_base_url: str = Field(
        default="https://api.nango.dev",
        validation_alias=AliasChoices("NANGO_API_BASE_URL", "nango_api_base_url"),
    )
    nango_webhook_signing_key: str = Field(
        default="",
        validation_alias=AliasChoices(
            "NANGO_WEBHOOK_SIGNING_KEY",
            "nango_webhook_signing_key",
        ),
    )

    # HubSpot OAuth (STA-13 / STA-14) — production app
    hubspot_client_id: str = ""
    hubspot_client_secret: str = ""
    # Optional separate HubSpot app for staging/sandbox connectors
    hubspot_sandbox_client_id: str = ""
    hubspot_sandbox_client_secret: str = ""
    # HubSpot inbound webhooks (STA-16) — platform operator sets once per app
    hubspot_app_id: str = ""
    hubspot_developer_api_key: str = ""
    # Salesforce OAuth (STA-30)
    salesforce_client_id: str = ""
    salesforce_client_secret: str = ""
    salesforce_sandbox_client_id: str = ""
    salesforce_sandbox_client_secret: str = ""
    # QuickBooks Online OAuth (STA-33)
    quickbooks_client_id: str = ""
    quickbooks_client_secret: str = ""
    quickbooks_sandbox_client_id: str = ""
    quickbooks_sandbox_client_secret: str = ""
    # NetSuite OAuth (STA-56)
    netsuite_client_id: str = ""
    netsuite_client_secret: str = ""
    netsuite_sandbox_client_id: str = ""
    netsuite_sandbox_client_secret: str = ""
    # Jira Cloud OAuth (STA-36)
    jira_client_id: str = ""
    jira_client_secret: str = ""
    # Confluence Cloud OAuth. Empty falls back to the Jira Atlassian app above
    # (connectors/confluence_oauth.confluence_credentials).
    confluence_client_id: str = ""
    confluence_client_secret: str = ""
    # Ask new Confluence connections to also let us see who is in a group, people's addresses and who may view a page. Turn on only
    # after the Atlassian app has these permissions: it refuses a connection that asks for one it doesn't have. Without them, limited
    # pages are for owners and admins (services/confluence_readers.py).
    confluence_reader_scopes_enabled: bool = False
    # Generic OAuth — Xero (PKCE)
    xero_client_id: str = ""
    xero_client_secret: str = ""
    # Generic OAuth — Clio Manage (STA-114)
    clio_client_id: str = ""
    clio_client_secret: str = ""
    pipedrive_client_id: str = ""
    pipedrive_client_secret: str = ""
    # Generic OAuth — Mailchimp
    mailchimp_client_id: str = ""
    mailchimp_client_secret: str = ""
    # Generic OAuth — Airtable (PKCE)
    airtable_client_id: str = ""
    airtable_client_secret: str = ""
    # Generic OAuth — Asana
    asana_client_id: str = ""
    asana_client_secret: str = ""
    # Generic OAuth — Freshdesk (subdomain per connector at connect)
    freshdesk_client_id: str = ""
    freshdesk_client_secret: str = ""
    # Generic OAuth — Microsoft 365 / Graph (multitenant via /common/)
    microsoft365_client_id: str = ""
    microsoft365_client_secret: str = ""
    # Generic OAuth — Apollo (partner OAuth)
    apollo_client_id: str = ""
    apollo_client_secret: str = ""
    # PagerDuty OAuth (STA-37)
    pagerduty_client_id: str = ""
    pagerduty_client_secret: str = ""
    # Notion OAuth (STA-43)
    notion_client_id: str = ""
    notion_client_secret: str = ""
    # Marketo REST client credentials (STA-64); munchkin_id stored per connector
    marketo_client_id: str = ""
    marketo_client_secret: str = ""
    # Workday OAuth (STA-59)
    workday_client_id: str = ""
    workday_client_secret: str = ""
    workday_sandbox_client_id: str = ""
    workday_sandbox_client_secret: str = ""
    # Finance F3 — Plaid Link (sandbox vs production). Default sandbox so smoke
    # never silently hits production.plaid.com without an explicit env choice.
    plaid_client_id: str = Field(
        default="",
        validation_alias=AliasChoices(
            "PLAID_CLIENT_ID",
            "PLAID_CLIENT_ID_KEY",
            "plaid_client_id",
        ),
    )
    plaid_secret: str = Field(
        default="",
        validation_alias=AliasChoices(
            "PLAID_SECRET",
            "PLAID_CLIENT_SECRET",
            "PLAID_SECRET_KEY",
            "plaid_secret",
        ),
    )
    plaid_env: str = Field(
        default="sandbox",
        validation_alias=AliasChoices("PLAID_ENV", "plaid_env"),
    )  # sandbox | production
    # HR H3 — Gusto Demo OAuth (api.gusto-demo.com).
    gusto_client_id: str = Field(
        default="",
        validation_alias=AliasChoices(
            "GUSTO_CLIENT_ID",
            "GUSTO_CLIENT_ID_KEY",
            "gusto_client_id",
        ),
    )
    gusto_client_secret: str = Field(
        default="",
        validation_alias=AliasChoices(
            "GUSTO_CLIENT_SECRET",
            "GUSTO_SECRET_KEY",
            "GUSTO_CLIENT_SECRET_KEY",
            "gusto_client_secret",
        ),
    )
    gusto_env: str = Field(
        default="demo",
        validation_alias=AliasChoices("GUSTO_ENV", "gusto_env"),
    )  # demo | production
    # Google OAuth — shared "Gravitre OAuth" app (Calendar, GA4, future Gmail/Drive)
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    # Google Analytics OAuth (STA-40); falls back from GOOGLE_OAUTH_* when unset
    google_analytics_client_id: str = ""
    google_analytics_client_secret: str = ""
    # Google Ads API developer token (required in addition to OAuth; MCC API Center).
    google_ads_developer_token: str = Field(
        default="",
        validation_alias=AliasChoices(
            "GOOGLE_ADS_DEVELOPER_TOKEN", "google_ads_developer_token"
        ),
    )
    # Stripe usage-based (metered) billing: meter event name configured on the
    # Stripe Billing Meter that the metered price is attached to.
    stripe_meter_event_name: str = "ai_credits_used"
    # Durable Stripe outbox is opt-in until the migration, billing
    # reconciliation and production operator acceptance have passed.
    stripe_meter_outbox_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "STRIPE_METER_OUTBOX_ENABLED", "stripe_meter_outbox_enabled"
        ),
    )
    # Per-plan metered (usage-based) price IDs tied to the AI-credits meter. When
    # set, they are added as an extra subscription/checkout line item so usage is
    # actually billed. Empty = flat-rate only (no usage billing).
    stripe_metered_price_id_node: str = ""
    stripe_metered_price_id_control: str = ""
    stripe_metered_price_id_command: str = ""
    # Marketplace v2 (STA-96): platform fee on partner connector usage (basis points, 2000 = 20%)
    marketplace_platform_fee_bps: int = 2000
    # Private connector runtime (STA-98): signed org bundles executed in subprocess sandbox
    # Private native worker broker; absent configuration leaves execution unavailable.
    native_worker_url: str = ""
    native_worker_signing_key: str = ""
    private_connector_runtime_enabled: bool = True
    private_connector_sandbox_timeout_sec: int = 10
    # Shared secret for internal cron endpoints (e.g. usage sync). Not a user JWT.
    internal_api_secret: str = ""
    # Tier 6 v2: platform CS escalation (Slack incoming webhook or generic JSON POST)
    platform_cs_escalation_webhook_url: str = ""
    # Transactional notification email (swarm completion, etc.). Falls back to org email connector.
    notification_email_enabled: bool = True
    notification_smtp_host: str = ""
    notification_smtp_port: int = 587
    notification_smtp_username: str = ""
    notification_smtp_password: str = ""
    notification_smtp_from: str = ""
    notification_smtp_use_tls: bool = True
    # Who is emailed about held charges, refunds due, billing alerts and a stuck queue. Several can be separated by commas.
    operator_alert_email: str = ""
    operator_alert_interval_seconds: int = 300
    # Platform email branding defaults (org white-label overrides per send).
    notification_email_brand_name: str = "Gravitre"
    notification_email_logo_url: str = ""
    notification_email_primary_color: str = "#0B8A5C"
    notification_email_accent_color: str = "#19C37D"
    # Tier 6 v2: approval SLA targets (minutes) for mobile countdown UI
    approval_sla_minutes_high: int = 60
    approval_sla_minutes_medium: int = 240
    # In-process knowledge sync scheduler (STA-45). 0 = disabled.
    knowledge_sync_interval_seconds: int = 3600
    source_sync_interval_seconds: int = 300
    # In-process connector OAuth health monitor. 0 = disabled.
    connector_health_interval_seconds: int = 30
    # In-process workflow schedule dispatcher (STA-47). 0 = disabled.
    workflow_schedule_interval_seconds: int = 60
    # How often events that waited for a busy workflow are looked at. 0 turns waiting off: the sender is asked to try again.
    workflow_held_events_interval_seconds: int = 15
    # In-process usage-sync scheduler interval (seconds). 0 disables it (e.g. if
    # you use the GitHub Action / a Railway cron service instead).
    usage_sync_interval_seconds: int = 3600
    # Company intelligence learning loop (Half B). 0 disables; default 8 hours.
    company_intelligence_interval_seconds: int = 28800
    # Standing unprompted investigators (read-scoped advisory). 0 disables; default 8 hours.
    standing_investigator_interval_seconds: int = 28800
    # In-process cache warming scheduler. 0 disables; default hourly.
    cache_warming_interval_seconds: int = 3600
    # In-process workflow failure prediction scheduler. 0 disables; default hourly.
    workflow_failure_prediction_interval_seconds: int = 3600
    # Past-due approval escalation + Monday weekly summary (0 disables).
    ops_notifications_interval_seconds: int = 900
    # Phase 2A durable domain events: in-process relay for domain_event_outbox.
    # Off by default; events written by the outbox triggers wait as 'pending' until on.
    # DEC-011: enable durable erasure replay only after isolated migration/Redis qualification.
    cache_erasure_scheduler_enabled: bool = False
    domain_event_relay_enabled: bool = False
    # Stale run recovery: marks runs left "running"/"verifying" by a dead worker as
    # failed / flagged_for_review / verification_inconclusive. Never re-runs work.
    stale_run_recovery_enabled: bool = False
    stale_run_recovery_interval_seconds: int = 600
    stale_run_recovery_threshold_minutes: int = 60
    stale_run_recovery_verifying_threshold_minutes: int = 1440
    # Generic uncertain-write leases; run-bound writes use stale-run recovery.
    write_recovery_scheduler_enabled: bool = False
    write_recovery_scheduler_interval_seconds: int = 120
    domain_event_relay_interval_seconds: int = 15
    domain_event_relay_batch_size: int = 50
    domain_event_relay_lease_seconds: int = 120
    domain_event_retention_days: int = 14
    # Phase 2B source lifecycle. The purge handler runs when the relay is on; it only
    # plans (writes a dry-run receipt) until SOURCE_PURGE_DRY_RUN=false.
    source_purge_dry_run: bool = True
    # Call the provider's revoke endpoint (Google, HubSpot, Slack, Salesforce) on disconnect.
    connector_provider_revoke_on_disconnect: bool = False
    # Remove indexed documents a full-sweep sync no longer finds upstream (Notion).
    source_deletion_propagation_enabled: bool = False
    # Owner switch (default false = current behaviour). When true, the pre-existing
    # knowledge syncs (Notion, Confluence, HubSpot, Zendesk, Workday; scheduled, manual,
    # webhook) and the standalone RAG worker also wait for the lifecycle prerequisites
    # in services/ingestion_interlock.py, and syncs for providers without a wired revoke
    # call are refused. New 3.0 Plus ingestion is held regardless of this switch.
    existing_ingestion_requires_lifecycle: bool = False
    # Tag agent_memories and entity_observations written from connector content with
    # source_connector_id (and source_record_ref) so a disconnect can purge them
    # (purge_connector_memories); connector-derived writes that cannot name their
    # connector are then refused. Turn on only after
    # 20261012070000_agent_memory_source_lineage.sql is applied.
    memory_source_lineage_enabled: bool = False
    # Phase 2C governance. Retention prune of indexed documents per the org's
    # sourceDataGovernance.retentionDays (daily), and retrieval-side exclusion of
    # excerpts that match prompt-injection patterns.
    knowledge_retention_prune_enabled: bool = False
    knowledge_retention_interval_seconds: int = 86400
    retrieved_content_guard_enabled: bool = False
    # Phase 2D in-process indexing pilot: only these orgs (comma-separated UUIDs), only
    # when each also opts in to customer context. Needs migration 20261012024300.
    rag_worker_pilot_enabled: bool = False
    rag_worker_pilot_org_ids: str = ""
    rag_worker_pilot_interval_seconds: int = 30
    rag_worker_pilot_max_jobs_per_tick: int = 5
    # Skip re-embedding when a document's text matches its active version.
    rag_ingest_checksum_skip_enabled: bool = False
    # Phase 2E: file provider records (HubSpot companies first) into the entity store,
    # for orgs that opted in to customer context. Ambiguous joins become proposals.
    entity_writer_enabled: bool = False
    # Phase 3 customer observations (extractor obs-v1) and their read/correct API.
    # Turn on only after scripts/eval_observations.py passes its gate.
    entity_observations_enabled: bool = False
    # Phase 4: account cards (observations, trends, behaviour) in the chat and voice context.
    entity_context_cards_enabled: bool = False
    # Phase 5 (needs migration 20261012050000): goal_id / work_object_id links on
    # work objects and agent jobs, and goal progress from linked work.
    goal_links_enabled: bool = False
    # Phase 5: AI-proposed work filed as work_objects.status='proposed' (accept/dismiss).
    work_object_proposals_enabled: bool = False
    # Close the proposal -> Play run -> goal loop: Play runs accept workObjectId /
    # businessEntityId (org-checked) and link the run to the work object; accepted
    # proposals return the Play run request (nothing starts by itself); proposals
    # inherit the Play setup's goal; work objects can be created / re-linked to a
    # goal. Goal / entity column writes also need goal_links_enabled (its migration).
    work_loop_links_enabled: bool = False
    # Phase 5: Play required_signals checked against this org's recent events.
    play_signal_evaluation_enabled: bool = False
    # Phase 5: one ranked recommendation feed (/api/recommendations/feed).
    recommendation_feed_enabled: bool = False
    # The feed shows one item per account from account health, with churn advisory
    # merged in (both bases shown when the churn model and customer language disagree).
    account_feed_unified_v1: bool = False
    # Phase 6 (needs migration 20261012060000): log checkable predictions with a subject
    # and horizon, label them from evidence, and report realized accuracy.
    ml_prediction_outcomes_enabled: bool = False
    ml_prediction_labeling_interval_seconds: int = 86400
    # Phase 6: churn training holds out the most recent outcomes instead of a random fifth.
    ml_time_split_enabled: bool = False
    # Churn training also builds an entity-feature challenger: churn customer_ids mapped
    # to org_business_entities via bindings, plus windowed observation and behaviour-signal
    # aggregates, evaluated on a time split against the 5-feature baseline. The existing
    # champion gate refuses it unless it beats the baseline by a margin on enough labels.
    churn_entity_features_enabled: bool = False
    # Outcomes reach the learners: an execution.outcome_finalized relay handler records the
    # run on its linked work object, labels workflow-run predictions and feeds verified Play
    # results to recommendation learning. Needs DOMAIN_EVENT_RELAY_ENABLED as well.
    outcome_learning_handler_enabled: bool = False
    # Phase 7: per-dimension account health (/api/entities/health), no composite score.
    account_health_enabled: bool = False
    # Phase 7: daily rule-based behaviour signals (compute_entity_behavior_signals) for orgs
    # with recent customer observations. Needs migration 20261012040000.
    entity_behavior_signals_enabled: bool = False
    entity_behavior_signals_interval_seconds: int = 86400
    # Phase 8: after the daily behaviour pass, at-risk accounts get a Play *proposal*
    # (never a run or a customer message). Also needs WORK_OBJECT_PROPOSALS_ENABLED
    # and ACCOUNT_HEALTH_ENABLED.
    account_play_proposals_enabled: bool = False
    # Storage: audit-log retention, per-org storage meter and plan quota, bring-your-own
    # file storage. All need migration 20261020081535_storage_retention_metering.sql (and its parts).
    # Audit-log retention (services/data_retention.py). 0 keeps audit_logs/audit_events
    # forever; any value is raised to the 365-day compliance floor. Orgs under a legal
    # hold (org_legal_holds) and approval/rejection rows are never deleted. Dry run only
    # counts and writes a receipt; AUDIT_RETENTION_DRY_RUN=true stops deletion.
    # On by default (owner decision 2026-10-20): 365 days, live delete after archive.
    audit_retention_days: int = 365
    audit_retention_dry_run: bool = False
    # Gzipped JSONL copy of each batch in a private Supabase Storage bucket, per org,
    # uploaded before the batch is deleted.
    audit_retention_archive_enabled: bool = True
    audit_retention_archive_bucket: str = "audit-archive"
    # Telemetry (model_calls, ai_pipeline_latency, cognitive_turn_traces); separate
    # switch, per-table floors. guardrail_events is never pruned here. Same dry run.
    telemetry_retention_days: int = 365
    audit_retention_batch_size: int = 2000
    audit_retention_max_batches_per_run: int = 500
    audit_retention_interval_seconds: int = 86400
    # Daily per-org storage snapshot (compute_org_storage_usage) and its API.
    storage_meter_enabled: bool = True
    storage_meter_interval_seconds: int = 86400
    # Plan storage quota: warn at 80%, refuse new connector syncs and uploads at 100%
    # (HTTP 402 STORAGE_QUOTA_EXCEEDED). Never deletes data. Needs a snapshot to act.
    storage_quota_enforcement_enabled: bool = True
    # Enterprise bring-your-own S3-compatible file storage. Only files move; database rows
    # (memories, chunks, embeddings) stay in Supabase.
    byo_storage_enabled: bool = True
    # Shared secret for /api/watchers/agent/signal HMAC or X-Watcher-Secret header.
    watcher_agent_webhook_secret: str | None = None
    # Write authority on the invoke spine: shadow (log missing authority), enforce, off.
    write_authority_mode: str = Field(
        default="shadow",
        validation_alias=AliasChoices("WRITE_AUTHORITY_MODE", "write_authority_mode"),
    )
    # Release 4: allow MSP parent-org members to resolve child org context (needs migration).
    msp_parent_org_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "MSP_PARENT_ORG_ENABLED", "msp_parent_org_enabled"
        ),
    )
    # Route auto-approved event-triggered runs through the durable workflow queue.
    event_trigger_use_workflow_queue: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "EVENT_TRIGGER_USE_WORKFLOW_QUEUE",
            "event_trigger_use_workflow_queue",
        ),
    )
    nexus_durable_core_handoff_enabled: bool = False
    write_invoke_idempotency_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "WRITE_INVOKE_IDEMPOTENCY_ENABLED",
            "write_invoke_idempotency_enabled",
        ),
    )
    # Requires the reviewed record_assistant_model_usage migration. The legacy
    # writer remains in place until the real-Postgres concurrency gate passes.
    assistant_billing_atomic_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "ASSISTANT_BILLING_ATOMIC_ENABLED",
            "assistant_billing_atomic_enabled",
        ),
    )
    # Route all allowance-bearing writers through the same database lock as
    # assistant model calls. Requires 20261015222156; default off until gates.
    usage_atomic_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("USAGE_ATOMIC_ENABLED", "usage_atomic_enabled"),
    )
    assistant_billing_recovery_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "ASSISTANT_BILLING_RECOVERY_ENABLED",
            "assistant_billing_recovery_enabled",
        ),
    )
    workflow_queue_fail_closed: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "WORKFLOW_QUEUE_FAIL_CLOSED",
            "workflow_queue_fail_closed",
        ),
    )
    # Memory promotion evaluation (v4). 0 disables; default 8 hours.
    memory_promotion_eval_interval_seconds: int = 28800
    # Memory expiration/decay checks (v4). 0 disables; default daily.
    memory_expiration_check_interval_seconds: int = 86400
    # In-process async agent-job worker (durable operator/agent execution).
    agent_job_worker_enabled: bool = True
    agent_job_poll_seconds: int = 5
    # Durable workflow run queue consumer (STA-94). Requires REDIS_URL.
    workflow_queue_enabled: bool = True
    workflow_queue_poll_seconds: int = 5
    # P27-06: opt-in recovery only after schema, fencing and provider acceptance.
    workflow_orphan_recovery_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "WORKFLOW_ORPHAN_RECOVERY_ENABLED", "workflow_orphan_recovery_enabled",
        ),
    )
    workflow_worker_process_isolation_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "WORKFLOW_WORKER_PROCESS_ISOLATION_ENABLED",
            "workflow_worker_process_isolation_enabled",
        ),
    )
    workflow_orphan_recovery_interval_seconds: int = 60
    workflow_orphan_stale_seconds: int = 3600
    workflow_orphan_lease_seconds: int = 600
    workflow_queue_lease_seconds: int = 60
    workflow_queue_max_delivery_attempts: int = Field(
        default=5,
        validation_alias=AliasChoices(
            "workflow_queue_max_delivery_attempts",
            "WORKFLOW_QUEUE_MAX_DELIVERY_ATTEMPTS",
        ),
    )
    # White-label custom domain CNAME target (STA-84)
    enterprise_custom_domain_cname_target: str = "cname.gravitre.app"
    # Deployment region for RLS enforcement (us|eu). Set per regional Supabase/API deployment.
    deployment_data_region: str = "us"

    # STA-271 Phase C: when false, stop writing legacy workflow_defs/workflow_runs (contract tables only).
    workflow_legacy_writes: bool = True

    # Phase 6: kill switches (default off)
    disable_execute: bool = False
    disable_connectors: bool = False
    disable_ingestion: bool = False
    # Work that starts by itself from a Freshservice ticket event (the connection's saved triggers). Off for the pilot; people start it themselves.
    freshservice_auto_start_enabled: bool = False

    # AI governance / safety (chokepoint-enforced in ModelRouter)
    # Global LLM killswitch — when true, all model_router completions are refused.
    disable_ai: bool = False
    # Review-draft generation in GenerativeAgentCoordinator calls a model only when this is on.
    # Off (default): the coordinator returns its review-ready outline and makes no model call.
    generative_review_draft_model_enabled: bool = False
    # Compliance PHI stop: a connector's PHI tag blocks its use until HIPAA mode, BAA and region are
    # in place. Tagging stays allowed; removing the tag is refused unless the owner sets this true.
    phi_connector_untag_allowed: bool = False
    # Optional Tavily API key for assistant search_web tool (STA-148) / research fallback.
    tavily_api_key: str = ""
    # Serper (google.serper.dev) — preferred low-COGS research primary when selected.
    serper_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("SERPER_API_KEY", "serper_api_key"),
    )

    # Prompt 3 Tier 1 voice — ElevenLabs TTS + Deepgram STT (optional; browser fallback).
    elevenlabs_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("ELEVENLABS_API_KEY", "elevenlabs_api_key"),
    )
    elevenlabs_tts_model: str = Field(
        default="eleven_flash_v2_5",
        validation_alias=AliasChoices("ELEVENLABS_TTS_MODEL", "elevenlabs_tts_model"),
    )
    # Operator-approved voice catalogue: comma-separated, case-sensitive provider
    # voice ids. Empty (the default) means no list has been chosen and discovery
    # is unfiltered. It only ever filters what the library offers for NEW
    # selections; saved voices and synthesis never consult it.
    voice_3_approved_voice_ids: str = Field(
        default="",
        validation_alias=AliasChoices("VOICE_3_APPROVED_VOICE_IDS", "voice_3_approved_voice_ids"),
    )
    elevenlabs_default_voice: str = Field(
        default="sarah",
        validation_alias=AliasChoices(
            "ELEVENLABS_DEFAULT_VOICE", "elevenlabs_default_voice"
        ),
    )
    elevenlabs_voice_sarah: str = Field(
        default="",
        validation_alias=AliasChoices(
            "ELEVENLABS_VOICE_SARAH", "elevenlabs_voice_sarah"
        ),
    )
    elevenlabs_voice_rachel: str = Field(
        default="",
        validation_alias=AliasChoices(
            "ELEVENLABS_VOICE_RACHEL", "elevenlabs_voice_rachel"
        ),
    )
    elevenlabs_voice_adam: str = Field(
        default="",
        validation_alias=AliasChoices("ELEVENLABS_VOICE_ADAM", "elevenlabs_voice_adam"),
    )
    elevenlabs_voice_josh: str = Field(
        default="",
        validation_alias=AliasChoices("ELEVENLABS_VOICE_JOSH", "elevenlabs_voice_josh"),
    )
    elevenlabs_voice_eric: str = Field(
        default="",
        validation_alias=AliasChoices("ELEVENLABS_VOICE_ERIC", "elevenlabs_voice_eric"),
    )
    deepgram_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("DEEPGRAM_API_KEY", "deepgram_api_key"),
    )
    deepgram_stt_model: str = Field(
        default="nova-2",
        validation_alias=AliasChoices("DEEPGRAM_STT_MODEL", "deepgram_stt_model"),
    )
    # Phase 1 Pipecat orchestration — default OFF; existing duplex remains canonical until
    # Cesar enables VOICE_PIPECAT_ENABLED after live parity checks.
    voice_pipecat_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_PIPECAT_ENABLED", "voice_pipecat_enabled"),
    )
    # Pipecat STT: flux (default) | nova3 | openai — mutation via VOICE_PIPECAT_STT.
    voice_pipecat_stt: str = Field(
        default="flux",
        validation_alias=AliasChoices("VOICE_PIPECAT_STT", "voice_pipecat_stt"),
    )
    voice_pipecat_stt_fallback_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "VOICE_PIPECAT_STT_FALLBACK_ENABLED",
            "voice_pipecat_stt_fallback_enabled",
        ),
    )
    voice_pipecat_stt_fallback: str = Field(
        default="nova3",
        validation_alias=AliasChoices(
            "VOICE_PIPECAT_STT_FALLBACK",
            "voice_pipecat_stt_fallback",
        ),
    )
    voice_pipecat_flux_eager_eot: float | None = Field(
        default=0.5,
        validation_alias=AliasChoices(
            "VOICE_PIPECAT_FLUX_EAGER_EOT",
            "voice_pipecat_flux_eager_eot",
        ),
    )
    voice_pipecat_flux_eot: float | None = Field(
        default=0.7,
        validation_alias=AliasChoices(
            "VOICE_PIPECAT_FLUX_EOT",
            "voice_pipecat_flux_eot",
        ),
    )
    # Spoken medium turns wait at most this long (ms) for the parallel retrieval
    # block; late results are dropped (services/intelligence_orchestrator.py).
    voice_medium_retrieval_budget_ms: int = 700
    # Short (few-word) transcripts below this STT confidence are not answered
    # (pipecat_voice/utterance_gate.py); 0 turns the gate off.
    voice_min_short_transcript_confidence: float = 0.45
    # Seconds of silence during an open tool call before a spoken notice
    # (pipecat_voice/voice_silence_guard.py); 0 turns it off.
    voice_slow_tool_notice_seconds: float = 4.0
    # Seconds of silence on a deep spoken turn before a short "one moment"
    # acknowledgement is spoken; 0 turns it off.
    voice_deep_ack_seconds: float = Field(
        default=0.6,
        validation_alias=AliasChoices(
            "VOICE_DEEP_ACK_SECONDS",
            "voice_deep_ack_seconds",
        ),
    )
    # HTTP Talk early plan-hold acknowledgement ("I'll show the plan first.
    # Nothing has run yet.", cached audio). On for every org by default
    # (owner decision 2026-10-20). It applies only to the comma-separated org
    # ids listed (``*`` = every org; empty = none), and the
    # sentence is spoken only after the shared safety gate (guard_spoken_turn,
    # the same guardrails text chat runs) has allowed the turn.
    voice_early_plan_ack_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "VOICE_EARLY_PLAN_ACK_ENABLED",
            "voice_early_plan_ack_enabled",
        ),
    )
    voice_early_plan_ack_org_ids: str = Field(
        default="*",
        validation_alias=AliasChoices(
            "VOICE_EARLY_PLAN_ACK_ORG_IDS",
            "voice_early_plan_ack_org_ids",
        ),
    )
    # HTTP Talk: synthesize speech for finished sentences in the background
    # while the shared engine keeps working, instead of pausing the engine on
    # each sentence's TTS round trip. Same allowlist rules as above; on for
    # every org by default. Presentation only: the engine, its inputs and its policy are
    # unchanged.
    voice_tts_overlap_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "VOICE_TTS_OVERLAP_ENABLED",
            "voice_tts_overlap_enabled",
        ),
    )
    voice_tts_overlap_org_ids: str = Field(
        default="*",
        validation_alias=AliasChoices(
            "VOICE_TTS_OVERLAP_ORG_IDS",
            "voice_tts_overlap_org_ids",
        ),
    )
    # Per-tier voice delivery: light turns a little livelier, deep turns
    # steadier (ElevenLabs stability only; no latency cost). False keeps one
    # fixed delivery for every turn.
    voice_tier_expression: bool = Field(
        default=True,
        validation_alias=AliasChoices("VOICE_TIER_EXPRESSION", "voice_tier_expression"),
    )
    # JSON object of {"written": "spoken"} aliases applied before TTS, e.g.
    # {"Gravitre": "Grav-ih-tray"}. Built-in shorthand aliases always apply.
    voice_spoken_aliases: str = Field(
        default="",
        validation_alias=AliasChoices("VOICE_SPOKEN_ALIASES", "voice_spoken_aliases"),
    )
    # Voice 3.0 Phase 1 — mic capture (default OFF until explicitly enabled).
    voice_agc_v2: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_AGC_V2", "voice_agc_v2"),
    )
    voice_mic_telemetry_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_MIC_TELEMETRY_V1", "voice_mic_telemetry_v1"
        ),
    )
    voice_preroll_v2: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_PREROLL_V2", "voice_preroll_v2"),
    )
    voice_preroll_ms: int = Field(
        default=300,
        validation_alias=AliasChoices("VOICE_PREROLL_MS", "voice_preroll_ms"),
    )
    voice_mic_selector_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_MIC_SELECTOR_V1", "voice_mic_selector_v1"),
    )
    voice_near_far_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_NEAR_FAR_V1", "voice_near_far_v1"),
    )
    # Voice 3.0 Phase 2 — echo / noise (default OFF except silent tap fix).
    voice_mic_silent_tap_v2: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "VOICE_MIC_SILENT_TAP_V2", "voice_mic_silent_tap_v2"
        ),
    )
    voice_echo_test_mode: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_ECHO_TEST_MODE", "voice_echo_test_mode"),
    )
    voice_krisp: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_KRISP", "voice_krisp"),
    )
    krisp_viva_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("KRISP_VIVA_API_KEY", "krisp_viva_api_key"),
    )
    krisp_viva_filter_model_path: str = Field(
        default="",
        validation_alias=AliasChoices(
            "KRISP_VIVA_FILTER_MODEL_PATH",
            "krisp_viva_filter_model_path",
        ),
    )
    # Voice 3.0 Phase 3 — contextual Flux keyterms + turn-mode presets (default OFF).
    voice_keyterms_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_KEYTERMS_V1", "voice_keyterms_v1"),
    )
    voice_keyterms_max: int = Field(
        default=50,
        validation_alias=AliasChoices("VOICE_KEYTERMS_MAX", "voice_keyterms_max"),
    )
    voice_flux_turn_mode: str | None = Field(
        default=None,
        validation_alias=AliasChoices("VOICE_FLUX_TURN_MODE", "voice_flux_turn_mode"),
    )
    voice_realtime_eval_lane: str = Field(
        default="A",
        validation_alias=AliasChoices(
            "VOICE_REALTIME_EVAL_LANE", "voice_realtime_eval_lane"
        ),
        description="3.0-C eval lane A/B/C. Production audio stays A regardless of B/C.",
    )
    # Voice 3.0 Phase 4 — latency tuning (default OFF).
    voice_speculative_v2: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_SPECULATIVE_V2", "voice_speculative_v2"),
    )
    voice_speculative_min_chars: int = Field(
        default=8,
        validation_alias=AliasChoices(
            "VOICE_SPECULATIVE_MIN_CHARS", "voice_speculative_min_chars"
        ),
    )
    voice_speculative_prefix_adopt: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "VOICE_SPECULATIVE_PREFIX_ADOPT",
            "voice_speculative_prefix_adopt",
        ),
    )
    voice_speculative_prefix_max_words: int = Field(
        default=3,
        validation_alias=AliasChoices(
            "VOICE_SPECULATIVE_PREFIX_MAX_WORDS",
            "voice_speculative_prefix_max_words",
        ),
    )
    # Speculative run bounds (always on, conservative): an unadopted run is
    # cancelled after this long; past the buffer caps its producer pauses.
    voice_speculative_timeout_s: float = Field(
        default=5.0,
        validation_alias=AliasChoices(
            "VOICE_SPECULATIVE_TIMEOUT_S", "voice_speculative_timeout_s"
        ),
    )
    voice_speculative_max_buffer_chars: int = Field(
        default=2000,
        validation_alias=AliasChoices(
            "VOICE_SPECULATIVE_MAX_BUFFER_CHARS",
            "voice_speculative_max_buffer_chars",
        ),
    )
    voice_speculative_max_buffer_events: int = Field(
        default=512,
        validation_alias=AliasChoices(
            "VOICE_SPECULATIVE_MAX_BUFFER_EVENTS",
            "voice_speculative_max_buffer_events",
        ),
    )
    # Retired: strict speculative adoption (versioned request revisions) is
    # always on. Kept so an existing VOICE_REQUEST_REVISIONS_V1 still parses.
    voice_request_revisions_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_REQUEST_REVISIONS_V1", "voice_request_revisions_v1"
        ),
    )
    voice_tts_chunk_v2: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_TTS_CHUNK_V2", "voice_tts_chunk_v2"),
    )
    voice_tts_chunk_min_chars: int = Field(
        default=12,
        validation_alias=AliasChoices(
            "VOICE_TTS_CHUNK_MIN_CHARS", "voice_tts_chunk_min_chars"
        ),
    )
    voice_tts_ab_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices("VOICE_TTS_AB_V1", "voice_tts_ab_v1"),
    )
    voice_tts_ab_model: str = Field(
        default="",
        validation_alias=AliasChoices("VOICE_TTS_AB_MODEL", "voice_tts_ab_model"),
    )
    # Voice 3.0 Phase 5 — spoken register and played-audio reconciliation are
    # production defaults; adaptive length remains opt-in because prior live
    # measurements showed prompt-only ceilings were not reliably obeyed.
    # Expressive TTS enabled by default for development testing. Set
    # VOICE_EXPRESSIVE_TTS_V1=false to opt out in a given environment.
    voice_expressive_tts_v1: bool = Field(
        default=True,
        validation_alias=AliasChoices("VOICE_EXPRESSIVE_TTS_V1", "voice_expressive_tts_v1"),
    )
    voice_spoken_prompt_v2: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "VOICE_SPOKEN_PROMPT_V2", "voice_spoken_prompt_v2"
        ),
    )
    voice_response_length_adapt_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_RESPONSE_LENGTH_ADAPT_V1",
            "voice_response_length_adapt_v1",
        ),
    )
    voice_played_audio_reconcile_v1: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "VOICE_PLAYED_AUDIO_RECONCILE_V1",
            "voice_played_audio_reconcile_v1",
        ),
    )
    # Meaningful interruption types on the live voice path: a backchannel keeps
    # the reply going, "explain that" pauses and answers with the task kept,
    # a correction revises the active request, "stop talking" silences speech
    # without cancelling authorized work, and "cancel it" stops pending
    # execution and reports what had already happened. Off: every non-
    # backchannel interruption stops the reply and becomes an ordinary turn.
    voice_interrupt_intents_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_INTERRUPT_INTENTS_V1",
            "voice_interrupt_intents_v1",
        ),
    )
    # Needs voice_interrupt_intents_v1. "What does that mean?" while a task is
    # running is answered as a short aside while the task keeps going: the
    # task's reply is silenced, the aside is spoken under its own reply, and
    # the task's result is spoken once afterwards (or only shown if the user
    # moved on). The aside cannot start, change or cancel work. Off: the
    # explanation waits for the task or cancels it, as before.
    voice_explain_aside_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_EXPLAIN_ASIDE_V1",
            "voice_explain_aside_v1",
        ),
    )
    # While a user turn that overlaps the bot's speech is being classified
    # (backchannel / echo / real interruption), the client is told to duck the
    # reply's audio (speech.duck) instead of playing it at full level, and to
    # restore it (speech.unduck) when the overlap turns out not to be an
    # interruption. A real interruption still cuts via speech.interrupted.
    # Off: nothing is sent and the reply plays at full level until resolved.
    # Experimental unified turn policy: bounded semantic hold for incomplete
    # interim speech while the assistant is speaking. Disabled until certified.
    voice_conversational_turn_v2: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_CONVERSATIONAL_TURN_V2",
            "voice_conversational_turn_v2",
        ),
    )
    voice_overlap_duck_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_OVERLAP_DUCK_V1",
            "voice_overlap_duck_v1",
        ),
    )
    # Hold the reply's outgoing audio the moment a local voice-activity
    # detector hears the caller start talking over it (Flux reports a start
    # only with its first interim, ~0.7 s in). The backchannel strategy's
    # words still decide: an interruption drops the held audio, anything else
    # releases it where it stopped. Needs onnxruntime (Silero); without it the
    # flag does nothing. Off: today's behaviour.
    voice_onset_hold_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_ONSET_HOLD_V1",
            "voice_onset_hold_v1",
        ),
    )
    # Low-usage prototype: unambiguous social turns are answered from the
    # Intent Gateway's phrase bank without the brain, and straightforward
    # content-only replies (rewrite, draft, explain) run on the small model
    # with a compact context. Pending approvals, actions, grounded or
    # business reads, multilingual and ambiguous turns keep today's path.
    # Off: every turn takes today's path.
    voice_low_usage_route_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_LOW_USAGE_ROUTE_V1",
            "voice_low_usage_route_v1",
        ),
    )
    # A committed final that is syntactically incomplete ("I want to check",
    # "...and the", "um") holds the turn's first spoken output for a short,
    # bounded window. If the user resumes inside it the fragment is not
    # answered: it is carried into the turn that follows. Off: the fragment
    # is answered as soon as it is committed, as before.
    voice_incomplete_turn_hold_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_INCOMPLETE_TURN_HOLD_V1",
            "voice_incomplete_turn_hold_v1",
        ),
    )
    # Length of that hold in milliseconds; capped at 700.
    voice_incomplete_turn_hold_ms: int = Field(
        default=600,
        validation_alias=AliasChoices(
            "VOICE_INCOMPLETE_TURN_HOLD_MS",
            "voice_incomplete_turn_hold_ms",
        ),
    )
    # Safety (on by default): a bare go-ahead ("yes", "send it") answering the
    # assistant's question is not acted on until it is final. The brain does
    # not start (so no approval is consumed and no write runs) for
    # voice_incomplete_turn_hold_ms; if the user resumes inside that window the
    # turn waits for what they say, and a stop, correction or request
    # ("yes... wait") replaces the go-ahead. Costs that window on such
    # confirmations only; every other turn is unaffected. Off: the go-ahead is
    # answered the moment Flux commits it, as before.
    voice_confirmation_hold_v1: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "VOICE_CONFIRMATION_HOLD_V1",
            "voice_confirmation_hold_v1",
        ),
    )
    # The browser reports how much of each reply it actually played
    # (playback.progress). On a barge-in the stored assistant message is cut to
    # the answer text that was played, mapped from played audio ms through the
    # reply's word timings, and marked as cut so the model knows the rest was not
    # heard. Without a report the server-side estimate is used, as before.
    voice_playback_grounded_history_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_PLAYBACK_GROUNDED_HISTORY_V1",
            "voice_playback_grounded_history_v1",
        ),
    )
    # Reconnect the ElevenLabs websocket when it has been idle for the expiry
    # (45 s) and is no longer open, so the next reply does not pay the connect.
    # A healthy socket is never torn down (Pipecat's keepalive holds it open).
    voice_tts_idle_refresh_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_TTS_IDLE_REFRESH_V1",
            "voice_tts_idle_refresh_v1",
        ),
    )
    # Answer-first speech: acknowledgement and tool lines are held as text and
    # spoken one at a time just before the queued audio runs out, instead of
    # all being queued ahead of the answer. When the answer is ready, lines
    # not yet spoken are dropped; a tool line is spoken only while its tool is
    # still running. The answer itself is unchanged (voice_answer_first.py).
    voice_answer_first_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_ANSWER_FIRST_V1",
            "voice_answer_first_v1",
        ),
    )
    # Goal claim gate (#638): answer text goes out a sentence at a time and a
    # sentence affirming a Goal was met, credited or is on track is dropped from
    # the transcript, speech, the aside's running answer and the stored turn.
    # The governed Goal readback is the only place Goal truth is said
    # (voice_goal_claim_gate.py). Off until the runtime owner reviews it.
    voice_goal_claim_gate_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_GOAL_CLAIM_GATE_V1",
            "voice_goal_claim_gate_v1",
        ),
    )
    # Run context assembly concurrently with the unified-turn LIVE pass instead of
    # after it. LIVE is discarded on ~48% of turns (read/connector tool defer),
    # and on a measured spoken tool turn its 3.9s stacked in front of a 4.5s
    # prepare_assistant_turn. Overlapping trades duplicate work on turns LIVE
    # does serve for ~3.5s off turns it does not.
    voice_context_overlap_v1: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VOICE_CONTEXT_OVERLAP_V1",
            "voice_context_overlap_v1",
        ),
    )
    # Optional latency-optimized spoken conversational model. Empty by default:
    # voice then inherits the standard conversational reasoning tier so text and
    # voice do not diverge in quality accidentally. Set explicitly only after a
    # measured quality/latency bake-off.
    voice_conversational_model: str = Field(
        default="",
        validation_alias=AliasChoices(
            "VOICE_CONVERSATIONAL_MODEL",
            "voice_conversational_model",
        ),
    )
    twilio_auth_token: str = Field(
        default="",
        validation_alias=AliasChoices("TWILIO_AUTH_TOKEN", "twilio_auth_token"),
    )
    twilio_default_org_id: str = Field(
        default="",
        validation_alias=AliasChoices("TWILIO_DEFAULT_ORG_ID", "twilio_default_org_id"),
    )
    twilio_account_sid: str = Field(
        default="",
        validation_alias=AliasChoices("TWILIO_ACCOUNT_SID", "twilio_account_sid"),
    )
    twilio_api_key_sid: str = Field(
        default="",
        validation_alias=AliasChoices("TWILIO_API_KEY_SID", "twilio_api_key_sid"),
    )
    twilio_api_key_secret: str = Field(
        default="",
        validation_alias=AliasChoices("TWILIO_API_KEY_SECRET", "twilio_api_key_secret"),
    )
    twilio_connect_client_id: str = Field(
        default="",
        validation_alias=AliasChoices(
            "TWILIO_CONNECT_CLIENT_ID", "twilio_connect_client_id"
        ),
    )
    twilio_connect_client_secret: str = Field(
        default="",
        validation_alias=AliasChoices(
            "TWILIO_CONNECT_CLIENT_SECRET", "twilio_connect_client_secret"
        ),
    )
    internet_research_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "INTERNET_RESEARCH_ENABLED", "internet_research_enabled"
        ),
    )
    # Internet research provider: serper | tavily | google (Grounded Generation)
    web_research_provider: str = Field(
        default="google",
        validation_alias=AliasChoices("WEB_RESEARCH_PROVIDER", "web_research_provider"),
    )
    web_research_fallback_tavily: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "WEB_RESEARCH_FALLBACK_TAVILY", "web_research_fallback_tavily"
        ),
    )
    web_research_google_model: str = Field(
        default="gemini-2.5-flash",
        validation_alias=AliasChoices(
            "WEB_RESEARCH_GOOGLE_MODEL", "web_research_google_model"
        ),
    )
    google_cloud_project: str = Field(
        default="",
        validation_alias=AliasChoices("GOOGLE_CLOUD_PROJECT", "google_cloud_project"),
    )
    google_cloud_location: str = Field(
        default="us-central1",
        validation_alias=AliasChoices("GOOGLE_CLOUD_LOCATION", "google_cloud_location"),
    )
    google_genai_use_vertexai: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "GOOGLE_GENAI_USE_VERTEXAI", "google_genai_use_vertexai"
        ),
    )
    # Hard per-org hourly circuit breaker on grounding calls (0 disables). Independent of
    # the 75% platform daily alert — prevents runaway cascade loops before humans respond.
    grounding_org_hourly_circuit_limit: int = Field(
        default=500,
        validation_alias=AliasChoices(
            "GROUNDING_ORG_HOURLY_CIRCUIT_LIMIT",
            "grounding_org_hourly_circuit_limit",
        ),
    )
    stripe_research_lookup_meter_event_name: str = Field(
        default="research_lookups_used",
        validation_alias=AliasChoices(
            "STRIPE_RESEARCH_LOOKUP_METER_EVENT_NAME",
            "stripe_research_lookup_meter_event_name",
        ),
    )
    stripe_research_lookup_metered_price_id: str = Field(
        default="",
        validation_alias=AliasChoices(
            "STRIPE_RESEARCH_LOOKUP_METERED_PRICE_ID",
            "stripe_research_lookup_metered_price_id",
        ),
    )
    stripe_voice_minutes_meter_event_name: str = Field(
        default="voice_minutes_used",
        validation_alias=AliasChoices(
            "STRIPE_VOICE_MINUTES_METER_EVENT_NAME",
            "stripe_voice_minutes_meter_event_name",
        ),
    )
    stripe_voice_minutes_metered_price_id: str = Field(
        default="",
        validation_alias=AliasChoices(
            "STRIPE_VOICE_MINUTES_METERED_PRICE_ID",
            "stripe_voice_minutes_metered_price_id",
        ),
    )
    # Browser agent for connector API gaps (read-only fetch + optional Playwright interact).
    browser_agent_enabled: bool = True
    browser_agent_interact_enabled: bool = False
    # Module B phase 2 — cross-conversation ledger recall via entity_resolution_store.
    cross_conversation_ledger_memory_enabled: bool = True
    # New dialogue-memory consent gate. Enable only after configuring the org's
    # admin-owned settings.dialogueMemory policy; missing policy fails closed.
    dialogue_memory_governance_v1: bool = False
    # Heuristic prompt-injection detection on assistant/agent user turns (audit + hardening).
    prompt_injection_detection_enabled: bool = True
    # Assistant context window + summarization (STA-146).
    assistant_context_window_tokens: int = 128_000
    assistant_context_summarize_threshold: float = 0.8
    # Per-org sliding-window rate limit for LLM calls; 0 disables the limiter.
    ai_rate_limit_per_min: int = 0
    # Hard spend gate (default ON): block LLM calls once an org's period
    # ai_credits usage reaches ai_credits_included * ai_budget_overage_multiplier.
    # Fail-open on a transient billing-lookup error (availability > strict
    # enforcement on a DB blip); the per-org rate limiter remains the hard cap.
    ai_hard_budget_enabled: bool = True
    ai_budget_overage_multiplier: float = 2.0
    # OpenAI moderation API applied to all inputs before provider calls.
    # Default: True. Set False only for internal/dev deployments where cost
    # reduction outweighs moderation need. Fails open on moderation API
    # unavailability — the request proceeds if moderation cannot be reached.
    ai_moderation_enabled: bool = True
    ai_moderation_model: str = "omni-moderation-latest"
    # Redact PII (email/SSN/card/phone) from user + retrieved content before it
    # is sent to an external AI provider.
    ai_pii_redaction_enabled: bool = True
    slack_client_id: str = ""
    slack_client_secret: str = ""
    slack_app_id: str = ""
    slack_signing_secret: str = ""
    canva_client_id: str = ""
    canva_client_secret: str = ""
    figma_client_id: str = ""
    figma_client_secret: str = ""

    # Multi-provider failover
    gemini_api_key: str = ""  # Google Gemini (GEMINI_API_KEY)
    voyage_api_key: str = ""  # Voyage AI embeddings fallback (VOYAGE_API_KEY)
    # Intelligence packs — Gravitre-managed sources (Phase 1). Humans provision on Railway.
    fred_api_key: str = ""
    fred_base_url: str = "https://api.stlouisfed.org/fred"
    sec_user_agent: str = ""  # Must identify Gravitre + contact email
    sec_base_url: str = "https://efts.sec.gov/LATEST"
    worldbank_base_url: str = "https://api.worldbank.org/v2"
    oecd_base_url: str = "https://sdmx.oecd.org/public/rest/data"
    opencorporates_api_token: str = ""
    opencorporates_base_url: str = "https://api.opencorporates.com"
    # Cesar commercial-license sign-off — code may exist; tenants blocked until true
    opencorporates_license_confirmed: bool = False
    nvd_api_key: str = ""
    nvd_base_url: str = "https://services.nvd.nist.gov/rest/json"
    cisa_kev_url: str = (
        "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
    )
    crunchbase_api_key: str = ""
    pdl_api_key: str = ""
    # True only after corpus is re-indexed with Voyage (1024-dim). See docs/voyage-reindex-runbook.md
    voyage_embedding_enabled: bool = False
    # Provider preference for the failover chain: openai | anthropic | gemini | auto
    preferred_ai_provider: str = "openai"
    # When false, only the preferred/OpenAI provider is used (no cross-provider failover).
    ai_failover_enabled: bool = True
    ai_failover_log_level: str = "warning"

    @property
    def gemini_key(self) -> str:
        """Gemini key, preferring GEMINI_API_KEY then GOOGLE_API_KEY."""
        return (self.gemini_api_key or self.google_api_key or "").strip()

    # Phase 7: policy engine defaults (0/empty = disabled)
    policy_max_steps: int = 0
    policy_max_runtime_seconds: int = 0
    policy_allowed_envs: str = ""

    @field_validator("connector_secrets_encryption_key")
    @classmethod
    def _validate_connector_secrets_key_format(cls, value: str) -> str:
        return validate_connector_secrets_encryption_key(value)

    @field_validator("write_authority_mode")
    @classmethod
    def _normalize_write_authority_mode(cls, value: str) -> str:
        normalized = str(value or "shadow").strip().lower()
        return normalized if normalized in {"shadow", "enforce", "off"} else "shadow"

    @model_validator(mode="after")
    def _validate_required_secrets(self) -> "Settings":
        env = (self.app_env or "dev").strip().lower()
        if env in {"prod", "production", "staging"}:
            missing: list[str] = []
            if not (self.openai_api_key or "").strip():
                missing.append("OPENAI_API_KEY")
            if not (self.connector_secrets_encryption_key or "").strip():
                missing.append("CONNECTOR_SECRETS_ENCRYPTION_KEY")
            if not (self.internal_api_secret or "").strip():
                missing.append("INTERNAL_API_SECRET")
            if missing:
                raise ValueError(
                    f"Missing required settings for {env}: {', '.join(missing)}"
                )
            self.public_app_url = normalize_public_url(
                self.public_app_url,
                fallback=PRODUCTION_APP_URL,
            )
            # Leave api_public_url empty when unset/legacy so OAuth uses gravitre.app/api/* proxy.
            if is_legacy_platform_host(self.api_public_url):
                self.api_public_url = ""
        elif env in {"dev", "development", "local"}:
            import os

            if os.getenv("DOMAIN_RETRIEVAL_POLICY_ENABLED") is None:
                self.domain_retrieval_policy_enabled = True
            if os.getenv("DOMAIN_ADAPTIVE_LEARNING_ENABLED") is None:
                self.domain_adaptive_learning_enabled = True
            if os.getenv("INTELLIGENCE_VISIBILITY_ENABLED") is None:
                self.intelligence_visibility_enabled = True
        return self


# ---------------------------------------------------------------------------
# Multi-provider model tiering (typed; consumed by the router/failover layer)
# ---------------------------------------------------------------------------
# complexity tier -> provider -> model id
# Ids must exist in app/services/llm_catalog.py (enforced by
# tests/services/test_llm_catalog.py). Defaults stay on ids proven against the
# production keys; newer models (GPT-6, Claude 5.x, Gemini 3.x) are explicit
# picks until a live call has confirmed the key serves them.
MODEL_TIERS: dict[str, dict[str, str]] = {
    "low": {
        "openai": "gpt-5.4-mini",
        "anthropic": "claude-haiku-4-5-20251001",
        "gemini": "gemini-2.5-flash",
    },
    "medium": {
        "openai": "gpt-5.5",
        "anthropic": "claude-sonnet-4-6",
        "gemini": "gemini-2.5-pro",
    },
    "high": {
        "openai": "gpt-5.5",
        "anthropic": "claude-sonnet-4-6",
        "gemini": "gemini-2.5-pro",
    },
    "vision": {
        "openai": "gpt-4o",
        "anthropic": "claude-sonnet-4-6",
        "gemini": "gemini-2.5-pro",
    },
}

# task-type string (TaskType value) -> complexity tier
TASK_COMPLEXITY: dict[str, str] = {
    "classification": "low",
    "intent_detection": "low",
    "summarization": "low",
    "content_generation": "medium",
    "rag_answering": "medium",
    "optimization": "medium",
    "workflow_planning": "high",
    "decision_reasoning": "high",
    "agent_debate": "high",
}


class SettingsNotConfiguredError(RuntimeError):
    def __init__(self, missing_fields: list[str]):
        self.missing_fields = missing_fields
        super().__init__(f"Missing required settings: {', '.join(missing_fields)}")


def _extract_missing_fields(exc: ValidationError) -> list[str]:
    missing: list[str] = []
    for err in exc.errors():
        if err.get("type") != "missing":
            continue
        loc = err.get("loc") or []
        if not loc:
            continue
        field = str(loc[0])
        if field not in missing:
            missing.append(field)
    return missing


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        missing_fields = _extract_missing_fields(exc)
        raise SettingsNotConfiguredError(missing_fields=missing_fields) from exc

