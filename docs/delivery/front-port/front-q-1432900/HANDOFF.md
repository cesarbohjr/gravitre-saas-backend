# Front milestone handoff: front-q-1432900

**Status: Front work delivered and verified locally. M1, M2 and M3 are not claimed.**
- No push, deployment, hosted sign-in, migration, signing, distribution, live provider, customer data or production learning took place.
- Automatic continuation stays off.
- `fee2a2b` stays pinned and no new lineage was made.
- FRONT-007 native mobile stays postlaunch; responsive web stays prelaunch.

## Identity

| | Commit | Tree |
|---|---|---|
| Base | `5b8828b48e3c9711775d810fafdb7da2be269161` | `afc8ec974b1212f8780c8ce4318f71f21e692030` |
| Head | `1432900c19fb314f96f75859db007981bc853b4e` | `cecaf02038372d7e5f3149570464ca1f262bea17` |

**Retained review `655382e86075f2a98f5c16459f1e8657a199daa9`** (tree `d4699dd9920091afe443c9bb11a5b8e4ab32446e`) can't be fetched from this environment, so nothing here is compared with it.

**Package:** `code/` contains:
- `patches/0001…0006`;
- `combined.diff`;
- the bundle `gravitre-front-5b8828b-to-1432900.bundle` (ref `front/q-1432900`);
- `ordered-commits.txt`;
- `files.sha256`, with pre- and post-image SHA-256 for all 30 changed files;
- `verify.sh`, `check-preimages.sh` and `SHA256SUMS`.

`verify.sh` was run on a clone holding **only the base commit**, and every check passed:
- checksums, base tree, bundle prerequisite, head and tree;
- 6 commits in order, only Front paths changed;
- 30 pre-images, the patch tree, and 30 post-images.

The log is `verify-base-only.txt`.

## Commits in replay order

Every commit applies alone on 5b8828b48 except where a dependency is named below.

| # | Commit | Subject | Depends on |
|---|---|---|---|
| 1 | `c96316b0474993be3fa6a40866ac1752f2fbcf97` | M1 harness: require scope-bound captures for every stage | — |
| 2 | `5d5172a6f7e5748ec388d874b986a8284ad51743` | DEC-016: a Voice turn stream that closes before its first byte is unavailable | — |
| 3 | `7682d38a5efee5bbd90f57c9bc98ed7e2a14fbe2` | Push-hold journey: start the focus window at the page's read after reload | — |
| 4 | `0a7b34bf64f54823765533b1ca5a6d73e7d00e79` | Push: a later delivery time from Core doesn't release a held push | Replay after 3 (see note) |
| 5 | `31ecfd59646848c11d8ec4e3c36af72a71060edb` | Desktop: a QA build is a separate app, and macOS keeps the microphone | — |
| 6 | `1432900c19fb314f96f75859db007981bc853b4e` | Desktop QA build: its own binary name, so it installs beside production | 5 |

**Note on commit 4.** Git applies it cleanly alone, but its new rendered test relies on commit 3's wait. Replay it after 3.

**Commit 1 delivers the harness correction separately, as the directive asks.** It touches only:
- `apps/web/lib/m1-consumer-view.ts`;
- its test file;
- Algo's fixture directory.

**Rollback.** Revert in reverse order (`git revert 1432900c1 31ecfd596 0a7b34bf6 7682d38a5 5d5172a6f c96316b04`), or reset to 5b8828b48. No migration or data is involved.

## Pre/post SHA-256 per changed file

The full 64-character hashes are in `code/files.sha256`. "absent" means the file is new.

