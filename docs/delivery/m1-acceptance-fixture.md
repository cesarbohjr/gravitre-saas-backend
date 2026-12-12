# M1 acceptance fixture and contract (Core → Platform Integration)

Provider-free. For the disposable stack only. Fixture results are not a certification.

## What Core hands over

| Piece | Path | What it is |
|---|---|---|
| Nango + Freshservice stand-in | `backend/tests/e2e/nango_freshservice_fixture_server.py` | Loopback HTTP server. The backend reaches it through the existing `NANGO_API_BASE_URL` setting. No product flag. |
| Provider response fixtures | `backend/tests/services/fixtures/freshservice/{ticket_view,ticket_activities,nango_connection}.json` | Documented-shape bodies, values synthetic. Each file's `_source` says what was and wasn't verified. |
| Self-test of the stand-in | `backend/tests/e2e/test_nango_freshservice_fixture.py` | Real managed-auth router (uvicorn), signed webhook, availability, pre-write binding and executor over HTTP. |
| Pre-write binding on the write spine | `backend/tests/db/test_freshservice_prewrite_binding_pg.py` | Verified, account moved, ticket moved, tenant moved. |
| Receipt and restart contract | `backend/tests/db/test_receipt_finalization_restart_pg.py` | A lost or late settle, restart, reconciliation and replay. |
| Receipt to independent credit | `backend/tests/db/test_objective_freshservice_receipt_pg.py` | One receipt, then credit only after measurement, stable after replay. |

## Disposable configuration

Start the stand-in, then the backend, with disposable keys only:

```
python backend/tests/e2e/nango_freshservice_fixture_server.py --port 18555 \
  --secret "$NANGO_SECRET_KEY" --signing-key "$NANGO_WEBHOOK_SIGNING_KEY" \
  --webhook-url http://127.0.0.1:<api-port>/api/connectors/managed-auth/webhook/nango
NANGO_API_BASE_URL=http://127.0.0.1:18555 NANGO_SECRET_KEY=... NANGO_WEBHOOK_SIGNING_KEY=... <backend>
```

The stand-in binds to 127.0.0.1, refuses a wrong bearer key (401) and an unknown connection (404), and never sees a provider credential.

## Journey, mapped to registered routes

| # | Step | Route or mechanism | Status |
|---|---|---|---|
| 1 | MSP client workspace, owner, environment | Integration's existing signed-in setup | Core parts 1–2 landed |
| 2 | Connect Freshservice | `POST /api/connectors/managed-auth/freshservice/session` with `connectionConfig: {subdomain}`, then the user finishes Nango Connect (`POST /_fixture/authorize {token}` on the stand-in), then the signed webhook | Supported. Freshservice is admitted through Nango's hosted credential entry; the API key is entered in Nango, never in Gravitre. The new connector is pinned to the entered subdomain (`freshservice_subdomain`), and a reconnect never replaces that pin. Other BASIC providers stay refused. |
| 3 | Pin workspace and client | `PATCH /api/connectors/{id}` with `config: {freshservice_workspace_id, freshservice_client_id}` (the subdomain pin was set in step 2) | Supported. These keys survive `customer_connector_config`; `managed_*` and `auth_provider` are stripped. The pins are customer-asserted and checked against the provider before every write. |
| 4 | Readiness | Play readiness / install-check through `connected_vendors` → `connector_availability_service` | Requires a bound managed connection. A config-only row is not executable. Readiness is cached for 20 s per process; see note 2. |
| 5 | Active definition | Marketplace install of `msp3-play-sla-rescue` (system-managed version) | Needs no `versioning` entitlement, so Node plan policy is unchanged. Install-check needs the executable Freshservice connection from step 2. |
| 6 | Objective confirmation | Objective confirm → `_core_objective_binding` sealed on the prepared run | Refused (`clarification_required`) without a valid `freshservice_subdomain` pin. |
| 7 | Separate review | `POST /api/workflows/runs/{id}/approve` | The requester gets 403 `reason=requester`; a distinct eligible reviewer gets 200. |
| 7a | Evidence reads (steps 0–1) | Worker → `invoke_tool` | Stand-in serves `GET /api/v2/tickets/{id}` (step 0, `ticket_view.json`) and `GET /api/v2/tickets/{id}/activities` (step 1, the fixed synthetic `ticket_activities.json`). Both are recorded in `reads`, neither writes. Step 2 (analysis) makes no provider call. |
| 8 | Governed write | Worker → `invoke_tool` | Stand-in sees `GET /api/v2/tickets/{id}` then exactly one `PUT`. |
| 9 | Independent outcome | ACTIONED → Outcome Pack measurement | The measurement reader is owned by #643. Core's evidence uses a fixture SLA reader. |

## Freshservice connect contract (Front and Integration)

Landed on `development` at `b3b7ca1a8`. Use this commit, not the earlier `f84a02c1` candidate.

- **Catalog:** `GET /api/connectors/managed-auth/catalog` → the `freshservice` entry has `authMode: "BASIC"`, `available: true` once Nango's integration is set up, and `inputFields: [{key: "subdomain", label: "Freshservice subdomain", required: true, pattern: "^[a-z0-9_-]+$", example: "subdomain"}]`. No other BASIC provider is `available`.
- **Session:** `POST /api/connectors/managed-auth/freshservice/session` with `{name, connectorId?, connectionConfig: {subdomain}}`, admin only.
  - 400 if the subdomain is missing, invalid, or comes with any extra field (for example a credential).
  - 503 if Nango or its integration isn't set up.
  - 200 returns `{connectorId, sessionToken, attemptId, integrationId: "freshservice", reconnect, connectionConfig: {subdomain}, expiresAt}`.
