# Front reconciliation ledger against 00f2f0e

2026-12-08 UTC. Front owner: Claude. Integration authority: Algo.

This ledger accounts for every Front change Claude has made, checked against the accepted common source. Nothing was pushed, deployed or migrated, and no Core-owned file was changed.

## Source identities

| Role | Commit | Tree |
|---|---|---|
| Accepted common source (base) | `00f2f0e00aae9228bfaae2d019d359a379e2891a` | `98ddafe9368ae7d8544bc801fd906cd26c59867e` |
| Reconciled Front head | `eae511046a83186aa3c314df85e768d9bacfa416` | `222044dee8680ffe4f3712b70cb956cec634da51` |
| Earlier Front delivery, from `4ae2a4bb` | `6934f6a494d8769a3d7eb7d0059716c1fe00f271` | `95689c116467318a1e29713176f1a8e09f94d783` |
| Published Front branch `claude/pensive-edison-wq49yx` | `1fcfb2542aad6dbd0896c259e605cace74f34d58` | (older lineage, off `main` `3e489a3d`) |

Algo's private review lineage after `00f2f0e` is not visible to Claude. `verify.sh <clone> <commit>` checks the pre-images on any later commit before replaying onto it.

Status words used below:

| Status | Meaning |
|---|---|
| **Integrated** | Already in `00f2f0e`. Either the patch is identical or the change is byte-present. |
| **Equivalent** | `00f2f0e` has the same behaviour in another form. |
| **Superseded** | Replaced by a later design, a product decision or a newer Core contract. Not carried forward. |
| **Delivered** | In this package. |

## A. The 13-commit delivery from `4ae2a4bb` (`gravitre-front-delivery-6934f6a49.tar.gz`)

| # | Original | Status on `00f2f0e` | Commit in this package |
|---|---|---|---|
| 1 | `6d127ae04` Restore two Front checks | Integrated as `9b852d8`, identical patch-id | — |
| 2 | `018dff4d5` CR-1/CR-3/CR-7 client contracts and ledger | Integrated as `3ffe600`, identical patch-id | — |
| 3 | `435365902` Goal detail on linked records | Integrated as `fee2a2b`, identical patch-id | — |
| 4 | `1e3784889` Gen 2 Goals overview | Delivered, same patch | `11e1fed05` |
| 5 | `01082023c` Signed incomplete totals, unsuccessful outcomes | Delivered, same patch | `5096204b3` |
| 6 | `a99f524e0` Overview never counts an incomplete total as moved | Delivered, same patch | `74b6fb787` |
| 7 | `784edf75b` Gen 2 My plays | Delivered, same patch | `4f8ec1632` |
| 8 | `f9b1a8ad3` Top recommendations | Delivered, same patch | `b0337cd46` |
| 9 | `33dc02802` Scope remaining Plays, evidence and goal reads and writes | Delivered, same patch | `35ee33f14` |
| 10 | `de7f401a1` Uncertain-execution repair | Delivered, same patch | `27eec0f5b` |
| 11 | `bb7618c96` Workspace and environment boundary | Delivered, same patch | `b837e2cd0` |
| 12 | `8e63d8b3a` Desktop safe links, offline, recovery, update policy | Delivered, same patch | `0f0c7aa2b` |
| 13 | `6934f6a49` Rust link gate, capabilities, link notice | Delivered, same patch | `0e8eb354e` |

Commits 4–13 applied to `00f2f0e` without conflict. "Same patch" means `git patch-id --stable` is identical to the original; only the parent and the committer changed. After commit 13 the tree is `3a497c77b1c2f9cda2b1fe990557feb68dbf3d5b`. All 82 post-image hashes from the earlier delivery match it.

## B. Published branch `claude/pensive-edison-wq49yx`: 39 commits that change app code

There are 54 commits since `main` `3e489a3d`. The other 15 are documentation only.