| File | Pre | Post |
|---|---|---|
| `apps/desktop/src-tauri/Entitlements.plist` | absent | c0e6b8c63ea5d8f8… |
| `apps/desktop/src-tauri/src/lib.rs` | ced50309d50c5895… | 32f8a511e12b822e… |
| `apps/desktop/src-tauri/src/secrets.rs` | absent | 7d9311333ef1648a… |
| `apps/desktop/src-tauri/tauri.conf.json` | 8b90fecc00eac9f5… | def00bd9183a3dd4… |
| `apps/desktop/src-tauri/tauri.qa.conf.json` | absent | 8cb62418506a3d30… |
| `apps/desktop/src/App.tsx` | 77a9af31c2ce3f92… | 6fca8bc7671b1dd6… |
| `apps/desktop/src/__tests__/qa-profile.test.ts` | absent | c6bae47f4ccc473f… |
| `apps/desktop/src/lib/api.ts` | 4245fad165222489… | 71a097d7cb1c63dd… |
| `apps/desktop/src/lib/profile.ts` | absent | 2607fff959fff0a9… |
| `apps/desktop/src/lib/session.ts` | dcdcb2dc527d3a64… | 1f30bc216a878afa… |
| `apps/desktop/src/views/SignIn.tsx` | 0bf7692bd262038f… | 61afee5ac7aad346… |
| `apps/web/__tests__/api/dec016-voice-turn-stream.test.ts` | absent | 1c6b610494ca52b0… |
| `apps/web/__tests__/fixtures/m1-pipecat-2691874/FRONT-NOTE.md` | absent | 78ed9c0d0ca12f42… |
| `apps/web/__tests__/fixtures/m1-pipecat-2691874/README.md` | absent | 10f20367dc9a407a… |
| `apps/web/__tests__/fixtures/m1-pipecat-2691874/SHA256SUMS` | absent | 718f0dd6d8128d4b… |
| `apps/web/__tests__/fixtures/m1-pipecat-2691874/goal-http.json` | absent | fe6db9c3413f45b3… |
| `apps/web/__tests__/fixtures/m1-pipecat-2691874/identity-comparison.json` | absent | 3e755d36130ed31c… |
| `apps/web/__tests__/fixtures/m1-pipecat-2691874/voice-front-dto.json` | absent | 07ebfcc90b835b73… |
| `apps/web/__tests__/gravitre/assignment-read-and-push.test.tsx` | 2c05804581c4d04d… | ee990235eedd7008… |
| `apps/web/__tests__/gravitre/m1-same-run.test.ts` | absent | d4bd73d6bcad44bd… |
| `apps/web/__tests__/lib/assignment-push-hold.test.ts` | 50a1e330b04fee0c… | 56c7fb3bf0154b3a… |
| `apps/web/__tests__/lib/desktop-callback.test.ts` | absent | 9816691096b96b18… |
| `apps/web/app/(app)/assignments/[id]/page.tsx` | 0013ed0c2e31e683… | b90c5f470d72f111… |
| `apps/web/app/api/voice/session/turn/route.ts` | 03c8598af0646c6f… | 0704a53d4e2706cf… |
| `apps/web/app/desktop/connect/page.tsx` | 880ed2b6ac71bdc8… | 3659e79f1bb6c84b… |
| `apps/web/lib/assignments/push-hold.ts` | 175c288586772806… | fadd9dd5adcbb5bb… |
| `apps/web/lib/desktop-callback.ts` | absent | 065d2d2128d096c8… |
| `apps/web/lib/m1-consumer-view.ts` | 83d599bcbc1ace28… | ddbf9ea55f59a926… |
| `e2e/front-journey/assignment-push-hold.spec.ts` | fbc58ca323d96413… | be009e06147748ad… |
| `e2e/front-journey/assignment-read-push.spec.ts` | db6d58732790b1d8… | 5778dff839a26b4f… |

## What each commit does, with red/green evidence

### 1. M1 harness fails closed (P0 #1)

`m1-consumer-view.ts` now requires a separate, authenticated, scope-bound capture for each stage:
- **before measurement**;
- **after attestation**;
- **after replay**.

How each capture is checked:
- Each capture carries its own workspace, environment, Goal and run.
- **Every accepted path** is checked: task state, execute response and Voice readout.
- Conflicting run IDs are rejected.
- A missing stage is reported by name.
- A capture reused for another stage is rejected.
- Wrong-scope answers stay **expected refusals**. They aren't passes and they aren't failures.

