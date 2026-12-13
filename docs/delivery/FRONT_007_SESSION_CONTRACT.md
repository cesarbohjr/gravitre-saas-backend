# FRONT-007: shared session contract across web, desktop and phone

Updated 2026-12-09. Owner: Front engineering. Core changes belong to Work Agent 1 (Core). Algo reconciles.

**FRONT-007 status: Blocked.** The Front-owned session handling is implemented and tested locally. FRONT-007 still cannot pass, for two reasons. Core has not changed the contract (requests below), and no phone build has run on a device or simulator. Nothing here is certification.

## The contract today (unchanged by Front)

1. The person is signed in on gravitre.app. The phone opens `/mobile/connect?code=XXXXXX`; desktop opens `/desktop/connect`.
2. After the person checks the code and taps Authorize, the web page calls `POST /api/auth/companion-session` (`backend/app/routers/companion_auth.py`). Core mints a separate Supabase session for that device, so each companion has its own refresh-token family.
3. The web page hands that session over in `gravitre://auth?access_token=…&refresh_token=…&expires_at=…&org_id=…&code=…&api_base=…&app_base=…`.
4. The app accepts the link only for the sign-in it started, within 5 minutes, with the same code, on its own scheme (`gravitre-qa://` for QA builds). It then keeps the tokens in the OS secure store.
5. The app renews the session with `POST /api/auth/companion-refresh`. A refused refresh signs that device out.

The phone uses the same desktop modules for steps 3–5 (`apps/desktop/src/lib/session.ts`, `api.ts`), so it has no session logic of its own.

## Front-owned requirements: what the phone does now

| Requirement | Behaviour | Test (apps/mobile/src/__tests__) | Result |
|---|---|---|---|
| Sign-in | Link accepted once, only for this phone's code and scheme. A replay after sign-in, another build's link, a wrong code or an expired code is refused, and nothing is saved. | `session-lifecycle`, `sign-in` | PASS (local) |
| Persistence | Tokens go only to the native secure store (Keychain) and count as saved only when read back. With no secure store the session lasts one launch and the screen says so. No token in localStorage or sessionStorage. | `session-lifecycle`, `session-keeper` | PASS (local) |
| Origin check on restore | **New.** A stored session is used only if its API and app origins are ones the sign-in link accepts. Any other session is deleted. This matches desktop. | `session-lifecycle` | PASS (local) |
| Refresh | A session within 90 s of expiry is renewed once through Core before the next request, and the new tokens replace the old ones in secure storage. | `session-lifecycle` | PASS (local) |
| Write order | **New.** Secure-store writes run one at a time in call order. A workspace switch racing a refresh can no longer leave an older refresh token stored last. | `session-lifecycle` | PASS (local) |
| Expiration | **New.** When Core refuses the refresh, or a request stays 401, the phone signs out, clears secure storage and says "Your session ended…". Before this change it fell back to sign-in without saying why. | `session-lifecycle` | PASS (local) |
| Sign out | Clears secure storage, any held decision and any pending sign-in code (**new**). It is not reported as an ended session. | `session-lifecycle`, `session-keeper` | PASS (local); server-side revocation needs Core (request 3) |
| Workspace switch | Only to workspaces Core lists. Environment kept; Core's profile re-read; lists dropped at once. | `workspaces` | PASS (local) |
| No tokens in logs | No token reaches the console during sign-in, refresh or sign-out. Core logs no tokens (`companion_auth.py` logs client and user id only). | `session-lifecycle` | PASS (local) |
| No tokens in URLs | **Not met.** Step 3 carries both tokens in the callback URL, for desktop and phone. | — | **BLOCKED on Core** (request 2) |
| Native deep link | `gravitre://` registered in `tauri.conf.json`. | — | NOT RUN: needs a device or simulator |

Checks run on `development` + this change:
- Phone: vitest 63/63 (8 new); `tsc -b` and `vite build` clean.
- Desktop: vitest 111/111; node tests 11/11; `tsc` clean.
- Mutation checks: five mutations were each caught by a failing test. They were no origin check on restore, unserialized writes, ended session not reported, pending code kept on sign-out, and ended session left in secure storage.

## Requests to Core (Work Agent 1, routed through Algo)

