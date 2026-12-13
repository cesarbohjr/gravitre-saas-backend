# FRONT-002: capability-to-experience map (web and desktop)

**Updated:** `development` after `48e60e39`, adding the SD evidence kind and its rows (directive 7658290744).
**Source:** Front source `front/q-5b8828b` (port of common source 4ae2a4bb); this revision adds owners and the T-batch evidence. The joined review 95d2e7d isn't reachable from this session, so joined status is unverified.
**Master Plan:** 7e9dd32, FRONT-002.
**Status: NOT CERTIFIED.** No capability below is certified.

This map links each capability to:
- its routes on web and desktop;
- who may see or act;
- the UI states Front shows;
- what the screen claims;
- the evidence that exists today.

It is drawn from source and from the Front delivery packages under `docs/delivery/front-port/`.

## Evidence kinds

These are never added together.

| Code | Kind | What it covers |
|---|---|---|
| **U** | Unit/mocked | vitest with mocked Core answers |
| **LR** | Local rendered | Pinned Chromium on a local production build with fixtures. Desktop 1280×800 and Pixel 7. |
| **J** | Joined | Captures from one real run (Algo) |
| **SD** | Signed-in disposable | Integration's run with a real sign-in against disposable local Auth, API and Postgres. Disposable users only, seeded where the row says so. No live providers and no hosted environment. Not M1 and not hosted acceptance. |
| **AH** | Hosted | Authenticated hosted run, by role |
| **ID/IS** | Installed | Desktop installed on devices, unsigned/signed |

No capability has J, AH or ID/IS evidence, apart from what the J column states. SD evidence exists only where a row names it.

## Status meanings

| Status | Meaning |
|---|---|
| **Implemented** | Present in source with Front tests. Not certified. |
| **Partial** | Present, but a part named in the row is missing or unverified. |
| **Gated** | Intentionally shown only to some roles, plans or environments. |
| **Unsupported** | Not offered. Front must not imply it is. |
| **Certified** | Accepted on the integrated build with joined, hosted-by-role and (desktop) signed-device evidence. **No capability is certified.** |

## Roles

| Code | Role |
|---|---|
| S-O | SMB owner |
| S-M | SMB member |
| M-OP | MSP operator: owner in the MSP org, member in a client org |
| E-A | Enterprise admin |
| E-M | Enterprise member |
| P-A | Platform admin |

**Authority stays with Core.** Core enforces auth, tenancy, governance, billing, entitlements and execution, through `x-org-id`, `x-environment` and 403/402 answers. Front only hides or holds controls. A role gate in Front is never the authority.

## Map

### Chat (assistant)

| | |
|---|---|
| **Web routes** | `/ai`, `/chat`, `/ai/help/*`. API proxies: `/api/assistant`, `/api/chat`, `/api/conversations` |
| **Desktop** | Ask |
| **Roles and gates** | All signed-in roles, scoped to the selected workspace. A 402 shows the billing state. Writes go through approvals. |
| **UI states and claims** | Streaming, then pending task, then approval, then verified or uncertain. An answer for another workspace or a late answer is dropped. An unconfirmed Approve is held and never retried. Execution language says "sent" only on Core's receipt. |
| **Evidence** | U: 18 web unit files; desktop `ask-stops-with-its-workspace`. LR: `chat-send-journey` on the assistant (a member sends by keyboard and Gravitre refuses: signed out, usage limit, assistant unavailable; the status line keeps Gravitre's reason instead of "See the details below", keyboard focus returns to the composer, one send; the Details panel says the message wasn't answered rather than that a reply connection dropped, and opens above the full-screen assistant instead of underneath it), Chromium/Firefox/WebKit at desktop size and Chromium at phone size; otherwise only within the governed-outcome journey. J: NOT RUN. AH: NOT RUN. |
| **Status** | **Partial**: one rendered Chat journey (refused sends); streaming, tool-call and approval-in-chat paths not journeyed; no hosted run |
| **Owner** | Front (Claude): UI states and copy. Core (Codex): assistant, approval and lifecycle contract. |

### Voice

| | |
|---|---|
| **Web routes** | Voice in `/ai`. API proxies: `/api/voice/session/turn` and `/cancel` |
| **Desktop** | Voice view (microphone choice and recovery) |
| **Roles and gates** | Same scope as Chat. Shares authority and the lifecycle envelope with Chat. |
| **UI states and claims** | Unavailable when the stream closes before its first byte (DEC-016), with no retry. Interruption and cancel. Outcome readout only from Core's readout. Microphone failures are named on desktop. |
| **Evidence** | U: 38 web unit files; DEC-016 loopback 8/8; desktop microphone 4. LR: smoke only (unreachable → 502 "Voice service unavailable"). J: **BLOCKED**. Algo's Voice readout is for a different run and lacks Goal and receipt fields. AH, ID: NOT RUN. |
| **Status** | **Partial**: live transport (DEC-015 contract) and joined capture are missing |
| **Owner** | Front (Claude): customer-facing Voice UX. Algo: Voice transport, routing, reconnect and the joined M1 run. Core (Codex): lifecycle envelope and receipts. |