| Control | Result |
|---|---|
| Task-state answer with the right run but the wrong workspace | **Red** on base and on the held version (it returned no violation). **Green** at head. |
| One post-measurement Voice answer standing in for every stage | **Red** on base and held. **Green** at head. |
| Positive control: three distinct, matching captures | Passes |
| `m1-same-run.test.ts` | 15 tests. Base: 12 failed, 3 passed (`q1-red-base.txt`). Held: 12 failed, 3 passed (`q1-red-held.txt`). Head: with `m1-consumer-view.test`, 25 passed and 1 skipped (`q1-green.txt`). The skip is the `M1_JOINED_FIXTURE` test, which waits for the joined capture. |

### 2. DEC-016 stream proxy (P0 #3)

**Route:** `apps/web/app/api/voice/session/turn/route.ts`.

How the route now behaves:
- The route reads the upstream until the first non-empty chunk.
- If the stream ends or errors before that chunk arrives, the route answers **502 "Voice service unavailable"**.
- Otherwise it streams the first chunk, then the rest from the same reader, so **no chunk is dropped**.
- A client abort cancels the upstream.
- A thrown fetch returns 502.
- A non-ok upstream keeps its status and detail.
- **There is no retry.**

The test uses a real `node:http` loopback server and runs 8 cases:
- an empty 200;
- an error before the first byte;
- the first NDJSON chunk kept, followed by later chunks;
- a status pass-through;
- an unreachable upstream;
- an abort;
- exactly one upstream request.

Results:
- Red on base: 4 of 8 fail (`q2-red.txt`).
- Red on the held a2c5cec7c: 3 of 8 fail (`q2-red-held-a2c5cec.txt`).
- Green: 8 of 8, three times in a row (`q2-green-3x.txt`).

### 3 and 4. Push: test readiness and "a later delivery isn't reconciliation" (P0 #3)

**Diagnosis of the two "older or equivalent delivery time" failures.** These were **test readiness, not a product fault**.
- SWR's 5 s focus throttle counts from the page's last read.
- After a reload, the test started its 5 s window before the page's read had landed.
- The window was therefore at or just under the 5 s boundary.

| Server | Gap between read and focus | Revalidated? |
|---|---|---|
| Production server, old timing | 5375–5418 ms | Always |
| Production server, new timing | 5502 ms | Always |
| Dev server, old timing (kept for the record) | 4768–5053 ms | Missed once |

Commit 3 waits for exactly one read before starting the window. Evidence: `q3-focus-diag.txt` (production) and `INVALID-dev-server-runs/` (dev server).

**Product fix (commit 4).** A newer delivery timestamp from Core is **not** proof that this attempt was delivered.
- A stored hold now stays held whatever delivery time Core reports.
- The page shows the later delivery only as information:
  > Gravitre recorded a delivery to … on …. It can't tell whether that was this push.
- Only Core's own answer to the push request clears the hold.
- The release effect was removed.
- **Durable reconciliation stays with Core.**

| Evidence | Result |
|---|---|
| Unit tests | 7, of which 2 are red on the previous source (`q3-unit-red.txt`) and all 7 green at head (`q3-unit-green.txt`) |
| Page test | Updated |
| New rendered test | A second tab and a reload show the later delivery, keep the hold, and send zero POSTs |

### 5 and 6. Desktop distribution prep (P1 FRONT-006)

**macOS entitlements**
- `Entitlements.plist` adds `com.apple.security.device.audio-input`.
- `tauri.conf.json` sets `hardenedRuntime: true` and points to the entitlements file.

**QA profile** (`tauri.qa.conf.json`, used as `tauri build --config src-tauri/tauri.qa.conf.json`):

| Setting | QA value |
|---|---|
| Product name | Gravitre QA |
| Identifier | `app.gravitre.desktop.qa` |
| Binary | `gravitre-desktop-qa` |
| Deep-link scheme | `gravitre-qa` |
| Updater artifacts | Off |