Each code commit was first tested mechanically against `00f2f0e`: does it reverse-apply (already present), forward-apply, or neither? Each result was then read by hand, because a clean forward-apply can still be something `00f2f0e` already does another way.

| Commit | Subject (short) | Status on `00f2f0e` | Notes |
|---|---|---|---|
| `c462ca488` | Command Center admin writes; endless risks skeleton | **Front part delivered** (`8a0f8f827`). **Core part missing; Codex.** | The 3 enterprise write routes in `00f2f0e` still check only org context. See section F. |
| `8cddf405e` | Label-in-name: search and Ask Gravitre | **Delivered** (`eae511046`) | |
| `55e9b9d68` | Wizard stops saying an approved plan is running | **Delivered** (`e5a936243`) | `00f2f0e` still said "Approve plan and start" and "In motion". |
| `fd171fe54` | Objective targets and plan step names | Target half integrated. **Step-name half delivered** (`a08a46624`). | |
| `569dfcdd3` | Objective progress: confirmed vs awaiting | Integrated in part, rest superseded | The objective page has its labels. Goal-card links to `/objectives` are dropped (no standalone Objectives). |
| `f93b98aaa` | "Active", not "In motion" | Superseded by commit 4 | The overview no longer says "In motion" or "Every run moves the number". |
| `0d1235c78` | State-aware run heading | Superseded | The run page was rewritten in `00f2f0e`. Its heading is the workflow name and its description keeps execution and verification apart. A conflicting port was not forced in. |
| `98f7d1b2e` | Never replay a write after membership denial | Equivalent | `mayRecoverWorkspaceRequest` replays only unpinned GET or HEAD requests. |
| `da4c72339` | Objective entry and ranked steps | Superseded | No standalone Objectives. Goals own objectives. |
| `f8857055b` | Shot routes for the objective pages | Superseded | `/objectives/new` doesn't exist in `00f2f0e`. |
| `0ab25f2be` | Focus return; switcher names | Focus return integrated. **Switcher name delivered** (`eae511046`). | |
| `73ddd5e9f` | Focus scrolls clear of the launcher | Integrated (reverse-applies) | |
| `1f4e3bd67` | Decision described only by Core's answer | Integrated (`ALREADY_DECIDED_NOTICE`) | The approval helper is retained. |
| `bf7266096` | WCAG AA on settings, billing, Trust & Safety | Integrated (reverse-applies) | |
| `2fb5ddbe7` | Desktop session, feeds, approvals per workspace | Integrated, then extended by commit 12 | |
| `b4d119d0e` | Desktop tokens in the OS credential store | Integrated (`secret_get`, `secret_set`, `secret_delete`) | Credential storage is unchanged. |
| `ee73a1202` | One Core-authoritative receipt | Integrated (`decisionReceipt`, batch contract test) | |
| `41c3c2b1a` | Wizard hands off to objectives; retry-safe start | Superseded | Hand-off: no `/objectives/new`. Retry safety: CR-7 `Idempotency-Key` is already in `objective-plan-actions`. |
| `4752d860b` | Light-mode action green `#087a51` | Integrated, then refined by `a3b65820d` and `5dbee640b`, both present | |
| `625ffb0fa` | Core 403s shown as refusals | Integrated (`core-403-contract.test.ts`) | |
| `f4c719b59` | Full Core progress contract on the objective page | Integrated (`REVISION_REASON`; top-bar initials hidden) | |
| `a3b65820d` | Light-mode green on remaining kits | Integrated (reverse-applies) | |
| `0ad8cb114` | Desktop: no false outcome offline | Integrated (`CANT_REACH`, `APPROVAL_UNCONFIRMED`) | |
| `5116ade97` | Account button named by text | Integrated (reverse-applies) | |
| `e2b567129` | Objective journey on CR-3 | Superseded | Replaced by CR-3 `linkedRecords` on Goal detail (commit 3, in `fee2a2b`). |
| `82c2e2ae4` | Next.js security patch | Integrated (reverse-applies) | Next 16.4.5 retained. |
| `4d55bdafe` | Objective-to-solution journey | Superseded | No standalone Objectives. |
| `6d7bc4acd` | CR-3 via `progress.activity`; CR-7 replay display | Superseded | `activity` was replaced by `linkedRecords`, per the owner contract. CR-7 display is in `execution-steps.ts`. |
| `01a262623` | Goals own objectives; Top recommendations | Goals part integrated in modified form. Recommendations superseded by commit 8. | |
| `e02ea2eac` | Recommendations say what they rest on | Superseded by commit 8 | |
| `5dbee640b` | Dark kit green, fill vs text | Integrated (reverse-applies) | |
| `c260481a9` | Desktop links and notifications | Superseded by commits 12 and 13 | |
| `8f386c9dd` | Evidence strength apart from goal fit | Superseded by commit 8 | |
| `a9f73b3af` | Gen 2 Goal detail | Superseded by commit 3 (in `fee2a2b`) | |
| `9a0633762` | Gen 2 Goals overview | Superseded by commit 4 | |
| `2ca48f265` | Gen 2 My plays | Superseded by commit 7 | |