**Capability labels per client (audit F-03, 2026-12-13).** What each client may say it does. A row says only what the source does today.

| Capability | Web Voice (`/ai`) | Desktop Talk | Phone Talk | Driving (phone, gated off) |
|---|---|---|---|---|
| How a turn starts and ends | Session turns through `/api/voice/session/turn` | Click to record, click to send (`/api/voice/stt`) | Tap Talk, tap Send (`/api/voice/stt`) | Not reachable (F-04) |
| Spoken answer | Yes | Yes (`/api/voice/tts`) | Yes (`/api/voice/tts`) | No |
| Stop the answer | Interrupt and cancel (`/cancel`) | Click stops playback and starts recording | Leaving Talk stops playback | No |
| Voice barge-in (talk over the answer) | Not claimed here; the ≤300 ms p95 bound is unmeasured | **No** | **No** | No |
| Streaming partial transcript | No claim | **No** | **No** | No |
| Hands-free | No | **No** | **No** | Not offered: the Settings row says only that it will never approve anything |
| Hand off to web | n/a | Opens the web app | Opens the web app | n/a |

Guard: `apps/desktop/tests/f03-talk-claims.test.mjs` fails if desktop or phone copy outside the Driving code claims real-time, live, hands-free, duplex or barge-in voice. The phone's Settings row lost its "hands-free" promise in the same commit.

### Agents

| | |
|---|---|
| **Web routes** | `/agents`, `/agents/[id]/*`, `/agents/new`, `/agents/swarm`, `/intelligence/agents`, `/multi-agent-run` |
| **Desktop** | Agent choice per workspace (inside Ask) |
| **Roles and gates** | Create and edit require admin (`isOrgAdmin` checks); members read |
| **UI states and claims** | List, detail, capabilities, knowledge, memory, chat. Training freezes creation during persistence. |
| **Evidence** | U: 22 web unit files; desktop `agent-choice-per-workspace`. LR: `agent-tool-permissions-journey` on the agent detail Governance tab (a member sees the admin-only notice and no grants are read; a revoke or grant with no answer says Gravitre couldn't confirm it and reads the grants back, with one write; Core's refusal of a revoke shows its reason and says nothing changed), Chromium/Firefox/WebKit at desktop size and Chromium at phone size. LR: `agent-create-journey` on `/agents/new` (a member is told only admins add team members and gets no wizard; labelled name and purpose; a create with no answer says it couldn't be confirmed, reads the team back and holds Create, one POST; Core's refusal shows its reason and says nothing was created; Create keeps keyboard focus while working; on a phone the Ask Gravitre button clears the wizard footer), same engines. LR: `agent-edit-journey` on the agent detail Capabilities tab (a member sees it read-only with the admins-only note and no Save; a save with no answer says it couldn't be confirmed and reads the agent back; Core's refusal shows its reason and says nothing changed; Save keeps keyboard focus while working; on a phone Save scrolls clear of the bottom navigation), same engines. LR: `agent-instructions-journey` on Agents › Instructions (a create with no answer says it couldn't be confirmed, reads the list back and holds Save, one POST; Core's refusal of a create shows its reason and says nothing was created; switching an instruction with no answer says it couldn't be confirmed and reads the list back; Core's refusal of a delete shows its reason and says nothing changed), same engines. AH: NOT RUN. |
| **Status** | **Partial**: rendered role journeys for connector tool permissions, create and edit; training not yet rendered |
| **Owner** | Front (Claude): UI. Core (Codex): agent APIs and admin rule. |

### Plays and workflows

| | |
|---|---|
| **Web routes** | `/plays`, `/plays/[key]`, `/plays/[key]/results/[outcomeId]`, `/workflows/*`, `/schedules`, `/runs`, `/runs/[id]` |
| **Desktop** | Deep links to web |
| **Roles and gates** | Start needs write permission, and writes pause for approval. Admin-only retry. Top Recommendations sit within Plays. |
| **UI states and claims** | An unconfirmed Play start is held across reloads per user, workspace and installation, with no duplicate runs. The pipeline and calendar show honest truncation. |
| **Evidence** | U: 12 web unit files, plus `node-reliability-tier`: the canvas reads node reliability only on Control or higher, so a lower plan makes no request and gets no 403 (`292dac60`). LR: `play-start-safeguard`, responsive. Canvas re-save: Front's signed-in spec asserts no node-reliability 403 below Control. The Integration rerun is **PENDING** Core's independent builder review; no SD result yet. AH: NOT RUN (the Plays production acceptance workflow needs a human). |
| **Status** | **Implemented** (U, LR); not certified |
| **Owner** | Front (Claude): UI. Core (Codex): runs, approvals and retries. Release owner: the Plays production acceptance workflow. |