**Fails closed**
- The QA build requires https QA origins (`VITE_GRAVITRE_QA_APP_BASE` and `VITE_GRAVITRE_QA_API_BASE`) that are **not** production.
- If they are missing or point at production, sign-in shows "This build can't sign in" and there is no production fallback.

**Cross-rejection**
- The production app refuses `gravitre-qa://` links, and the QA app refuses `gravitre://` links.
- Keychain entries are keyed by the app identifier, and only the two known identifiers are accepted (3 cargo tests).
- The web `/desktop/connect` returns to `gravitre-qa` only when `NEXT_PUBLIC_DESKTOP_CALLBACK_SCHEME` is exactly that value.

**Red/green**
- Red: the new test file can't load on the previous source (`q5-red.txt`).
- Green: desktop vitest 81/81, node tests 5/5 and `tsc -b` at head (`q7-desktop-*-at-head.txt`); cargo 3/3 (`q5-cargo.txt`).
- `q6-desktop-node-BEFORE-FIX-crash.txt` is the crash that led to the defensive `import.meta.env` read folded into commit 5. It is kept for the record.

**Unsigned Linux artifacts from head**, built with `tauri build`. These are identity checks only, not a distribution.

| Artifact | SHA-256 | Package / binary / scheme |
|---|---|---|
| `prod/Gravitre_0.4.1_amd64.deb` | `961a2cb4a51f765025c7c73c1a342b2d811da9bb2f28c1568c041999fd6b51f3` | `gravitre`, `/usr/bin/gravitre-desktop`, `x-scheme-handler/gravitre` |
| `qa/Gravitre-QA_0.4.1_amd64.deb` | `0dae83a7be0ee941164ec198fd8e9cb8674945b1ba8d1620d0533dbd99e419ac` | `gravitre-qa`, `/usr/bin/gravitre-desktop-qa`, `x-scheme-handler/gravitre-qa` |

The QA .deb was built with placeholder QA origins (`qa.gravitre.app`, `gravitre-saas-backend-qa.up.railway.app`). Those are not real hosts. Windows `.msi`/`.exe` and macOS `.dmg` can't be built here.

## Accessibility and layout (P1 FRONT-001..005)

The audit (`q4-audit.txt`) ran against the production build:
- **12 routes × 4 personas × 2 viewports = 96 combinations, all passing.**
- It checked accessible names, target size, the visible focus indicator, one h1 per page, and no sideways scroll.

It found **no confirmed defect**, so there is no before/after code change this round. Each flag was investigated and recorded as a false positive:
- **Sidebar mark:** `role="img"` with `aria-label="Gravitre"`, so the link has a name.
- **The 19 px "All" tab:** passes WCAG 2.5.8 under the spacing exception.
- **Inputs without a visible ring:** the focus ring is drawn on the wrapper by `:focus-within` (border rgb(228,228,223) → rgb(8,122,81) plus a 4 px ring). The `q4-focus-before-*.png` shots show it.
- **Missing h1:** a timing artifact that didn't recur in 12 repeats.

**Not run:** WebKit, Firefox and screen readers.

## Exact-build verification

All of these ran at head, or on a commit with the identical web tree.

