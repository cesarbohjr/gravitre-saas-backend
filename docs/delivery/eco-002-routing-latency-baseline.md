# ECO-002 — restored bounded routing latency qualification

Status: **local bounded tests passed; exact development hosted qualification pending; live baseline NOT COLLECTED; no optimization or finding certification**.

Parent development `cbe45a75bcc9616de493ca10a61d5e34663f6e01`. The earlier register points to an absent instrumentation/test/report path. Rebuild only the missing measurement and regression on the current canonical router. No new scheduler, parallel path, authority, connector scope, production setting, deployment, data access or paid inference.

## Source scope and dependency order

`backend/app/services/intelligence_router.py::IntelligenceRouter.route` is the measured path. Current source references include `backend/app/routers/intelligence_engine.py` request route and `backend/app/plays/prospecting_agent.py`'s canonical router dependency. Agent/Voice callers consume shared intelligence evidence and have other execution paths; these source references are **not** proof of actual deployed caller activity or full cross-surface parity.

`backend/app/services/routing_stage_metrics.py::ROUTE_STAGE_DEPENDENCIES` is the static partial-order inventory of this function. The normal path begins overview policy → dialogue settings → sentiment → understanding → classification → query cluster → clarification. The clarification branch may exit. Continuing requests assemble context, optionally evaluate action risk, select dialogue policy (another possible clarification exit), select a model, run established enrichments, bind strategy, choose execution or knowledge path, optionally refine/debate, then guidance, presentation and optional visibility. Route-total spans the whole call. Optional/exclusive predecessors are explicitly marked; do not sum nested durations or infer safe concurrency from adjacency. Existing internal enrichment concurrency is unchanged.

16 existing awaits and four synchronous blocks were instrumented. Removing only timing wrappers and decorator produces the exact predecessor route AST. Existing context timing shares the fail-open elapsed-time observer; no collector failure, exception or cancellation grants authority or suppresses a denial. Stage labels and outcomes are fixed; the route flag `ECO002_ROUTING_LATENCY_TRACE` defaults off and is **not enabled here**. There is no new tenant/customer identifier, prompt, correlation key, or content in the stage labels or bounded log message. Existing Prometheus collector is `gravitre_intelligence_route_stage_duration_seconds`.

## Report and qualification

Use a separately authorized, appropriately redacted source capture. The existing-report replacement consumes only already-provided local text/JSON log samples, no network:

```bash
cd backend
PYTHONPATH=. python scripts/eco002_route_stage_latency_report.py path/to/route-samples.log --output path/to/route-report.json
```

The report parses only established stage/outcome/numeric durations, rejects malformed, unknown or nonfinite values without exporting identity fields, and uses the existing nearest-rank/coverage policy (5 valid observations for p50, 20 for p95). It separates success, failure and cancellation, reports sample counts and null when insufficient, and explicitly refuses optimization or live-baseline certification. Local regression covered disabled and enabled routes, early clarification, risk denial, action vs knowledge choice, failure/cancellation/collector failure, exact fixed stage labels and graph, original ECO-003 cancellation semantics, malformed/privacy-safe report and empty baseline. Eight actual extracted-route/observer tests and two report checks passed in a local source mirror with fixture boundaries; hosted test executes against the real imported router and existing code. Preserved original ownership, independent provider evidence, deployed performance, parity, rollback and owner approval gates. This does not close ECO-001/ECO-002, authorize parallelization, or measure physical Voice p95.