These keep Core's companion-session design: a separate session per device, renewed by `companion-refresh`. They change only how the session reaches the app, and add a way to end it. Front will not implement any of them on the client before Core publishes the contract.

1. **Accept `client: "mobile"`** in `CompanionSessionRequest` (today `Literal["desktop", "extension"]`). Without it Core refuses the phone and the page says "Your phone wasn't connected". Front does not label phone sessions as desktop to get around this.
2. **Keep tokens out of the callback URL.** Today they can appear wherever the OS or browser records the `gravitre://` URL it opened. Suggested shape, a standard PKCE-style one-time handoff:
   - the app sends a hash of a secret it keeps (the code challenge) when it opens the connect page;
   - `companion-session` returns a single-use handoff id with a short lifetime (60 s or less) instead of the tokens;
   - the link carries only the handoff id and the code;
   - the app redeems the handoff id with its secret over HTTPS and gets the tokens in the response body.

   This applies to desktop as well as the phone. Core owns the final shape.
3. **Server-side sign-out.** For example `POST /api/auth/companion-logout` with the refresh token, ending that one Supabase session. Today sign-out on a device removes only the local copy, and the refresh token stays valid until Supabase expires it.
4. **A `"mobile"` conversation surface.** `ConversationSurface` is `Literal["web","desktop","extension","voice"]`. The phone's Ask tab leaves `surface` out rather than claim to be desktop. Adding `"mobile"` lets Core tell phone conversations apart. It doesn't block the phone.
   - **Core's verification on `77d29ed71` (2026-12-10, as received from Algo):** `POST /api/conversations` returns 422 for `surface: "mobile"`. Disposable PostgreSQL rejects it with SQLSTATE 23514 (`conversations_surface_check`). NULL, web, desktop, extension and voice all round-trip. So the change needs a forward migration as well as the API. Recorded in Core checklist sequence 1177.
   - **Published to `development` as `5a254420d`** (API, migration `20261210000000_mobile_conversation_surface.sql`, PostgreSQL test). No managed migration was run. Front reads `"mobile"` from then on (desktop shows "Phone"); the phone keeps sending no surface until the release owner confirms the migration is applied and the API is released.
   - **Core candidate, private, not on `development`:** `c45a285415b0775cd427ac1c90200a4c3faf01fb` on base `77d29ed71`, handoff recorded in Core checklist sequence 1179. 23 tests passed, 0 skipped. After the migration, the route returns 201 for mobile, the four existing origins and omission. A historical NULL survives. Unknown origins are rejected by both the API and the database. Authentication, workspace context and the write guard are unchanged; surface is display metadata only.
   - **Rollout order:** (1) apply the reviewed migration, (2) release the API, (3) Front opts the phone in. Front changes nothing before (1) and (2) are published on `development`. The opt-in only changes `createConversation`; the phone still sends no `surface` on `/api/assistant/chat`, where the field is separate free-text learning metadata.

## Algo integration findings (2026-12-09, recorded as received)

Algo checked `development` `c127dd5f2` (tree `d8f2c253d`) independently, outside the Front cycle:
- Core's `POST /api/auth/companion-session` returned **422 for `client: "mobile"`** before minting anything. `desktop` and `extension` returned 200 against the same synthetic fixture. This confirms request 1.
- Core's test file passed 7/7, including the test that expects the mobile refusal. Work Agent 1 received and acknowledged the finding.
- Algo states this is not phone acceptance.

Ownership as Algo set it out:
- **Core:** admission of the client, the bound one-time exchange, issuing, refreshing and revoking sessions, and server-side workspace, environment and role authority (`backend/app/routers/companion_auth.py`).
- **Front:** the web and native handoff, a validated device callback, secure storage and the states the person sees (`apps/web/lib/companion-session.ts`, `apps/web/app/mobile/connect/page.tsx`, `apps/mobile/src/lib/sign-in.ts`, `apps/mobile/src/lib/session-keeper.ts`).

Points Front carries forward from the handoff:
- Adding `"mobile"` to Core's list of clients does **not** close FRONT-007. Session credentials must also stay out of redirects (request 2).
- Web, desktop and extension behaviour must stay as it is.
- **Front-owned gap: no isolated QA path for the phone. Implemented locally, not yet run on a device** (see "Phone QA profile" below).

