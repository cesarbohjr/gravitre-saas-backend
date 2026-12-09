# FRONT-002: capability-to-experience map (web and desktop)

**Source:** Front head at `28d470bed` (port of common source 4ae2a4bb).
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
| **AH** | Hosted | Authenticated hosted run, by role |
| **ID/IS** | Installed | Desktop installed on devices, unsigned/signed |

No capability has J, AH or ID/IS evidence, apart from what the J column states.

## Status meanings

| Status | Meaning |
|---|---|
| **Implemented** | Present in source with Front tests. Not certified. |
| **Partial** | Present, but a part named in the row is missing or unverified. |
| **Gated** | Intentionally shown only to some roles, plans or environments. |
| **Unsupported** | Not offered. Front must not imply it is. |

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
| **Evidence** | U: 18 web unit files; desktop `ask-stops-with-its-workspace`. LR: none dedicated (only within the governed-outcome journey). J: NOT RUN. AH: NOT RUN. |
| **Status** | **Partial**: no dedicated rendered Chat journey and no hosted run |

### Voice

| | |
|---|---|
| **Web routes** | Voice in `/ai`. API proxies: `/api/voice/session/turn` and `/cancel` |
| **Desktop** | Voice view (microphone choice and recovery) |
| **Roles and gates** | Same scope as Chat. Shares authority and the lifecycle envelope with Chat. |
| **UI states and claims** | Unavailable when the stream closes before its first byte (DEC-016), with no retry. Interruption and cancel. Outcome readout only from Core's readout. Microphone failures are named on desktop. |
| **Evidence** | U: 38 web unit files; DEC-016 loopback 8/8; desktop microphone 4. LR: smoke only (unreachable → 502 "Voice service unavailable"). J: **BLOCKED**. Algo's Voice readout is for a different run and lacks Goal and receipt fields. AH, ID: NOT RUN. |
| **Status** | **Partial**: live transport (DEC-015 contract) and joined capture are missing |

### Agents

| | |
|---|---|
| **Web routes** | `/agents`, `/agents/[id]/*`, `/agents/new`, `/agents/swarm`, `/intelligence/agents`, `/multi-agent-run` |
| **Desktop** | Agent choice per workspace (inside Ask) |
| **Roles and gates** | Create and edit require admin (`isOrgAdmin` checks); members read |
| **UI states and claims** | List, detail, capabilities, knowledge, memory, chat. Training freezes creation during persistence. |
| **Evidence** | U: 22 web unit files; desktop `agent-choice-per-workspace`. LR: responsive shots only. AH: NOT RUN. |
| **Status** | **Partial**: no rendered role journey |

### Plays and workflows

| | |
|---|---|
| **Web routes** | `/plays`, `/plays/[key]`, `/plays/[key]/results/[outcomeId]`, `/workflows/*`, `/schedules`, `/runs`, `/runs/[id]` |
| **Desktop** | Deep links to web |
| **Roles and gates** | Start needs write permission, and writes pause for approval. Admin-only retry. Top Recommendations sit within Plays. |
| **UI states and claims** | An unconfirmed Play start is held across reloads per user, workspace and installation, with no duplicate runs. The pipeline and calendar show honest truncation. |
| **Evidence** | U: 12 web unit files. LR: `play-start-safeguard`, responsive. AH: NOT RUN (the Plays production acceptance workflow needs a human). |
| **Status** | **Implemented** (U, LR); not certified |

### Nexus (intelligence and recommendations)

| | |
|---|---|
| **Web routes** | `/intelligence/*` (data, learning, memory, models, performance, predictive, reports), `/home` recommendations, `/admin/intelligence` |
| **Desktop** | Home summary |
| **Roles and gates** | Enterprise Command center scan, dismiss and snapshot are admin only (c462ca4). Home recommendation gating isn't verified in this map. P-A has its own admin pages. |
| **UI states and claims** | Recommendations are advisory only. Learning-admission rejection is shown as rejected, not learned. |
| **Evidence** | U: 55 web unit files. LR: responsive shots only. J: Nexus rejected the joined run as unmeasured (Master Plan bounded evidence). AH: NOT RUN. |
| **Status** | **Partial**: Decision Genome and positive learning aren't certified (Core/Nexus) |

