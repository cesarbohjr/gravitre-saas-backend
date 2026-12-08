# Front-surface findings in the 43-finding register (ECO 15, DEC 20, P27 8)

Source: `docs/delivery/master-qa-remediation-register.v2.json` at the port base. **Every one of the 43 records
is owned by Core (`PR611/...`)**; none is a Front-owned finding. Seven touch code Front works in
(`apps/web`); the other 36 are backend, runtime, hosting or Voice-transport work that Front can't close.
Each record's closure criteria are the same five: source-to-caller trace with owner; bounded repair or
justified no-change; positive and negative targeted tests; independent durable consumer/provider
observation; exact-SHA CI and release/rollback evidence. The last two need hosted or production evidence,
so **no finding below is closed or certified by this work**. States are kept separate, as the Master Plan
requires: *addressed* (Front repair + tests, local), *verification-pending* (needs hosted/joined evidence),
*certified-closed* (none).

| Finding | Register state | Front work this round | Front state | What still closes it (owner) |
|---|---|---|---|---|
| **DEC-017** hosting routing (P0) | SOURCE_REPAIRED_UNMERGED_NOT_DEPLOYED | Found 3 callers still outside the repair: Voice TTS, Voice STT, OpenAPI export fell back to the function's own `localhost:8000` when deployed without `FASTAPI_BASE_URL` (OpenAPI also used the not-live `api.gravitre.app`). One resolver `serverBackendOrigin()` for all; guard test fails on any new private fallback. 5 failing-first + 5 controls. | addressed; verification-pending | Deployed-alias request trace on Vercel prod/preview (Core/Algo) |
| **DEC-016** voice routing (P0) | SOURCE_WIRING_TEST_ADDED_UNVERIFIED | The register's cited test `lib/voice-api-proxy.audit.test.ts` **had never run** (vitest collected only `__tests__/**`; 5 such files). Now collected (29 tests pass) with a meta-test against recurrence. Turn proxy: a 200 without a stream and an unreachable backend no longer pass as success/opaque 500 (now 502, named). Header-integrity tests. 2 failing-first + 3 controls. | addressed; verification-pending | Hosted NDJSON trace with real auth/org/env against the deployed backend (Core/Voice #610) |
| **DEC-015** browser voice WS (P0) | PARTIAL_ENGINEERING_IMPLEMENTED_HOSTED_VERIFICATION_PENDING | Traced. Existing tests pass (origin trust, org scoping, reconnect refusal). **No change**: three open contract questions below need Core. | verification-pending; Core questions open | (1) Default WS origin is `wss://api.gravitre.app` while the server resolver treats that host as not live: confirm which is live. (2) Access token travels in the WS query string. Core could accept a subprotocol or first-message token instead. (3) No environment in the WS URL. Core must say whether it derives the environment or Front should send it. (Core/Voice) |
| **DEC-012** workflow wiring (P0) | BOUNDED_JOINED_ACCEPTANCE_HOSTED_VERIFIED_NOT_CLOSED | Web edges (`backend-proxy`, `run-action-proxy`) now use the shared resolver path; existing routing audit tests pass (15 files, 76 tests in `__tests__/api` + topology). | addressed (web edge); verification-pending | Persisted run/outbox consumer from the actual entrypoint (Core) |
| **ECO-008 / DEC-013** hosting topology (P1) | PRODUCTION_TOPOLOGY_READONLY_PARTIAL_NOT_CLOSED | Read-only trace of `public-urls.ts`, `next.config` rewrites and the new resolver. No change justified without DNS/deploy observation. | no-change (justified); verification-pending | Bind DNS, deploy SHA, traffic and cost to an owner before retiring a host (Core/release owner) |
| **ECO-009** voice conversation (P0) | PARTIAL_ENGINEERING_IMPLEMENTED_HOSTED_VERIFICATION_PENDING | Front Voice surfaces already report Core's lifecycle honestly (earlier packages; cancel-with-uncertain-effect fix this cycle). Acoustic/duplex acceptance is Voice #610. | consumer side addressed; verification-pending | Physical/acoustic and hosted duplex evidence (Voice #610) |
| Other 36 records | various | Not Front surfaces. | not applicable to Front | Core / Voice / Nexus owners |

Summary: 0 of 43 certified-closed by Front (none can be from local evidence). 5 addressed with Front repairs
and tests (DEC-017, DEC-016, DEC-012 web edge, ECO-009 consumer side, plus the never-run test fix that
DEC-016/017 evidence depended on). DEC-015 and ECO-008/DEC-013 have Front traces recorded and wait on Core
decisions or hosted observation.