Acceptance evidence still required (unchanged):
- Exact iOS and Android builds.
- Securely bound sign-in.
- Rejection of invalid, reused, expired and wrong-scope requests.
- Safe storage, refresh and logout across the existing clients.
- The applicable Voice and device checks.

## Phone QA profile (Front, same rule as desktop)

| Part | What it does | Where |
|---|---|---|
| Build profile | Production by default. `pnpm build:qa` (`vite --mode qa`) builds the QA profile from `VITE_GRAVITRE_QA_APP_BASE` and `VITE_GRAVITRE_QA_API_BASE`. These must be https and not production, or the build won't start. The rule and variables are desktop's. | `apps/mobile/src/lib/profile.ts` |
| App identity | `tauri.qa.conf.json`: `app.gravitre.mobile.qa`, "Gravitre QA", deep-link scheme `gravitre-qa`. | `apps/mobile/src-tauri/tauri.qa.conf.json` |
| Keychain | The service is the app's identifier, so production and QA never share a session. An unknown identity gets no store. | `apps/mobile/src-tauri/src/lib.rs` |
| Startup gate | Before any storage read, request or link, the app checks that its build profile matches the identifier it was packaged as. If not, it says why and stops. | `apps/mobile/src/screens/StartupGate.tsx`, `src/main.tsx` |
| Sign-in link | Each build answers only its own scheme. A QA build keeps its own origins whatever the link says. | `apps/mobile/src/lib/sign-in.ts` |
| Stored session | Each build restores only its own sessions and deletes any other. | `apps/mobile/src/lib/session-keeper.ts` |
| Web hand-back | `/mobile/connect` hands the session to `gravitre-qa://` only on a deployment with `NEXT_PUBLIC_MOBILE_CALLBACK_SCHEME=gravitre-qa`. The scheme is set per deployment, never per link, by the same rule as `/desktop/connect`. | `apps/web/lib/desktop-callback.ts`, `apps/web/app/mobile/connect/page.tsx` |

Checks:
- Phone: vitest 70/70 (7 new); `tsc -b` clean; `vite build` and `vite build --mode qa` both succeed. The QA origin appears only in the QA bundle.
- Phone Rust: `cargo test` 3/3 on Linux (1 new). The iOS-only Keychain branch doesn't compile on this host and was reviewed by reading the code.
- Desktop: vitest 111/111, node 11/11, `tsc` clean. Desktop behaviour is unchanged: the identifier list became an optional argument, and `belongsTo` is now exported.
- Web: the two affected test files pass 8/8; `tsc` and eslint on the changed files are clean.
- Mutation checks: five mutations were each caught by a failing test. They were keeper ignores the profile, link ignores the profile, QA sign-in sent to the production web app, gate renders on a mismatch, and the phone checked against desktop identifiers.

Not done here:
- A QA phone build has not run on a device or simulator: no Xcode or Android SDK in this container.
- The QA web deployment needs `NEXT_PUBLIC_MOBILE_CALLBACK_SCHEME=gravitre-qa` set by its owner. Front sets no deployment configuration.
- The production CSP allows exactly `gravitre.app`, `www.gravitre.app` and the production Railway API (CSP D-2, 2026-12-13). A QA build gets a policy naming exactly its two QA origins from `qa/qa-csp.mjs`; without it, a QA origin is blocked, so it fails closed.

## Request 2 in detail: what Front's clients need from Core (for Work Agent 1)

This is a compatibility statement from the consumer side, not a Core design: Work Agent 1 owns the final shape. It keeps today's model (a separate Supabase session per device, renewed by `companion-refresh`) and changes only how the session reaches the app. It is the standard PKCE pattern for native apps (RFC 7636, RFC 8252).

| Step | Who | What crosses | Credential in a URL? |
|---|---|---|---|
| 1 | App | Makes a random `code_verifier` and keeps it in secure storage, so it survives the app being closed while the browser is open. It opens `/mobile/connect?code=XXXXXX&code_challenge=<S256 of the verifier>` (or `/desktop/connect`). | No: the challenge is a hash |
| 2 | Web → Core | `POST /api/auth/companion-session` with the web bearer and `{client, code_challenge, code_challenge_method: "S256"}`. Core returns `{handoff_id, expires_at}` and **no tokens**. | — |
| 3 | Web → App | `gravitre://auth?handoff_id=…&code=XXXXXX&org_id=…` (`gravitre-qa://` for QA). | No: the handoff id is useless without the verifier |
| 4 | App → Core | `POST /api/auth/companion-handoff` with `{handoff_id, code_verifier, client}` over HTTPS. Core returns today's session payload (`access_token`, `refresh_token`, `expires_at`, `user_id`) in the body. | — |

