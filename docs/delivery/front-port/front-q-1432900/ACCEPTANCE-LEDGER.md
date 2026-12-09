# Front acceptance ledger: base 5b8828b48, head 1432900c1

This ledger maps the work to the Master Plan at 7e9dd32.
- The plan defines M1 ("Close the Nexus audit and Decision Genome gates before claiming M1") and keeps it open.
- **It defines no separate M2 or M3 acceptance criteria.** M2 and M3 are read as Master Plan gates 1–6 together with FRONT-001 to 006.
- **M1, M2 and M3 are not claimed.** `fee2a2b` stays pinned and release status stays open.

## Evidence kinds

These kinds are never added together.

| Code | Kind | Meaning |
|---|---|---|
| **U** | Mocked | vitest/jsdom with mocked Core answers, or a real loopback stub. Proves Front logic only. |
| **LR** | Local rendered | Pinned Chromium 1.61.1, desktop 1280×800 and phone, on `next start` of a local `next build`, with isolated fixtures and no Core. |
| **J** | Joined | Exact-source Core and Voice captures from one real run, supplied by Algo. |
| **AH** | Hosted | Authenticated, exact build, hosted, by role. |
| **ID / IS** | Installed / installed-signed | Installers on real Windows or macOS devices: ID unsigned, IS signed and notarized. |

## Dispositions

| Disposition | Meaning |
|---|---|
| **Implemented** | Code is in this delivery. |
| **Verified (kind)** | Passed for that evidence kind only. |
| **Awaiting evidence** | Blocked on evidence Front can't produce. The owner is named. |
| **Not certified** | No certification of any kind is claimed. |

## M1

| Requirement | U | LR | J | AH | Disposition | Blocker → owner → next action |
|---|---|---|---|---|---|---|
| Harness fails closed: scope-bound capture per stage (before measurement, after attestation, after replay); every accepted path (task state, execute, Voice); conflicting IDs rejected; missing stages named; refusals stay expected | **PASS**: 15 cases, 12 red on base and on the held version, positive control green | n/a (library) | **NOT RUN** | NOT RUN | Implemented; verified (U) | No joined capture yet. **Algo:** supply redacted exact-source captures of one run for the three stages and every path. **Front:** then run with `M1_JOINED_FIXTURE` and do the rendered desktop/mobile check. |
| Goal ledger and Voice outcome rendered from the joined capture | Earlier packages: U | Earlier packages: LR on fixtures | **BLOCKED** | NOT RUN | Awaiting evidence | Same as above. Only joined acceptance is blocked. |
| DEC-016: empty or failed stream before the first byte reads as unavailable; first NDJSON chunk kept; no retry | **PASS**: 8 cases on a real `node:http` loopback; base 4 red, held 3 red; green three times | Smoke: unreachable backend → 502 "Voice service unavailable" on `next start` | NOT RUN | NOT RUN | Implemented; verified (U, LR smoke) | Real Voice transport → **Algo** (an empty 200 from the live Voice service). |
| DEC-015: WebSocket identity/environment contract | Earlier packages (front-l): U with local doubles | — | **BLOCKED** | NOT RUN | Awaiting evidence | Approved contract → **Core/Algo**. Front won't simulate it as finished. |
| Push: an unconfirmed push stays held; a later, unrelated delivery time is not reconciliation | **PASS**: 7 lib (2 red before), page tests updated | **PASS**: 24 push checks in the suite, including the new second-tab/reload case with zero POSTs | NOT RUN | NOT RUN | Implemented; verified (U, LR) | Durable reconciliation of `outcome_uncertain` → **Core (Codex)**: a per-attempt record that Front can read. |
| Push journey flake (older/equivalent delivery time) | — | **PASS**: diagnosed as test readiness (SWR 5 s focus window); fixed wait; production gaps 5375–5502 ms always re-read | — | — | Implemented; verified (LR) | — |
| Nexus audit and Decision Genome gates | — | — | — | — | Not certified | **Core/Algo** |

## FRONT-001 to FRONT-006 (inputs to M2/M3)

