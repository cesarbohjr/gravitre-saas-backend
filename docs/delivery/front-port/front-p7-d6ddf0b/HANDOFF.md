# Front handoff: verified outcomes, run by run (from 97c0ef811)

Release status: **open**. This package claims none of M1, M2 or M3. `fee2a2b` is unchanged.

## Identity

| | Commit | Tree |
|---|---|---|
| Base: my verified P6 head (Algo reports the same Front scope in `cb93154`) | 97c0ef8111b8e5ed9eaecdd865d50303901c257a | a0f5e79c4b52f723fd486f3512e57f8ad8593249 |
| Head | d6ddf0bb5ea22e613041e3a7afcb4fe3e01cfbb5 | 0675762ab5fcdc857fd1ca874f90a99328f34d4d |

- **One commit, six files**, all in `apps/web` and `e2e/front-journey`. Pre- and post-image hashes are in `files.sha256`.
- **Not checked here:** whether the commit applies onto `cb93154`, because that review isn't in this session. The 6 files' pre-images are listed in `files.sha256`, so Algo can check that `cb93154` holds the same pre-images before applying.
- **Verify:** `./verify.sh /path/to/clone-with-97c0ef811` checks checksums, the base, the bundle, the head and its tree, the commit, the path scope, the pre-images, the tree after `git am`, and the post-images. It changes no branch.

## What the customer sees now

The **Goal ledger** shows each run's trace, using only Core's existing CR-3 fields.

| Step | Shown from | States |
|---|---|---|
| Proposed | the linked run itself | "A Play proposed this run for the goal" |
| Decision | `approvals[]`, `approvalStatus` | Waiting on you (**the next action**, linked to the approval) · Approved · Declined, nothing more runs · No approval needed · Not recorded |
| Provider confirmation | `verifiedOutcomes[]` | Confirmed by the source system, with the **receipt id** and time · Source system confirmed it didn't succeed (with its receipt) · Waiting for the source system · Proof unavailable, unknown and not a failure · No confirmed change · Not yet · Nothing to confirm |
| Goal measurement | Core measures the **goal's** total (`attributedToObjective`, `metrics`), never per run | Confirmed run: "Counts only when Core measures the goal. Core reports the goal's total, not each run's share" · Not counted until the source system confirms a change · Not counted |

**Freshness:** the Goal's number now says "Last verified …" from `metrics[].latestVerifiedAt`. With no time it reads "Verification time not reported" (for a verified value) or "Not verified yet". No freshness or confidence score is invented, and conflicting evidence isn't shown, because Core exposes no conflict field.

**Rules held:**
- A verified ticket update is never shown as an SLA result before Core measures it.
- Unknown or withheld evidence never reads as zero or failure.
- No per-run measurement, revoked or expired state, or deciding user appears: Core doesn't expose any of them.
- The approved design, badges, colours and destinations (`/goals/[id]`, `/runs/[id]`, `/approvals?id=`) are unchanged. There is no Objectives experience.

**Nexus next read or clarification:** no supported Nexus contract for a next read or a clarification reaches the Goal page in this source. The existing Evidence card links to Nexus and is unchanged. Nothing was invented. This becomes a Core/Nexus dependency if wanted.

**Accessibility:**
- Each trace is a list named "What happened with this run". Each step's label and text are read together.
- The trace adds no tab stops; keyboard order runs through each run's links.
- Meaning is in the text; the dots only echo it.

Screenshots: `evidence/rendered/{desktop,mobile}-chromium-goal-outcome-trace.png`.

## Joined M1: PENDING

Algo's normal-run sanitized Core responses were not supplied this round. **Pending cases:**
- the same Goal, run, receipt and later credited result across the Goal, Approvals, assistant and Voice surfaces;
- empty or delayed measurement;
- refused versus uncertain approval;
- workspace and environment switches;
- late responses;
- the same receipt on replay;
- the second-domain Goal, rendered through the same code with no domain branch.

The harness is ready. From `apps/web`:

`M1_JOINED_FIXTURE=<path> npx vitest run __tests__/gravitre/m1-consumer-view.test.ts`

Once the captured responses exist, the new trace spec can be pointed at them by replacing the `goalProgress()` fixture with the captured progress body.