What the clients rely on Core to enforce, with the answer each client needs to tell the cases apart:
- The handoff is **single use**. A second redeem is refused (for example 409). Recommended: a failed verifier also consumes it.
- The handoff **expires** within 60 s or less. Redeeming late is refused (for example 410).
- The **verifier must match** the challenge, and the **client** must match the one that started it. Otherwise refused (for example 403).
- `client: "mobile"` is admitted (request 1).
- Workspace, environment and role authority stay server-side on every request, as today. The `org_id` in the link is only a starting selection.
- Logs carry no token, handoff id or verifier. Today `companion_auth.py` logs client and user id only.

Compatibility during the change: Core could keep returning tokens when no `code_challenge` is sent, so desktop and the extension keep working until Front switches them. Once Front has switched desktop and phone, Core can refuse native clients without a challenge. The extension's flow does not use a custom-scheme callback and is out of scope unless Core says otherwise.

What Front will do once Core publishes the contract on `development`:
- Web: `/desktop/connect` and `/mobile/connect` send the challenge and hand over only the handoff id.
- Desktop and phone: make and keep the verifier, redeem the handoff, and refuse any link that still carries tokens.
- Regression tests: no token in any URL; reused, expired, wrong-verifier and wrong-client handoffs refused; QA and production isolation kept; refresh, expiry and sign-out unchanged.

Front is not building any of this before the contract is published, so there is only ever one source of authority for the session contract.

## Algo integration evidence on `d873a94` (2026-12-10)

Recorded as Algo relayed it. Front has not re-run any of it.
- Workspace isolation, rendered App: a late success and a late HTTP 403 from workspace A neither replace nor appear in workspace B.
- Core's reviewed handoff contract is private and **not published**. Its shape matches request 2:
  - the web sends `client` and an S256 challenge and gets back only `handoff_id` and `expires_at`;
  - the native app redeems over HTTPS with the original verifier and `client`;
  - a reused or expired handoff returns **410**, and a verifier or client mismatch returns **403**;
  - desktop and extension stay compatible.
- Algo replayed the Core candidate on `d873a94`. The focused auth and Front checks passed, and so did 10 disposable Redis concurrency rounds.
- No native acceptance: the current Front still uses the callback that carries tokens. Front changes it only once Core publishes the contract (see above). The client will treat 410 as "this sign-in link expired or was used, so start again" and 403 as a refusal, with no retry in either case.
- Activity: Algo reported a separate issue to Core. A backend storage failure reached the client as an empty feed rather than "unavailable". Core fixed it in `8ac6b7034` (503 "Activity feed unavailable"). Front now shows that as unavailable in both apps, never as "Nothing has run yet". After a failed refresh, the last list stays and is marked as possibly out of date.

## Phone callback cutover to Core's published handoff (2026-12-10)

Core published the handoff in `e295cdf65` (`backend/app/routers/companion_auth.py`). Front's side, as built:
- **Phone, sign-in start:** it makes a 43-character verifier (32 random bytes, base64url). The verifier goes to the Keychain as `signin_verifier`, the only other secret name the native store accepts. If the Keychain refuses it, the verifier is kept in memory for this launch. The phone then opens `/mobile/connect?code=…&code_challenge=…&code_challenge_method=S256`. Only the challenge leaves the phone.
- **Web `/mobile/connect`:** it sends `{client: "mobile", code_challenge, code_challenge_method: "S256"}` to `POST /api/auth/companion-session`. If the request has no S256 challenge, or the challenge is malformed, it sends nothing and asks the person to update the phone app. It redirects only on a well-formed `handoff_id` answer. The link is `gravitre://auth?handoff_id&code&org_id&environment&api_base&app_base`, with no token, verifier or challenge. The extension and desktop pages are unchanged.
- **Phone, link received:** the existing rules still apply: same scheme, pending sign-in, 5 minutes, same code. The pending sign-in is claimed before any await. The verifier is taken out of storage, deleted, and sent once to `POST {api}/api/auth/companion-handoff` with `{client: "mobile", handoff_id, code_verifier}`.
  - **410:** "expired or already used", start again.
  - **403:** "couldn't confirm that sign-in came from this phone", start again.
  - **Anything else, or no answer:** "didn't finish signing you in", start again.

  Nothing is retried, because a retry could only hit a spent handoff. A link that carries `access_token` or `refresh_token` is refused outright.
