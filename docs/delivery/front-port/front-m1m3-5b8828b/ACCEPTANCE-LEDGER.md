# Front acceptance ledger: base e53a330a7, head 5b8828b48

Mapped to the Master Plan at 7e9dd32: the FRONT-001 to FRONT-006 work items and the six **Mandatory integrated
release gates**. The plan names M1 ("Close the Nexus audit and Decision Genome gates before claiming M1")
and records that M1 stays open. **It defines no separate M2 or M3 acceptance criteria**, so none are invented
here. M1, M2 and M3 are **not claimed**. fee2a2b stays pinned and release status stays open.

The evidence kinds are kept apart and never added together:

| Code | Kind | Meaning here |
|---|---|---|
| **U** | Mocked | vitest/jsdom with mocked Core answers. Proves Front logic only. |
| **LR** | Local rendered | Pinned Chromium (desktop 1280×800 and phone Pixel-class viewport) on a local `next build`/`next start` at head, against **isolated local fixtures** (no Core). |
| **J** | Joined | Redacted exact-source Core responses from one real run (Algo). |
| **AH** | Hosted | Authenticated, exact build, hosted (gravitre.app or preview), by role. |
| **IS** | Installed/signed | Signed installers on real Windows/macOS devices. |

`NOT RUN` means not attempted, `BLOCKED` names what's missing, and `PASS (kind)` holds only for that kind.

## Part A: Push correction (5a3e842fe), first and independently applicable

| Check | U | LR | J | AH |
|---|---|---|---|---|
| Hold saved and read back before any POST; otherwise zero POSTs and "Nothing was sent. This browser couldn't save the delivery safeguard." in place, focused | PASS: 7 page cases + 1 lib case; 6 of 8 fail before the fix, controls pass | PASS: working storage, SecurityError, QuotaExceededError, workspace switch before send, on desktop and phone; 6 of 8 fail before the fix | NOT RUN | NOT RUN |
| Distinctions kept: definitely not sent / refused / uncertain (held) / confirmed | PASS (`WorkspaceChangedError(false)` releases and says not sent; `(true)` stays held) | PASS (control) | NOT RUN | NOT RUN |
| Durable reconciliation out of `outcome_uncertain` | Core (Codex): no reconcile path yet; Front holds until Core's record settles it | | | |

## Part B

### Item 2: joined Goal outcome in web and Voice (f406f75c0)

| Case | U | LR | J |
|---|---|---|---|
| Several metrics on one receipt read as one write, not several | PASS (2 page + 1 trace case; fail before) | PASS (desktop + phone; fails before) | **BLOCKED** |
| Cancelled with uncertain effect: not plain "cancelled"; Voice never says "nothing was sent" for a cancel alone | PASS (5 cases; 4 fail before, controls pass) | Voice status shares the runtime state; no separate rendered Voice case | **BLOCKED** |
| One verified write then one SLA credit; replay counts once; wrong Goal/workspace; late answer after scope switch; signed partial/unavailable | PASS in earlier packages (P7–P13, U + LR) | PASS in earlier packages | **BLOCKED** |

**What J needs (Algo):** redacted exact-source Core responses captured from **one approved run**, unedited
apart from redaction:
1. `GET /api/objectives/{goalId}/progress` before and after the run, with `linkedRecords[]` (runId,
   playRunId, status, approvalStatus, approvals, verifiedOutcomes[{outcomeId, receiptId, verifiedAt, result}]).
2. The outcome receipt(s) those `receiptId`s name.
3. The run's lifecycle envelope (`customer_stage`, `uncertain`, execution-verified flag).
4. The SLA measurement before and after the credit.
5. The same reads repeated after a replay, after a cancel with uncertain effect, and from a wrong Goal and a wrong workspace.

There is no per-run uncertainty flag in `linkedRecords` today; Front doesn't invent one. Only fixtures exist,
and none of them is presented as joined evidence.

### Item 3: persona paths (FRONT-003/004/005)

| Path | Highest local gap fixed | U | LR (Chromium desktop + phone) | AH |
|---|---|---|---|---|
| SMB: onboarding → first governed Play (176eb73d6) | An unconfirmed Play start was held in memory only, so a reload re-enabled Run play and invited a duplicate set of runs. Now held per user, workspace and installation before the POST; storage failure sends nothing and says so; Core's confirmed run or a definite refusal clears it; otherwise only the person can, after checking activity. | PASS 7 (4 fail before, 3 controls pass) | PASS 6 (4 fail before, 2 controls pass); screenshot `play-start-held-after-reload` | NOT RUN |
| MSP: client switching, approval and outcome isolation (6c253884c) | Granting or removing a partner's health access lost Core's status, so a timeout read "Could not give access" and invited a second grant. Now an unanswered or conflicting answer re-reads and says it couldn't be confirmed, a refusal keeps Core's reason, and a late answer after a client switch says nothing. | PASS 5 + 1 client (3 fail before, 2 controls pass) | NOT RUN (panel has no shot route; unit only) | NOT RUN |
| Enterprise: roles, federation, billing/entitlement (8d7e7df34) | Federation lists were cached under global keys, so after an organization switch the page could show the previous organization's partners and let an admin act on them. Now keyed by user and workspace, remounted on change, nothing read without a workspace, an action from a stale page sends nothing, and a late answer is silent. | PASS 5 (4 fail before, 1 control passes) | NOT RUN (unit only) | NOT RUN |