| Item | This batch | U | LR | AH | ID/IS | Disposition | Blocker → owner → next action |
|---|---|---|---|---|---|---|---|
| FRONT-001 Creative direction / design quality | Audit of 96 route × persona × viewport combinations: no confirmed defect; each flag explained | — | **PASS** (audit) | NOT RUN | — | Verified (LR, audit only); not certified | Explicit design review against the approved baseline → **product/design owner** |
| FRONT-002 Capability traceability | Status changes this batch: M1 harness (fails closed), Voice stream (unavailable is named), Push (held, later delivery shown as information), desktop QA profile. The full map is in the earlier packages (`front-p12-da64fcf/M2-M3-ACCEPTANCE.md`, `front-m1m3-5b8828b`). | — | — | — | — | Partial | The map's "hosted" and "installed" columns can only be filled by AH and IS. |
| FRONT-003 Persona journeys | No new persona gap found by the audit. SMB, MSP and enterprise fixes are in the earlier front-m1m3 package. | earlier | **PASS**: 117/0/43 at head, desktop + phone | **NOT RUN** | — | Verified (LR); not certified | Isolated hosted sign-in per role → **release owner** (see `ROLE-MATRIX.md`) |
| FRONT-004 Integrated acceptance | Exact-build local evidence: build, smoke, suite | — | **PASS** | NOT RUN | — | Not certified | Integrated tree → **Algo**; hosted → release owner |
| FRONT-005 Web browser app | Accessibility and layout audit; production suite | — | **PASS** (Chromium only) | NOT RUN | — | Not certified | WebKit, Firefox and screen readers **NOT RUN**: no engines in the pinned set and no assistive technology here → **QA**. Web Vitals on a hosted, throttled build **NOT RUN**. Paired performance at this head **NOT RUN**; the last observation is at 5b8828b48. |
| FRONT-006 Desktop | Audio-input entitlement and hardened runtime; QA profile (separate identity, scheme, keychain service, binary; no production fallback; cross-rejection); unsigned .deb for each | **PASS**: vitest 81, node 5, cargo 3 | n/a | — | **NOT RUN** | Implemented; verified (U, local build); not certified | Signing certificate, Apple ID/notarization, updater key, QA origins, devices → **release owner** (see `DESKTOP-DISTRIBUTION-MATRIX.md`) |
| FRONT-007 Mobile | — | — | — | — | — | Postlaunch, out of scope | — |

## Master Plan gates

| Gate | Front status at 1432900c1 |
|---|---|
| 1. Reconcile heads, CI, ownership | Package verified on a base-only clone. Integration onto Algo's head: **NOT RUN by Front**. Hosted CI: NOT RUN (no push). |
| 2. Exact-head tests; independently verified outcomes | U + LR exact-build at head (see `HANDOFF.md`). Independently verified outcomes: **BLOCKED** on J. |
| 3. One integrated tree; Voice and browser/desktop share authority | Front adds no authority. Integrated tree: NOT RUN (Core/Algo). |
| 4. Billing, isolation, federation, a11y, performance, negatives | Front negatives in U/LR. Certification needs AH by role: **NOT RUN**. |
| 5. Authenticated web; desktop install/update/uninstall, signing | AH **NOT RUN**; ID/IS **NOT RUN**. Prerequisites listed. |
| 6. Independent review, protected gates, owner authorization | Not requested or granted. Nothing merged, pushed, deployed, signed or distributed. |

## Blockers

| Blocker | Owner | Missing evidence | Next action |
|---|---|---|---|
| Joined same-run capture | Algo | Redacted Goal, task-state, execute and Voice captures from one run, for before measurement, after attestation and after replay, plus a wrong-scope refusal | Supply the capture; Front runs `M1_JOINED_FIXTURE` and the rendered desktop/mobile check |
| Durable Push reconciliation | Core (Codex) | A per-attempt record that settles `outcome_uncertain` | Add the record; Front releases the hold only on it |
| WebSocket identity/environment contract (DEC-015) | Core / Algo | An approved contract | Approve it; Front wires it and runs the checks against it |
| Hosted acceptance by role | Release owner | Isolated non-production deployment and test accounts | Authorize; run `ROLE-MATRIX.md` |
| Signed Windows/macOS | Release owner | Certificates, notarization, updater key, real QA origins, devices | Authorize; run `DESKTOP-DISTRIBUTION-MATRIX.md` |
| WebKit, Firefox, screen readers | QA | Engines and assistive technology | Run the role matrix on those engines |
| Retained review 655382e | Algo | The commit isn't fetchable here | Compare this package against it on integration |