### Connectors and marketplace

| | |
|---|---|
| **Web routes** | `/connectors`, `/connectors/[id]`, `/sources/*`, `/marketplace/*` (connectors, installed, org, publisher, platform-admin) |
| **Desktop** | — |
| **Roles and gates** | Org-admin and platform-admin marketplace pages exist for those roles. The publisher profile and billing load only for admins (`isAdmin`), and billing only once publishing is enabled. Install gating isn't verified in this map. |
| **UI states and claims** | No third-party favicon requests on cards. Install states. |
| **Evidence** | U: 14 web unit files. LR: none dedicated. AH: NOT RUN. |
| **Status** | **Partial** |

### API keys / OAuth for external access

| | |
|---|---|
| **Web routes** | Settings scaffolds only |
| **Desktop** | — |
| **Roles and gates** | — |
| **UI states and claims** | Front must not offer these as working. |
| **Evidence** | Master Plan: "NOT STARTED for backend authorization; frontend scaffolds only". |
| **Status** | **Unsupported** (Core) |

### Approvals

| | |
|---|---|
| **Web routes** | `/approvals`, `/trust-safety`, run page (execute, in-graph, batch), `/assignments/[id]` review, Home quick Approve |
| **Desktop** | Approvals view (undo window and recovery) |
| **Roles and gates** | Decide needs `approve_writes`; members without it see no decide controls; a 403 removes them |
| **UI states and claims** | An unconfirmed decision is held on every surface with no second Approve. A refusal keeps Core's reason. Focus is kept and the change announced. |
| **Evidence** | U: 11 web unit files; desktop `store-approval-recovery`. LR: `approval-unconfirmed`, `run-approval-unconfirmed`, `assignment-approval-unconfirmed`. AH: NOT RUN. |
| **Status** | **Implemented** (U, LR); not certified |

### Assignments and Push

| | |
|---|---|
| **Web routes** | `/assignments`, `/assignments/[id]`, `/assignments/new`, `/lite/*` |
| **Desktop** | Assignments view |
| **Roles and gates** | Read pinned to the workspace; edit and push per role |
| **UI states and claims** | An unconfirmed push is held across reloads and tabs. A later delivery time from Core is shown but doesn't release the hold. A refusal says nothing was pushed. |
| **Evidence** | U: lib 7 plus page tests. LR: `assignment-push-hold`, `-safeguard`, `-read-push` (24 checks). AH: NOT RUN. |
| **Status** | **Implemented**; durable reconciliation is Core's |

### Outcomes and Goals

| | |
|---|---|
| **Web routes** | `/goals`, `/goals/[id]`, `/objectives/[objectiveId]` (internal), `/plays/.../results/[outcomeId]`, `/outcomes` |
| **Desktop** | — |
| **Roles and gates** | Read per workspace; Goal-scoped |
| **UI states and claims** | Unmeasured, measured zero, incomplete. One receipt counts once, and a replay counts once. Credit goes only to the originating Goal, after verification. Each run gets a trace and a last-verified line. |
| **Evidence** | U: 25 web unit files; M1 harness 22 + 11. LR: `governed-outcome-journey`, `outcome-trace`. J: **BLOCKED**. Goal capture exists; Voice capture lacks fields. AH: NOT RUN. |
| **Status** | **Partial**: joined acceptance is open |

### Reporting and audit

| | |
|---|---|
| **Web routes** | `/metrics`, `/metrics/business/[metricKey]`, `/intelligence/reports`, `/audit`, `/settings/audit`, `/activity` |
| **Desktop** | Activity view |
| **Roles and gates** | Role gating of audit export isn't verified in this map |
| **UI states and claims** | Export failure is stated, not silent. |
| **Evidence** | U: 7 web unit files. LR: none dedicated. AH: NOT RUN. |
| **Status** | **Partial** |

### Billing, subscriptions and entitlements