### Nexus (intelligence and recommendations)

| | |
|---|---|
| **Web routes** | `/intelligence/*` (data, learning, memory, models, performance, predictive, reports), `/home` recommendations, `/admin/intelligence` |
| **Desktop** | Home summary |
| **Roles and gates** | Enterprise Command center scan, dismiss and snapshot are admin only (c462ca4). Home recommendation gating isn't verified in this map. P-A has its own admin pages. |
| **UI states and claims** | Recommendations are advisory only. Learning-admission rejection is shown as rejected, not learned. |
| **Evidence** | U: 55 web unit files plus `memory-decision-held`. LR: `nexus-memory-journey` on Knowledge › Memory (an admin approves or rejects a memory for the whole organization: a decision with no answer says it couldn't be confirmed, reads the review queue back and holds Approve and Reject with keyboard focus kept, so it is never sent twice; Core's refusal shows its reason, says nothing was changed and keeps the decision available), Chromium/Firefox/WebKit at desktop size and Chromium at phone size; otherwise responsive shots only. J: Nexus rejected the joined run as unmeasured (Master Plan bounded evidence). AH: NOT RUN. |
| **Status** | **Partial**: Decision Genome and positive learning aren't certified (Core/Nexus) |
| **Owner** | Front (Claude): UI. Algo: Nexus admission and learning. Core (Codex): decisions and admin rule. |

### Connectors and marketplace

| | |
|---|---|
| **Web routes** | `/connectors`, `/connectors/[id]`, `/sources/*`, `/marketplace/*` (connectors, installed, org, publisher, platform-admin) |
| **Desktop** | — |
| **Roles and gates** | Org-admin and platform-admin marketplace pages exist for those roles. The publisher profile and billing load only for admins (`isAdmin`), and billing only once publishing is enabled. Install gating isn't verified in this map. |
| **UI states and claims** | No third-party favicon requests on cards. Install states. |
| **Evidence** | U: 14 web unit files. LR: `connector-detail-journey` on one connector's page (a remove with no answer says it couldn't be confirmed, reads the connector back and holds Remove, one request; Core's refusal of a remove shows its reason and says nothing was removed; a sync interval change with no answer says it couldn't be confirmed and reads the connector back; Core's refusal of it shows its reason and says nothing changed), Chromium/Firefox/WebKit at desktop size and Chromium at phone size. Core gates these writes with `manage_connectors` (members by default, viewers not), so the page has no Front role gate. SD: signed-in Freshservice Connect PASS on `7db9b36d` ([Integration](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638#issuecomment-7657782359)). Front's unmodified `freshservice-connect.signed-in` spec covered the empty hub, the hosted Connect stub and the populated hub on readback. Egress stayed denied; the one `connect.nango.dev` socket was a Chromium preconnect that sent no request. No live provider. AH: NOT RUN. |
| **Status** | **Partial** |
| **Owner** | Front (Claude): UI. Algo: connector integration. Core (Codex): grants and credentials. |

### API keys / OAuth for external access