| Check | Result | Log |
|---|---|---|
| Web `tsc` | exit 0 | `q6-web-tsc.txt` |
| Web `eslint .` | 0 errors (older warnings only) | `q6-web-eslint.txt` |
| Web vitest (full) | 2,520 passed, 5 skipped | `q6-web-vitest.txt` |
| `next build`, including trace collection | Exit 0 in 124 s (compiled 44 s, TypeScript 74 s). 427/427 pages. Next 16 prints no "Collecting build traces" line, so completion is shown by `.next/next-server.js.nft.json`, `.next/next-minimal-server.js.nft.json` and 516 `.nft.json` files under `.next/server` | `build/q6-build.txt` |
| `next start` smoke | `/` 200, `/login` 200, `/plays` `/goals` `/workflows` `/schedules` `/approvals` 307 (logged out), `/illustrations/hero-plays.svg` 200, `/desktop/connect` 200, `/download` 200, Voice turn with backend unreachable → 502 "Voice service unavailable" | `q6-smoke.txt` |
| Pinned Chromium suite against that `next start` (desktop + phone projects) | **117 passed, 0 failed, 43 skipped** by project design; no `[WebServer]` lines, so no dev server was used | `q6-pinned-suite.txt` |
| Desktop vitest / node / `tsc -b` / `vite build` / cargo | 81/81, 5/5, clean, built, 3/3 | `q7-*`, `q6-desktop-vite.txt`, `q5-cargo.txt` |
| Paired performance | **NOT RUN at this head.** The last paired observation is at 5b8828b48 (DCL/load 211/218 ms desktop, 192/192 ms phone). Nothing in this batch touches rendering paths other than the assignment notice. | — |

**The build ran at `ccf75699f`, not at the final head.**
- `ccf75699f` is the pre-amend twin of commit 6.
- Its `apps/web` tree (`579896ad…`) and `e2e` tree (`7174431a…`) are **identical** to the head's (`build/build-commit-tree-equivalence.txt`). The web build, smoke and suite results therefore hold for the head's web code.
- Only `apps/desktop` differs between the two. The desktop checks above were rerun at the head itself.

**Commands**

```
# build and serve (same values for both)
ENV="NEXT_PUBLIC_SUPABASE_URL=http://127.0.0.1:54321 NEXT_PUBLIC_SUPABASE_ANON_KEY=local-fixture-anon NEXT_PUBLIC_APP_URL=http://localhost:3003 FASTAPI_BASE_URL=http://127.0.0.1:9 PLAYWRIGHT_E2E=1 NEXT_PUBLIC_PLAYWRIGHT_E2E=1 NEXT_TELEMETRY_DISABLED=1"
env $ENV pnpm --dir apps/web exec next build
env $ENV pnpm --dir apps/web exec next start --port 3003
# rendered suite: PLAYWRIGHT_BASE_URL is required, or the config starts `next dev` on 3001
PLAYWRIGHT_BASE_URL=http://localhost:3003 PLAYWRIGHT_BROWSERS_PATH=<pinned> \
  node node_modules/@playwright/test/cli.js test -c playwright.front-journey.config.ts --trace off
# unit
pnpm --dir apps/web exec vitest run
pnpm --dir apps/desktop test && pnpm --dir apps/desktop exec tsc -b
(cd apps/desktop/src-tauri && cargo test secrets)
```

## Correction to earlier rendered claims

`playwright.front-journey.config.ts` defaults to `next dev` on port 3001 with `reuseExistingServer`.

**This batch.** The first rendered runs didn't set `PLAYWRIGHT_BASE_URL`, so they used the dev server. They were rerun against `next start`, and the originals are kept under `evidence/local-rendered/INVALID-dev-server-runs/`.

**Earlier packages** (a check of their logs):
- `front-l-87c1140` and `front-n-35609b4` show dev-server start-up (`[WebServer]` lines). Their rendered results are **dev-server results, not production-build results**.
- The other earlier rendered logs have no `[WebServer]` lines. That doesn't prove which server answered, because a dev server already listening on 3001 would also print none. **Treat the server behind those runs as unrecorded.**
- The production-build result that counts now is this head's 117/0/43 above.

## Evidence kinds, kept apart

- **Mocked (U):** `evidence/mocked/`.
- **Local rendered (LR):** `evidence/local-rendered/`, using the production build and isolated fixtures.
- **Joined (J):** none. Nothing in this package is joined evidence.
- **Hosted (AH):** none.
- **Installed/signed (IS/ID):** none. The `.deb` hashes in `evidence/desktop/` are unsigned local builds.

The ledger is in `ACCEPTANCE-LEDGER.md`. The desktop matrix is in `DESKTOP-DISTRIBUTION-MATRIX.md`, and the hosted role matrix is in `ROLE-MATRIX.md`.