- Bug fixed on the way: after a refused or expired link, the sign-in screen kept showing "waiting for code". It now offers a fresh start.
- Tests:
  - phone `sign-in.test.ts` (14), run against a fake Core with the published rules;
  - an App-level end-to-end test from the "Sign in" tap to the stored session, plus the 410 and 403 screens (`session-lifecycle.test.tsx`);
  - QA redemption goes only to QA Core (`qa-profile.test.tsx`);
  - web `mobile-connect.test.tsx` (7);
  - cargo: the verifier name is reachable, and no others are.
- Mutations caught (9):
  - phone: token-link refusal, client name, 410 mapping, verifier deletion, claim-before-await, screen reset;
  - web: challenge sent, no token in link, S256 required.
- **Desktop cut over too.** The protocol is now shared between the apps, in `apps/desktop/src/lib/handoff.ts`.
  - The desktop app keeps the verifier in memory only, never on disk. If the app is restarted mid-sign-in, the waiting sign-in is dropped and a late link isn't redeemed ("lost track", start again).
  - `/desktop/connect` sends `{client: "desktop", code_challenge, code_challenge_method: "S256"}`. If the request has no S256 challenge, it sends nothing and asks the person to update the app. The link carries only `handoff_id`.
  - Both apps refuse a link that carries a token. Desktop tells the person the link came from an older page.
  - `createCompanionSession` (tokens straight in the answer) is now typed for the browser extension only. The extension gets them through `chrome.runtime.sendMessage`, never a URL.
  - Tests: desktop `sign-in-handoff.test.tsx` (5, app-level), web `desktop-connect.test.tsx` (4), and the parser tests moved to the handoff link.
  - Mutations caught (11): token-link refusal, client name, claim-before-await, screen reset, verifier taken once, dropping a waiting sign-in after a restart, 403 mapping, no token in the web link, S256 required.
- **Server-side sign-out:** both apps now call `/api/auth/companion-logout`, using `revokeOnCore` in `apps/desktop/src/lib/session.ts`. The order is fixed: the device forgets the session first (Keychain or OS store, web storage, in-memory state), and only then asks Core once, with the access token it held at sign-out.
  - The request isn't retried, and a second sign-out click sends nothing more.
  - If Core can't be reached, the device is still signed out. The refresh tokens then stay valid on Core until they expire.
  - A 401 means Core had already ended the session.

## Device verification (2026-12-09)

No iOS or Android run is possible from the engineering container: there is no Xcode, Android SDK, simulator or device, and no machine of Cesar's is connected to this session. The flows need an iOS build (production and QA profiles) on a simulator or device, and an Android build on an emulator or device. On each:
- sign-in through the browser and the deep link;
- the link refused when reused, expired, for a wrong code or from the other build's scheme;
- session kept after a relaunch (iOS Keychain; Android only after Keystore storage lands);
- refresh, an expired session, and sign-out;
- workspace switching.

## What moves FRONT-007 out of Blocked

- Core: requests 1, 2 and 3 published (`e295cdf65`, done). Front calls all three: phone `8223da7a0`, desktop `604c1c22d`, sign-out `24858d22b`.
- Core, open and non-blocking: request 4, a `"mobile"` conversation origin. Core published it on `development` as `5a254420d` (API + migration, not applied to any managed database). Front reads it. Order: migration, then API, then the Front opt-in. The phone sends no surface until then.
- Algo: the integrated tree.
- Release owner: a phone build run on an iOS simulator or device, with the deep link and Keychain read-back observed.
- Android: secure storage still needs a Keystore-backed store, so Android sign-in lasts one launch until then.
- Front: the phone QA profile is implemented. Release owner: its QA build run on a device or simulator for acceptance, with the QA web deployment set to `gravitre-qa`.