| | |
|---|---|
| **Web routes** | `/settings?section=api-keys` (create, rotate and revoke; stored by Core, not yet accepted for sign in). OAuth: none. |
| **Desktop** | — |
| **Roles and gates** | Owners and admins manage keys (Core `require_admin`); members see only the notice. |
| **UI states and claims** | Front must not offer these as working. Every role sees that the Gravitre API does not accept keys for sign in yet; the header, empty state, new-key reveal and footer say keys start working when key sign in ships. |
| **Evidence** | Master Plan: "NOT STARTED for backend authorization; frontend scaffolds only". Core router: "Nothing in the API authenticates with these keys yet". LR: `api-keys-claims` (member and admin see the not-yet notice; no copy says a key already connects or calls Gravitre; a new key says it won't sign in yet), Chromium/Firefox/WebKit at desktop size and Chromium at phone size. AH: NOT RUN. |
| **Status** | **Unsupported** (Core) |
| **Owner** | Front (Claude): UI. Core (Codex): keys, scopes and OAuth. |

### Approvals

| | |
|---|---|
| **Web routes** | `/approvals`, `/trust-safety`, run page (execute, in-graph, batch), `/assignments/[id]` review, Home quick Approve |
| **Desktop** | Approvals view (undo window and recovery) |
| **Phone** | Approvals list and detail; `gravitre://open?view=appr&select=<id>` opens one approval, asking before any workspace switch (`51b40e03`, U: `open-link.test.tsx`) |
| **Roles and gates** | Decide needs `approve_writes`; members without it see no decide controls; a 403 removes them |
| **UI states and claims** | An unconfirmed decision is held on every surface with no second Approve. A refusal keeps Core's reason. Focus is kept and the change announced. |
| **Evidence** | U: 11 web unit files; desktop `store-approval-recovery`. LR: `approval-unconfirmed`, `run-approval-unconfirmed`, `assignment-approval-unconfirmed`. AH: NOT RUN. |
| **Status** | **Implemented** (U, LR); not certified |
| **Owner** | Front (Claude): UI, hold-on-unconfirmed. Core (Codex): the one approval authority. |

### Assignments and Push

| | |
|---|---|
| **Web routes** | `/assignments`, `/assignments/[id]`, `/assignments/new`, `/lite/*` |
| **Desktop** | Assignments view |
| **Phone** | Assignments list and detail; `gravitre://open?view=assign&select=<id>` opens one assignment, same rules (`51b40e03`, U: `open-link.test.tsx`) |
| **Roles and gates** | Read pinned to the workspace; edit and push per role |
| **UI states and claims** | An unconfirmed push is held across reloads and tabs. A later delivery time from Core is shown but doesn't release the hold. A refusal says nothing was pushed. |
| **Evidence** | U: lib 7 plus page tests. LR: `assignment-push-hold`, `-safeguard`, `-read-push` (24 checks). AH: NOT RUN. |
| **Status** | **Implemented**; durable reconciliation is Core's |
| **Owner** | Front (Claude): UI and the local hold. Core (Codex): durable Push reconciliation (per-attempt record). |

### Outcomes and Goals

| | |
|---|---|
| **Web routes** | `/goals`, `/goals/[id]`, `/objectives/[objectiveId]` (internal), `/plays/.../results/[outcomeId]`, `/outcomes` |
| **Desktop** | — |
| **Roles and gates** | Read per workspace; Goal-scoped |
| **UI states and claims** | Unmeasured, measured zero, incomplete. One receipt counts once, and a replay counts once. Credit goes only to the originating Goal, after verification. Each run gets a trace and a last-verified line. |
| **Evidence** | U: 25 web unit files; M1 harness: 50 passing, 1 skipped (environment UUID, one run/Goal/workspace/receipt across stages, source provenance, WebSocket refusal, separate UTC and Vancouver runs). LR: `governed-outcome-journey`, `outcome-trace`, `run-status-readback` (the redesigned Run outcome page from #645, read back by a signed-in owner across pending, refused, committed and verified: approval plus a receipt never reads as verified, a projection that claims verified is shown as the run's own report, "Not independently checked", and only Core's durable evidence for this run, workspace and environment shows "Independently measured · Verified"; the same evidence for another environment or workspace does not; synthetic fixtures, not Integration's exact-run fixture), `run-approval-unconfirmed` (unanswered execute, in-graph and batch approvals are held; a member gets no Approve or Reject). Desktop: `run-status-honesty` (an approval reads Approved; only Core's own verified status reads Verified).
LR, also on the Goal page:
- `goal-measurement-states`: pending measurements and measurements closed without credit, counted separately (`f8935898`).
- `goal-outcome-announce`: one persistent polite region, focus kept (`f32b5b9d`). Its mobile keyboard case fails about 1 run in 16 on `f37b0280`; under investigation, not counted as passing.
- `goal-workspace-switch`: a late reply from workspace A, success or error, changes nothing in B. Each read carries its own workspace scope, and B's own read is no longer refused as "workspace changed" (`f37b0280`).
- `goal-load-error`: a not-found Goal reads plainly with no server or database text, and the refusal is kept (`48e60e39`).
These are local fixtures. The workspace switch and the not-found message have **no** SD run and **no** human screen-reader closure.
SD: seeded signed-in Goal readback PASS on `f32b5b9d` ([Integration](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638#issuecomment-7658067309)). Partial, final-without-credit and fully credited: the route and Postgres credit the same metrics, pending and closed-without-credit are reported separately, and an outsider is refused with 404/403 and sees nothing. This is seeded evidence, not an M1 outcome. Open from that run:
- The ticket-count statement is shown next to a percent headline metric, giving "66.7% of 10%" and "Target reached". This waits for Core's metric contract; no display change, and workspace-wide current progress is not Goal credit.
- "Confirmed from this goal's Plays: Unknown".
- The outsider's database text is fixed in Front (`48e60e39`); Core still returns it from the legacy route.
J: **BLOCKED**. Algo's untouched captures (2691874d8) prove unknown → 1 credit → +0 on replay, but every stage is unverified: no capture context, a different Voice run, no Goal or receipt, environment not a UUID. 79ce705: NOT AVAILABLE. AH: NOT RUN. |
| **Status** | **Partial**: joined acceptance is open, the metric contract for the statement and headline is waiting on Core, and AT sign-off is not run |
| **Owner** | Front (Claude): ledger and outcome UI. Core (Codex): receipts and credit. Algo: joined same-run capture. |

### Reporting and audit

| | |
|---|---|
| **Web routes** | `/metrics`, `/metrics/business/[metricKey]`, `/intelligence/reports`, `/audit`, `/settings/audit`, `/activity` |
| **Desktop** | Activity view |
| **Roles and gates** | `/settings/audit` is admin-only in the web; export needs Core's per-role `audit_export` permission |
| **UI states and claims** | Export failure is stated, not silent. |
| **Evidence** | U: 7 web unit files. LR: `settings-audit-journey` on `/settings/audit` (a member gets the Admins only lock and exports nothing; exporting by keyboard keeps focus while preparing and after, with one request; Core's refusal of the export shows its reason; another failure says it can be tried again), Chromium/Firefox/WebKit at desktop size. AH: NOT RUN. |
| **Status** | **Partial** |
| **Owner** | Front (Claude): UI. Core (Codex): audit and report data. |

### Billing, subscriptions and entitlements

| | |
|---|---|
| **Web routes** | `/settings/billing`, `/settings/billing-usage`, `/settings/billing/checkout`, `/marketplace/billing`. API proxies: `/api/billing`, `/api/entitlements` |
| **Desktop** | Settings shows the plan |
| **Roles and gates** | Owner/admin manage billing. A 402 is scoped to the workspace that sent it, including late answers across tabs and environments. |
| **UI states and claims** | Trial, past due, and a late 402 shown in the right workspace only. Checkout goes to Core through `proxyToFastApi`. |
| **Evidence** | U: 8 web unit files. LR: billing-states shot and late-402 journeys (earlier package). AH: NOT RUN. The billing Playwright spec is skipped in hosted CI (Master Plan). |
| **Status** | **Partial**: no hosted billing run |
| **Owner** | Front (Claude): billing states and 402 handling. Core (Codex): billing, Stripe and entitlements. |

### MSP administration and client isolation

| | |
|---|---|
| **Web routes** | `/settings/clients`, `/settings/organizations`, workspace switcher, `/platform/cs-workspace` |
| **Desktop** | Workspace switch (store) |
| **Roles and gates** | M-OP is owner in the MSP org and member in a client org. Client data is shown only inside the client. Partner health grants follow Core's status. |
| **UI states and claims** | A switch drops late answers and stale admin answers. A grant timeout is "couldn't be confirmed", not a failure that invites a second grant. |
| **Evidence** | U: 6 web unit files; desktop `store-workspace-switch`. LR: `workspace-switch-authority` (same-tab, cross-tab and environment-switch cases); `msp-clients-isolation` on `/settings/clients` (member sees no join control; a cross-tab switch drops the client list and re-asks for the new org; a late client list isn't shown; a refused billing sync shows Core's reason after one call), desktop and phone, 9e3e478b2. AH: NOT RUN. |
| **Status** | **Implemented** (U, LR); partner grant panel is U only. Row-by-row evidence for the Clients onboarding journey is in the slice below. |
| **Owner** | Front (Claude): Clients UI and the workspace boundary. Core (Codex): MSP program, client relationships and wholesale billing. |

### Enterprise identity, federation and governance

| | |
|---|---|
| **Web routes** | `/settings/enterprise` (Command center), `/settings/federation`, `/settings/roles`, `/settings/security`, `/settings/environments`, `/admin/commercial` (P-A) |
| **Desktop** | — |
| **Roles and gates** | E-A only for writes. Scan, dismiss and snapshot are admin only, matching Core. Federation lists are keyed by user and workspace. |
| **UI states and claims** | A 403 makes the page read-only and moves focus to the heading. An action from a stale page sends nothing. |
| **Evidence** | U: 8 web unit files. LR: `enterprise-federation` on `/settings/federation` (a member sees a pending invite with no consent controls; an admin's refused accept shows Core's reason, stays pending and isn't retried; an accept answered after a workspace switch is never announced and the old partner isn't shown), desktop and phone, 9e3e478b2. Removing the post-answer guard fails the switch case on both. Roles: LR `settings-roles-journey` on `/settings/roles` (a member gets the Admins only lock with no editor; a failed load recovers on Try again; editing by keyboard keeps focus through a refused or unanswered save with one PUT, and hands it back when the editor closes), Chromium/Firefox/WebKit at desktop size. Security: LR `settings-security-journey` on `/settings/security` (a member gets no editable control and sends nothing; switching two factor or the session timeout by keyboard keeps focus while the save is out with one PATCH; Core's refusal says nothing changed and puts the switch back; a save with no answer says it couldn't confirm and reads the controls back instead of resending; a bad IP range is marked on the field and announced), Chromium/Firefox/WebKit at desktop size. AH: NOT RUN. SSO with a real identity provider: NOT RUN. |
| **Status** | **Partial**: roles and security have rendered keyboard journeys on fixtures; SSO with a real identity provider and SCIM are Core's; assistive technology NOT RUN |
| **Owner** | Front (Claude): UI. Core (Codex): federation consent, SSO/SCIM and admin policy. |

### Desktop shell

| | |
|---|---|
| **Web routes** | `/desktop/connect`, `/download` |
| **Desktop** | Sign-in, deep links, tray, shortcut, notifications, offline, update notice, StartupGate |
| **Roles and gates** | Per profile: production `gravitre://`, QA `gravitre-qa://`. Keychain entries are per app identifier. |
| **UI states and claims** | A profile and package mismatch won't start, and nothing is restored or requested first. Each app refuses the other's links and sessions. Update notice only; no in-app updater. The published feed (0.3.0) is behind the app (0.4.1): publishing it is a release step. |
| **Evidence** | U: vitest 101 (incl. `qa-isolation`: a missing or mismatched profile makes zero fetch and native calls; a session made for the other profile is removed, not restored), node 11 (incl. `release-feed-contract`), cargo 3. Runbook: `FRONT_006_DESKTOP_RUNBOOK.md` (Windows/macOS build, install, update, rollback, uninstall). Local unsigned `.deb`.
SD (Linux QA package only): Desktop→Web workspace continuity PASS on `f32b5b9d` ([Integration](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638#issuecomment-7658596149)), with a locally built, unsigned QA `.deb` on Ubuntu:
- Browser sign-in hands back the code only, with no token; one handoff, and a replayed link does not sign in again.
- "Open Gravitre" carries `ws`/`env`. The notice switches only on an explicit click, and a workspace the person isn't a member of is refused.
This is a signed-in Linux QA handoff result, **not** signed Windows/macOS acceptance. Open from that run: a hydration mismatch on `/home` with `ws`/`env`, seen in dev; Front will check it on an exact local production build.
ID/IS, signing, notarization: NOT RUN. |
| **Status** | **Partial**: Windows/macOS packaging, signing and devices are missing |
| **Owner** | Front (Claude): app, profiles and runbook. Release owner: signing, notarization, devices, updater key, feed. |

### Responsive web

| | |
|---|---|
| **Web routes** | All app routes at 5 widths |
| **Desktop** | — |
| **Roles and gates** | — |
| **UI states and claims** | No sideways scroll. The mobile toast clears the bottom nav. |
| **Evidence** | LR: `responsive-cases` and the 96-case audit, Chromium only. LR axe-core WCAG 2.2 A/AA (`accessibility-axe`): 16 pages × desktop and phone, 0 serious or critical violations after the contrast fixes in 28d470bed. WebKit, Firefox, screen readers and human review NOT RUN. |
| **Status** | **Partial** |
| **Owner** | Front (Claude): layouts and rendered checks. Release owner / QA: hosted roles, engines, human usability. |
| | Native mobile (FRONT-007) is postlaunch and outside this map. Its native evidence (Keychain/Keystore, cold deep link, microphone on a device) is **PENDING**: not run without a device. |

## Slice: MSP Settings → Clients onboarding (route × role × gate × state × evidence)

Launch-critical journey for #638. Development baseline: `303875c` (Clients changes from `930059f`; keyboard fixes in `303875c`). Each row cites one test by file and exact title. `apps/web/__tests__/meta/capability-map-evidence.test.ts` fails if a cited test is renamed or removed. Kinds: U = vitest with mocked Core; LR = pinned journey with fixtures, desktop 1280×800 and Pixel 7 in Chromium; the Clients specs below also pass in Firefox 151.0 and WebKit 26.5 at desktop size.

| Route | Role | Gate | State shown | Kind | Evidence |
|---|---|---|---|---|---|
| `/settings/clients` | S-O (owner, not a partner) | Owner/admin of a workspace that isn't a partner | Join invite | U | `apps/web/__tests__/settings/msp-clients.test.tsx` › “invites an owner of a normal workspace to join” |
| `/settings/clients` | S-M (member, not a partner) | Not owner/admin | Explains why; no join control | LR | `e2e/front-journey/msp-clients-isolation.spec.ts` › “a member of a workspace that isn't a partner sees why, with no join control” |
| `/settings/clients` | Partner member | Partner workspace, not owner/admin | Only owners and admins manage clients | U | `apps/web/__tests__/settings/msp-clients.test.tsx` › “tells partner members that only owners and admins manage clients” |
| `/settings/clients` | M-OP (partner owner) | Partner, owner/admin | Client list with wholesale, resale, margin and totals | U | `apps/web/__tests__/settings/msp-clients.test.tsx` › “lists clients with wholesale, resale, margin and totals” |
| `/settings/clients` | M-OP (partner owner) | Partner, no clients, billing not set up | How-it-works guide | U | `apps/web/__tests__/settings/msp-clients.test.tsx` › “shows the how-it-works guide when there are no clients and billing is not set up” |
| `/settings/clients?ws=…&env=…` (from desktop) | Any | Link names another workspace or environment | Locked: nothing from this workspace, no join/add/billing, no `/api/msp/*` read | LR | `e2e/front-journey/msp-clients-isolation.spec.ts` › “opened from desktop for another workspace: no join, add or billing control until the workspace matches” |
| `/settings/clients?ws=…&env=…` | Any | Link names another workspace | No overview or client subscription | U | `apps/web/__tests__/settings/msp-clients.test.tsx` › “shows nothing from this workspace and offers no join or add until the person switches” |
| `/settings/clients?ws=…&env=…` | Any | Link matches the active workspace | Subscribes to this workspace's partner program | U | `apps/web/__tests__/settings/msp-clients.test.tsx` › “subscribes to this workspace's partner program once the link matches” |
| Workspace switcher (shared nav) | Any | Link for another workspace or environment, or active one unknown | Clients link doesn't read the partner program | U | `apps/web/__tests__/lib/workspace-link.test.ts` › “is elsewhere for another workspace, another environment, or while the active one is unknown” |
| `/settings/clients` | M-OP | Another tab switches workspace | Drops the partner's clients and billing; asks again for the new workspace | LR | `e2e/front-journey/msp-clients-isolation.spec.ts` › “another tab switches the workspace: this tab drops the partner's clients and billing, and asks again for the new one” |
| `/settings/clients` | M-OP | Late answer for the previous workspace | Never shown in the new workspace | LR | `e2e/front-journey/msp-clients-isolation.spec.ts` › “a late client list for the previous workspace is never shown in the new one” |
| `/settings/clients` › Add client | M-OP | Create gets no answer (503) | Held: one POST, Create paused, survives reload | LR | `e2e/front-journey/msp-clients-isolation.spec.ts` › “a create with no answer (503) is held: one POST, Create paused, the hold survives a reload” |
| `/settings/clients` › Add client | M-OP | Create answered 409 | Held, not called “nothing was created” | LR | `e2e/front-journey/msp-clients-isolation.spec.ts` › “a create answered with a conflict (409) is held, not called 'nothing was created'” |
| `/settings/clients` › Add client | M-OP | Core refuses before writing (400/401/402/403/422) | Core's reason + “Nothing was created”; not held | LR | `e2e/front-journey/msp-clients-isolation.spec.ts` › “a refused create says nothing was created and isn't held” |
| `/settings/clients` › Add client | M-OP | Core refuses before writing | Pre-create refusal set is exactly 400/401/402/403/422 | U | `apps/web/__tests__/settings/msp-clients.test.tsx` › “says nothing was created only for Core's pre-create refusals” |
| `/settings/clients` (held) | M-OP | Same-name client appears in the list | Hold stays; the person confirms with “That's the one” | LR | `e2e/front-journey/msp-clients-isolation.spec.ts` › “a same-name client appearing in the list doesn't release the hold: the person confirms it” |
| `/settings/clients` (held) | M-OP | Hold in storage | Note explains it and points to Organizations | U | `apps/web/__tests__/settings/msp-clients.test.tsx` › “is held from storage: the note explains it and points to Organizations” |
| `/settings/clients` › Billing sync | M-OP | Core refuses the sync | Core's reason after one call; no retry | LR | `e2e/front-journey/msp-clients-isolation.spec.ts` › “a refused billing sync shows Core's reason and isn't retried” |
| `/settings/clients` › Add client | M-OP | Keyboard only | Opens with focus inside; Tab walks every create control in order and wraps | LR | `e2e/front-journey/msp-clients-keyboard.spec.ts` › “opens from the keyboard, keeps focus inside, and walks every create control in order” |
| `/settings/clients` › Add client | M-OP | Keyboard only, invalid price | Message next to the field, field marked invalid, focus kept; fixing it clears both | LR | `e2e/front-journey/msp-clients-keyboard.spec.ts` › “an invalid price is explained next to the field, focus stays there, and fixing it clears the message” |
| `/settings/clients` › Add client | M-OP | Keyboard only, Core refuses | Focus stays on Create while sending and after; reason announced above the dialog; one POST | LR | `e2e/front-journey/msp-clients-keyboard.spec.ts` › “a refused create keeps focus on Create, shows Core's reason on top, and a second Enter sends nothing” |
| `/settings/clients` › Add client | M-OP | Keyboard only, no answer | Dialog closes onto the held alert; focus back on the opener; one POST | LR | `e2e/front-journey/msp-clients-keyboard.spec.ts` › “a create with no answer closes the dialog onto the held note, focus back on the opener, one request” |
| `/settings/clients` › Add client | M-OP | Keyboard only, first client created | Focus lands on Add client when the empty-state button is gone | LR | `e2e/front-journey/msp-clients-keyboard.spec.ts` › “after the first client is created, focus lands on Add client (the empty-state button is gone)” |
| Desktop Settings › Clients | Any | Signed in | Opens web `/settings/clients` tagged with the session's workspace | U | `apps/desktop/src/__tests__/links-update-recovery.test.ts` › “opens Settings › Clients tagged with the session's workspace, like every other web link” |

**Not covered by this slice (open):**
- **Focus return on Escape, Cancel and Close** is covered by the same keyboard spec. Its three cases are generated from one loop (“closing with Escape | Cancel | Close hands focus back to the button that opened it”), so they are not cited as rows.
- **Hosted browser-to-database (disposable stack): PASS at `6cd0654`** ([run 48856742356](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/48856742356), GVT-MSP-02). That run covers real Auth sign-in, create (one POST, no Idempotency-Key), reload, independent SQL readback and unrelated-tenant refusal. The exact-tree rerun after the keyboard fix is reported on #638. This is CI on loopback, not gravitre.app and not production.
- **Idempotent create: BLOCKED on Core.** A held create is resolved by the person, because Core's create has no Idempotency-Key contract. Owner: Core.
- **J (joined): NOT RUN.**
- **Screen readers: NOT RUN.** Steps are in `FRONT_HUMAN_VERIFICATION_CHECKLIST.md` § B1 in steps.

## What this map shows is missing

1. **Rendered journeys.** There are none for Chat, connectors, reporting, or enterprise roles and security. These can be added locally with fixtures. MSP clients and federation now have route cases.
2. **Joined evidence.** Only the Goal capture exists. Signed-in disposable (SD) runs now cover Connect, the seeded Goal readback and the Linux QA Desktop handoff; none of them is joined, hosted or M1 evidence. The canvas rerun and native device checks are still pending. The Voice capture lacks the Goal and receipt fields (owner: Algo/Core).
3. **Hosted evidence.** None, by role (owner: release owner).
4. **Installed desktop.** None (owner: release owner).
5. **Assistive technology.** No screen-reader runs (QA; checklist B1). Firefox and WebKit now run the visual baselines and the Clients specs.

## Shared stage consumers (directive 2026-12-13: consumers and contracts per shared stage)

The directive numbers the shared stages 1–11, and that numbering lives in the Command Centre, which can't be reached from here. The canonical list in code is Core's semantic stages (`backend/app/services/lifecycle_envelope.py`, `CUSTOMER_STAGE`, 13 entries). Algo: please map the Command Centre's 1–11 onto these rows. Front adds no stage of its own: a stage Core doesn't send is not invented in any UI.

**Contracts**
- **A. Lifecycle envelope.** It lives in the conversation's `task_state.lifecycle_envelope` and is mirrored onto execution results. Core builds it with `build_lifecycle_envelope`. It carries the semantic stage, the customer stage, `execution_verified` and `uncertain`.
- **B. Write rollup.** It lives in the agent job's `result.outcome.status`, from `outcome_verification.outcome_from_tool_calls`. Its values are `completed`, `partial_success`, `verification_inconclusive` and `failed`.

**Stages and what web shows**

| Core semantic stage | Customer stage | Web AI workspace (contract A): status pill, helper presence, toasts, "Task completed" notification |
|---|---|---|
| PREPARED, APPROVED | accepted | Checking result ("Ready to execute" in the task panel) |
| AWAITING_APPROVAL | accepted | Checking result ("Awaiting approval"). The approval panel itself comes from `pending_task` |
| EXECUTING, VERIFYING, EXECUTED_UNVERIFIED | verifying | Checking result |
| VERIFIED, COMPLETED | verified | **Completed only when `execution_verified`**. Otherwise Checking result |
| FAILED | failed | Did not complete |
| REJECTED, CANCELLED | cancelled | Cancelled |
| OUTCOME_UNCERTAIN, AWAITING_RECONCILIATION | uncertain | Outcome unconfirmed, with no retry offered |

**Contract B readers.** Web Assignments, and the desktop and phone Assignments, Home, Today and car summaries:
- `verification_inconclusive` and `partial_success` show as **Not confirmed**: no Done badge and no completion notification.
- `failed` shows as **Failed**.
- `completed`, or no rollup at all (no writes), shows as **Done**.

**Not readers.** Companion Ask and Talk show only the assistant's text. They make no action-completion claim, so they read neither contract.

**Tests**
- `apps/web/__tests__/cross-client/shared-stage-consumers.test.ts` parses Core's `CUSTOMER_STAGE` from the Python source and pins every row above. It fails if Core adds or renames a stage.
- `apps/web/__tests__/cross-client/f01-run-state-trace.test.ts` checks that contract B, as read by web and the companion, agrees with contract A, as read by the workspace and helper presence.