- **Credential entry:** in Nango's hosted Connect UI only. Gravitre never shows a credentials form and never receives the API key. The key does come back on Nango's connection read inside connector code, and is proven not to appear in any response, stored row, audit event, refusal or log.
- **Confirmation:** the signed `auth` webhook is authoritative. Poll `GET /api/connectors/managed-auth/{connectorId}/status` until `connected` is true and `confirmedAttemptId` equals the session's `attemptId`. SDK events are only a prompt to poll.
- **Account pin:** the first session pins `freshservice_subdomain` to the entered subdomain, and it is never replaced. Reconnecting to another account succeeds at Nango, but every governed write is then refused (`freshservice_binding_account`). UI copy should say the account can't be switched for this connector.
- **Readiness:** executable only after the webhook binds `managed_connection_id` and status is `active`. A pending or config-only row is not executable. Readiness can lag up to 20 s per process after connecting.
- **States:** the UI should show
  - pending: session started, no matching webhook yet;
  - connected/verified: status confirmed for this attempt;
  - refused: a 400/503 from the session route, or the binding refusal codes on a governed write.

## Expected readback after step 8 (one run `RUN`)

```sql
-- exactly one durable receipt for the run
SELECT count(*), min(status), bool_and(dispatch_committed_at IS NOT NULL),
       bool_and(dispatch_claim_generation = claim_generation)
FROM write_invoke_idempotency WHERE authority_run_id = :RUN;
-- → 1, 'completed', true, true
```

- Stand-in: `GET /_fixture/state` → `writes` has exactly one `{ticket_id, body: {"status": <sealed status>}}` on the bound `connection_id`. `reads` entries are `{connection_id, ticket_id, resource}` with `resource` `ticket` or `activities`. For one run expect, in order: the step-0 ticket read, the step-1 activities read, then the pre-write ticket read.
- Before measurement: no `VERIFIED SUCCESS` row and no Objective credit. The ACTIONED row has `metadata.objective_credit_basis = 'durable_receipt'` and `metadata.governed_receipt.receiptId` equal to the receipt `id`.
- After measurement: one credit for `tickets_resolved_within_sla` on the same run.

## Restart invariant (part 5)

- Restarting the worker for the same run gets `claim_approved_autonomous_write → replay`. The stand-in's `writes` count is unchanged, and the receipt `id` and the credit are unchanged.
- If the provider applied the write but the receipt wasn't settled, the first worker reports failure. A restart is then blocked (while the lease is live, and as `uncertain` after it lapses), with no second write.
  - Runtime reconciliation reads the ticket back and settles the same receipt as `completed` with `result.settlement = 'reconciliation'`. Settlement is final.
  - After #644 lands, an unsettled receipt stays `in_progress` until its lease lapses (default 300 s) before a restart marks it `uncertain`. Expect that delay; it is not a duplicate.

## Refusal cases

Move provider state after approval with `POST /_fixture/mutate`. In every case: no `PUT` and no `commit_run_write_dispatch`; the receipt is `failed`, not `uncertain`.

| Change | Expected refusal |
|---|---|
| `{"subdomain": "other-msp"}` | `freshservice_binding_account` |
| `{"ticket": {"workspace_id": 8}}` | `freshservice_binding_ticket` |
| `{"tags": {"connector_id": "<other>"}}` | `freshservice_binding_tenant` |

## Labeled gaps (not invented, not worked around)

1. **Freshservice connect (resolved on the API, Web pending).**
   - `managed_setup.HOSTED_CREDENTIAL_ENTRY = {"freshservice"}` admits Freshservice, a `BASIC` Nango provider, through Nango's hosted credential entry. Every other non-interactive provider stays refused, and the per-integration setup checks still apply.
   - `managed_oauth_inputs` declares `subdomain`, matching Nango's `providers.yaml` (`^[a-z0-9_-]+$`).
   - The Web client still refuses BASIC providers by design (`apps/web/lib/managed-connector-auth.ts`, Front's lane). Opening Nango's hosted Connect UI for Freshservice there is handed to Front. The disposable API journey does not need it.
   - Integration must not mark a config-only row ready or write `managed_connection_id` directly.
2. **Readiness cache.** `connection_health` caches auth status for 20 s per process, and the webhook doesn't invalidate it. A readiness read within 20 s of connecting, on the same process, can still say not executable (fails closed).
3. **Provider fields not re-verified here:**
   - Freshservice ticket `client_id`.
   - The ticket-activities envelope (`activities[]` with `actor {id, name}`, `content`, `sub_contents`, `created_at`). It matches two published clients (tap-freshservice 0.12.0, mcp-freshservice 2.1.0), not Freshservice's own docs. The type of `sub_contents` is unverified (the tap types it as a string, the fixture uses a list of strings). Gravitre passes the envelope through and reads no field of it.
   - Nango connect-session response fields beyond `data.token` and `expires_at`.
   - Nango auth-webhook fields beyond those the handler reads (`type`, `operation`, `success`, `connectionId`, `providerConfigKey`, `tags`).
   - The stand-in's error bodies, which are not modeled.
4. **Node plan.** User-authored workflow versions stay 403 on Node by policy. This contract uses the system-managed Marketplace version, not an entitlement change.
5. **Live acceptance.** Nothing here touches a real Nango or Freshservice account. Live provider acceptance is separate.