Already covered in earlier packages (U + LR, by role): workspace-switch authority, admin-only controls failing
closed, late 402/billing across tabs, mobile toast vs. bottom nav, approvals held after no answer.

**Checks by browser, viewport and role (this head):**

| Browser | Viewport | Role(s) | Kind | Result |
|---|---|---|---|---|
| Chromium (pinned) | Desktop 1280×800 | SMB owner, SMB member, MSP operator in client, enterprise admin (fixtures) | LR | PASS: 117 passed, 0 failed, 43 skipped by design (project-specific) across both projects |
| Chromium (pinned) | Phone (mobile-chromium project) | same | LR | included in the 117 above |
| WebKit, Firefox | any | any | — | NOT RUN (not installed in the pinned set) |
| Screen reader | — | — | — | NOT RUN (role=status/alert and focus asserted in U/LR; no AT run) |

**Performance vs. baseline (observation, not a budget):** goal-detail navigation timing on the local
production build. P7 baseline: desktop DCL 195 ms / load 211 ms, phone DCL 197 ms / load 213 ms. This head:
desktop DCL 211 ms / load 218 ms, phone DCL 192 ms / load 192 ms (one sample each; within noise, no regression claimed or excluded). Web Vitals on a hosted, throttled build: **AH, NOT RUN**.

### Item 4: FRONT-006 desktop (5b8828b48)

| Check | U | IS |
|---|---|---|
| Voice microphone failures named in place with the right fix (chosen mic unplugged → Settings, not permissions; no mic; busy mic; refused); never records from an unchosen mic | PASS 4 (3 fail before, control passes); desktop vitest 76/76, node tests 5/5, `vite build` OK | NOT RUN |
| Install/update/invalid signature/rollback/uninstall | — | NOT RUN: see `DESKTOP-DISTRIBUTION-MATRIX.md` |
| Updater config vs. source | Checked: no in-app updater, unsigned, feed at 0.3.0 vs. app 0.4.1, macOS audio-input entitlement missing | — |

## Master Plan gates

| Gate | Front status at 5b8828b48 |
|---|---|
| 1. Reconcile heads, overlaps, CI, ownership | Front parts verified on a fresh clone; Part B also applies on e53a330 without Part A. Integration onto Algo's 1e750da: **NOT RUN by Front** (Algo). Hosted CI on these commits: NOT RUN (no push). |
| 2. Exact-head automated tests; independently verified outcomes | Front exact-head U + LR: see Final-head checks below. Independently verified outcomes: **BLOCKED** on J (Item 2). |
| 3. One integrated tree objective → … → Front presentation; Voice and browser/desktop share authority | Front consumes Core's envelope and receipts only; no Front authority added. Integrated tree: **NOT RUN** (Core/Algo). |
| 4. Billing/entitlements, MSP isolation, federation, authorization/revocation, recovery, a11y, performance, onboarding; negative/replay/concurrency/failure tests | Front negatives added for SMB, MSP and enterprise this round (U, plus LR for SMB). Certification needs AH by role: **NOT RUN**. |
| 5. Authenticated production-equivalent web journeys; desktop install/update/uninstall, signing | Web AH: **NOT RUN**. Desktop IS: **NOT RUN**, prerequisites listed. |
| 6. Independent reviews, protected gates, explicit owner authorization | Not requested or granted. Nothing merged, pushed, deployed, signed or distributed. |

## Final-head checks (5b8828b48, local)

| Check | Result |
|---|---|
| Web vitest (full) | 377 files passed, 3 skipped; 2,496 tests passed, 5 skipped |
| Web tsc | clean |
| Web eslint (`eslint .`, the repo's lint script) | 0 errors; 204 older warnings, 0 in the files this delivery changes |
| `next build` | exit 0 |
| Full pinned rendered suite on `next start` of that build | 117 passed, 0 failed, 43 skipped |
| Desktop vitest / node tests / tsc / `vite build` | 76/76; 5/5; clean; built |

Note: a first suite attempt hit an older server still holding port 3003; it was stopped and discarded
(`pinned-suite-INVALID-stale-server.txt`), and the suite was rerun on a fresh `next start` of this head's build.
Earlier per-part rendered runs are superseded by this final-head run.
