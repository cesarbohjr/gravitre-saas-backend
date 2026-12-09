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
- **Open, Front-owned: no isolated QA path for the phone.** `/mobile/connect` always hands the phone `environment: "production"` and the production backend. The phone has no QA profile, unlike desktop's `gravitre-qa://` profile with its own origins and keychain service. So a local or production-default run is not isolated QA proof. The fix is to give the phone the same profile rule desktop uses. It has not been started.

Acceptance evidence still required (unchanged):
- Exact iOS and Android builds.
- Securely bound sign-in.
- Rejection of invalid, reused, expired and wrong-scope requests.
- Safe storage, refresh and logout across the existing clients.
- The applicable Voice and device checks.

## What moves FRONT-007 out of Blocked

- Core: requests 1 and 2 published. Request 3 is wanted but isn't needed for the move.
- Front: the client side of 2 on web, desktop and phone, with regression tests.
- Algo: the integrated tree.
- Release owner: a phone build run on an iOS simulator or device, with the deep link and Keychain read-back observed.
- Android: secure storage still needs a Keystore-backed store, so Android sign-in lasts one launch until then.
- Front: an isolated QA profile for the phone (see Algo's findings above), and its QA build used for acceptance.