## C. Local commits that weren't pushed

All 7 are documentation under `docs/delivery/front-port/`: `5c9d75e67`, `55154988f`, `78638df66`, `6f3e94619`, `c88a3187d`, `a9eb6e675` and `ebed9a5ec`. They hold no Front source beyond what sections A and D already cover.

## D. Missing work ported here (new in this package)

| Commit | What it carries | Why it was needed |
|---|---|---|
| `e5a936243` | From `55e9b9d68`: the wizard says "Approve plan" and "Plan approved. Nothing has run yet." | Approval only activates the goal. Saying it was "in motion" claims an execution that never happened. |
| `a08a46624` | From `fd171fe54`: Goal detail names objective plan steps | Only stored step names are read; no measurement is added. |
| `8a0f8f827` | From `c462ca488`, Front part: the Active risks card no longer loads forever | |
| `eae511046` | From `8cddf405e` and `0ab25f2be`: WCAG 2.5.3 label-in-name | |

## E. Core contracts verified on `00f2f0e`

| Contract | Core (`backend/app/routers/goals.py`, `services/objective_execution_scope.py`) | Front client | Result |
|---|---|---|---|
| **CR-1** resolve | `POST /objectives/resolve/{goal_id}`: `resolved`, `preview`, or `clarification_required`; read-only | `ObjectiveResolution` union, same three states | Match |
| **CR-1** promote | `POST /objectives/promote/{goal_id}`: `expectedUpdatedAt` (aware datetime), `metricKey`, finite `target`, `period` (week, month, quarter or year), `confirmed: true`. Admin only: 403. 404 missing, 409 stale, 422 unsupported. Returns `{objectiveId, status: promoted or resolved}`. | `ObjectivePromotionRequest` and `ObjectivePromotion`. `promotionFailure` maps 403, 404 and 422 to refused, 409 to stale, and anything else to unknown. | Match |
| **CR-3** progress | `linkedRecords {status, runs, truncated}`, up to 50 runs; on any failure, `unavailable` with `runs: []`. Each run has `runId`, `playRunId`, `status`, `approvalStatus`, `approvals[{approvalId, status}]`, `approvalsTruncated` and `verifiedOutcomes` (`null` means no proof). `attributionStatus` is `available`, `partial` or `unavailable`. Also `attributedToObjective` and `actionsAwaitingVerification`. | `ObjectiveLinkedRun` and `ObjectiveLinkedRecords`, field for field. No `progress.activity` and no per-Play fallback anywhere in the Front. | Match |
| **CR-7** execute | `Idempotency-Key` header. States: `runnable`, `started`, `existing_execution` (with the original `playRunId` and `runStatus`), `not_replayed`, `clarification_required`. | `objectivesApi.execute(objectiveId, scope, idempotencyKey)`; `execution-steps.ts` handles every state; the key is reused only to retry the same attempt. | Match |