Everything below labelled LR or unit is **mocked**: locally fabricated fixtures, not Core.

## Results by provenance

### Unit (mocked, jsdom), run on d6ddf0bb5

| Check | Result |
|---|---|
| Web `tsc --noEmit` | exit 0 |
| Web ESLint (changed files) | exit 0 |
| Web targeted Vitest: trace, ledger, Core shapes, goals redesign, approvals, M1, IA, reconciliation | 10 files, **114 passed, 1 skipped** (the joined M1 case) |
| New `outcome-trace.test.ts` | 9 of 9 |
| Desktop `tsc -b` / Vitest / node / `vite build` (no desktop change this round) | exit 0 / 72 of 72 / 5 of 5 / exit 0; dist hashed |
| Negative control: two mutations of the trace rules (a confirmed run claims the goal measurement; missing proof shown as a failure) | caught: 2 fail, 7 pass (`evidence/negative-controls/`) |

### Local rendered (LR, mocked fixtures, production build, pinned browser)

- **Build:** `next build` of `d6ddf0bb5`, exit 0, 77 s.
- **Server:** `next start`.
- **Browser:** `@playwright/test` 1.61.1 launching Chrome for Testing 149.0.7827.55.
- **Full front-journey suite: 71 passed, 0 failed, 43 skipped by design.**
  - 67 come from P6, plus 4 new Goal trace cases (desktop and phone, content and keyboard).
  - The 43 skips are unchanged: 40 responsive cases run in the desktop project only, and 3 are single-viewport cases.

**Performance observation** (navigation timing on the local production build, not a budget, no throttling):

| Page | Project | DOMContentLoaded | Load |
|---|---|---|---|
| goal-detail | desktop | 195 ms | 211 ms |
| goal-detail | phone | 197 ms | 213 ms |

These are localhost numbers. Hosted Web Vitals with a throttled phone profile belong to AH.

### Authenticated hosted (AH), installed device (ID), signed distribution (SD): NOT RUN

`M2-M3-ACCEPTANCE.md` holds:
- the exact-role web matrix (SMB, MSP, enterprise and platform admin, across onboarding, Goals and Plays, approvals, billing and entitlement, client switching, denied actions, recovery, accessibility and performance);
- which cells need independently verified isolated sign-in;
- the exact-build steps;
- the Windows and macOS checklist (12 checks with exact artifact names, proof and sign-off).

## FRONT-006 status

| Item | State |
|---|---|
| Closed locally and tested | Keychain session storage; workspace switch and sign-out cleanup, including the Voice, Ask and Quick Ask boundaries; deep-link allow-list; notifications fenced to the current scope; uncertain-decision recovery; update notice (current, available, required, unknown; never downloads) |
| Still needs a device (ID) | Install, deep-link registration, keychain after restart, notification permissions, reinstall update, rollback, uninstall residue |
| Still needs signing (SD) | Signed install, updater artifacts, invalid-signature refusal |

## Regressions and skips

- **Regressions:** none found. All previous specs pass on the new build.
- **Not rerun:** the full web Vitest suite (only the targeted set) and Rust/Tauri (no desktop change).
- **Kept intact:** the 43 by-design skips. I didn't edit any findings list or canonical journey matrix file.

## Next owner or authorization, per gate

| Gate | Next |
|---|---|
| M1 joined readout and second-domain Goal | **Algo**, with Codex's normal-run sanitized responses: Goal ledger, approval response, `lifecycle_envelope`, receipt, and the later credited result; plus a second-domain Goal capture |
| Nexus next read or clarification on Goals | **Core/Nexus** contract, if wanted; nothing exposed today |
| Evidence freshness or conflict beyond `latestVerifiedAt` | **Core** contract, if wanted |
| M2/M3 authenticated hosted (AH) | **Authorization:** non-production deployment, per-role isolated sign-in, synthetic data |
| Installed device (ID) | **Authorization:** Windows and macOS machines |
| Signed distribution (SD) | **Release owner:** signing and notarization identities, updater keypair, downgrade and uninstall policy |
| FRONT-007 native mobile | Postlaunch. Responsive web gates release. |

No push, deployment, managed migration, real sign-in, signing, live provider or customer data.