| | |
|---|---|
| **Web routes** | `/settings/billing`, `/settings/billing-usage`, `/settings/billing/checkout`, `/marketplace/billing`. API proxies: `/api/billing`, `/api/entitlements` |
| **Desktop** | Settings shows the plan |
| **Roles and gates** | Owner/admin manage billing. A 402 is scoped to the workspace that sent it, including late answers across tabs and environments. |
| **UI states and claims** | Trial, past due, and a late 402 shown in the right workspace only. Checkout goes to Core through `proxyToFastApi`. |
| **Evidence** | U: 8 web unit files. LR: billing-states shot and late-402 journeys (earlier package). AH: NOT RUN. The billing Playwright spec is skipped in hosted CI (Master Plan). |
| **Status** | **Partial**: no hosted billing run |

### MSP administration and client isolation

| | |
|---|---|
| **Web routes** | `/settings/clients`, `/settings/organizations`, workspace switcher, `/platform/cs-workspace` |
| **Desktop** | Workspace switch (store) |
| **Roles and gates** | M-OP is owner in the MSP org and member in a client org. Client data is shown only inside the client. Partner health grants follow Core's status. |
| **UI states and claims** | A switch drops late answers and stale admin answers. A grant timeout is "couldn't be confirmed", not a failure that invites a second grant. |
| **Evidence** | U: 6 web unit files; desktop `store-workspace-switch`. LR: `workspace-switch-authority` (same-tab, cross-tab and environment-switch cases). AH: NOT RUN. |
| **Status** | **Implemented** (U, LR); partner grant panel is U only |

### Enterprise identity, federation and governance

| | |
|---|---|
| **Web routes** | `/settings/enterprise` (Command center), `/settings/federation`, `/settings/roles`, `/settings/security`, `/settings/environments`, `/admin/commercial` (P-A) |
| **Desktop** | — |
| **Roles and gates** | E-A only for writes. Scan, dismiss and snapshot are admin only, matching Core. Federation lists are keyed by user and workspace. |
| **UI states and claims** | A 403 makes the page read-only and moves focus to the heading. An action from a stale page sends nothing. |
| **Evidence** | U: 8 web unit files. LR: responsive shot only (federation and roles unit only). AH: NOT RUN. SSO with a real identity provider: NOT RUN. |
| **Status** | **Partial** |

### Desktop shell

| | |
|---|---|
| **Web routes** | `/desktop/connect`, `/download` |
| **Desktop** | Sign-in, deep links, tray, shortcut, notifications, offline, update notice, StartupGate |
| **Roles and gates** | Per profile: production `gravitre://`, QA `gravitre-qa://`. Keychain entries are per app identifier. |
| **UI states and claims** | A profile and package mismatch won't start. Each app refuses the other's links. Update notice only; no in-app updater. |
| **Evidence** | U: vitest 88, node 7, cargo 3. Local unsigned `.deb`. ID/IS: NOT RUN. |
| **Status** | **Partial**: Windows/macOS packaging, signing and devices are missing |

### Responsive web

| | |
|---|---|
| **Web routes** | All app routes at 5 widths |
| **Desktop** | — |
| **Roles and gates** | — |
| **UI states and claims** | No sideways scroll. The mobile toast clears the bottom nav. |
| **Evidence** | LR: `responsive-cases` and the 96-case audit, Chromium only. LR axe-core WCAG 2.2 A/AA (`accessibility-axe`): 16 pages × desktop and phone, 0 serious or critical violations after the contrast fixes in 28d470bed. WebKit, Firefox, screen readers and human review NOT RUN. |
| **Status** | **Partial** |
| | Native mobile (FRONT-007) is postlaunch and outside this map. |

## What this map shows is missing

1. **Rendered journeys.** There are none for Chat, Agents, connectors, reporting, or enterprise federation and roles. These can be added locally with fixtures.
2. **Joined evidence.** Only the Goal capture exists. The Voice capture lacks the Goal and receipt fields (owner: Algo/Core).
3. **Hosted evidence.** None, by role (owner: release owner).
4. **Installed desktop.** None (owner: release owner).
5. **Browser engines and assistive technology.** No WebKit, Firefox or screen-reader runs (QA).