## F. Missing Core dependencies (Codex)

1. **Enterprise Command Center writes.** In `00f2f0e`, `POST /api/enterprise/integration-suggestions/scan`, `…/{id}/dismiss` and `/integration-health/snapshot` check only org context, not `require_admin`. They write through the service-role client. The Core half of `c462ca488` (with its test) was never integrated. It is Core-owned, so it is not in this package.
2. **Idempotency outside CR-7.** `POST /api/intelligence/overview/evidence-recommendations/{id}/play-runs`, `POST /api/plays/{key}/runs` and approval decisions accept no idempotency key, and their 409 responses don't return the existing ids. The Front holds the button and reads back the handoffs, but it can't link to the exact run.
3. **Joined MSP journey.** Approval → dispatch → independent readback → receipt → attestation on one run isn't available yet, so the Front shows none of it.
4. **Billing status scope.** Whether `GET /api/billing/status` is per org.

## G. Goal lifecycle actions Core doesn't support for Core-measured goals

- The Core-measured Goal detail offers only **Replan** and **Start ready steps**, the two actions Core contracts cover.
- There is no Core contract for these, so the Front doesn't offer them:
  - pausing, resuming, cancelling or completing a canonical goal;
  - revoking or cancelling a started step from the goal;
  - archiving a goal.
- Status is shown read-only. "Marked complete" is shown as a status someone set, not as proof the target was met.
- Legacy wizard goals still change status through the Front route `PATCH /api/goals/[id]`. Approval only sets `active`, and nothing runs.
- No Goal lifecycle or activity event feed exists, so none is shown.

## H. Safeguards preserved, with the tests that hold them

| Safeguard | Tests |
|---|---|
| **Goal truthfulness:** signed incomplete totals; unknown is not a measured zero; linked records come only from Core | `lib/outcome-ledger.test.ts`, `goals/objective-goal-page.test.tsx`, `gravitre/goals-redesign.test.tsx` |
| **Workspace and environment isolation,** including cross-tab refresh and stale responses | `workspace-isolation.test.tsx`, `gravitre/workspace-boundary.test.tsx`, `lib/ai-conversation-storage-purge.test.ts`, `gravitre/workspace-link-notice.test.tsx` |
| **Uncertain execution:** no automatic retry; a 409 is an existing request; not-sent is kept apart from refused | `lib/write-outcome.test.ts`, `workspace-isolation.test.tsx`, `goals/goal-promotion.test.tsx`, `settings/trust-safety-roles-audit.test.tsx` |
| **My plays, Top recommendations:** advisory only, with real labels | `plays/my-plays.test.tsx`, `plays/top-recommendations.test.tsx`, `lib/top-recommendations.test.ts`, `lib/play-history.test.ts` |
| **Desktop security:** link gate in TypeScript and Rust; OS credential store; scoped notifications; approval recovery | `links-update-recovery.test.ts`, `rich-text-links.test.tsx`, `store-approval-recovery.test.tsx`, `session-keychain.test.ts`, `store-workspace-switch.test.tsx`, Rust `links::tests` |
| **Branding** | No design-token changes: `globals.css` and the theme files are untouched. The Gen 2 component styles (`my-plays.css`, `top-recommendations.css`, `goals.css`, `goal-ledger.css`) use the approved palette and passed a rendered axe check, light and dark; that evidence is in the 6934f6a49 archive. `brand-green-contrast.test.ts` (in `00f2f0e`) passes. |

## I. Unresolved conflicts

- None in the source: all 14 patches apply to `00f2f0e` without conflict.
- One port was deliberately dropped: `0d1235c78` (run heading), because `00f2f0e` replaced that page. See section B.
- Not run:
  - authenticated UI on gravitre.app with real roles;
  - Plays production acceptance;
  - the built desktop app on Windows or macOS;
  - signed packaging (not authorized);
  - a rendered browser check of the four new commits (unit tests only).
