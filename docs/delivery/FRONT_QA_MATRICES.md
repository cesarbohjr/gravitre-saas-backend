# Front QA matrices: preregistered, NOT RUN

**Owner:** Front (Claude) prepared these matrices. Each row names who must run it.
**Status:** every row is **NOT RUN**. Nothing here is a result.

These matrices are fixed **before** any session. The tasks, pass criteria and stopping rules below can't be changed after the first participant or device run without recording a dated amendment that gives the reason. A row passes only on the stated evidence. Local fixture runs, dev-server runs and agent reviews never stand in for a row.

Local automated results (separate engines, build-backed) are in `FRONT_T4_VERIFICATION.md`.

---

## 1. Human usability (moderated, think-aloud)

**Prerequisites:**
- **Participants:** at least 5 per persona; none may be a Gravitre employee or contractor.
- **Consent:** a signed consent form and recording permission.
- **Environment:** a hosted non-production workspace seeded with synthetic data (no customer data).
- **Accounts:** one authorized test account per role.
- **Moderator:** QA or Design runs the sessions.

**Personas:**
- **SMB:** owner, member.
- **MSP:** operator in a client.
- **Enterprise:** admin, member.

**Measures per task:**
- **Completion:** unaided, aided, or failed.
- **Time on task.**
- **Errors:** wrong control, wrong workspace, or a repeated action.
- **SEQ** (1–7).
- **Truth check:** after the task, the participant states the outcome, such as "was it pushed?" or "is it verified?". A wrong belief is scored as a failure even when the task completed.

**Pass:**
- at least 80% unaided completion per task and persona;
- no participant believes an unconfirmed action happened;
- median SEQ of 5 or more.

**Stop rule:** stop the study and file a defect if 2 or more participants in a persona hold a wrong belief about the same outcome.

| # | Task | Persona(s) | Route(s) | Status | Prerequisite missing |
|---|---|---|---|---|---|
| U1 | Create a Goal and say what counts as success | SMB owner | `/goals` | NOT RUN | participants, hosted workspace |
| U2 | Start a Play and say whether it needs approval | SMB owner | `/plays`, `/plays/[id]` | NOT RUN | same |
| U3 | Approve a pending request; then say whether it was applied | SMB member, Ent. admin | `/approvals` | NOT RUN | same |
| U4 | After a network drop during approve, say what happened and what to do | SMB member | `/approvals` | NOT RUN | same, plus a controllable network |
| U5 | Read a run's outcome: verified, pending or unmeasured | SMB member | `/runs/[id]`, `/goals/[id]` | NOT RUN | same |
| U6 | Switch to a client workspace and approve only there | MSP operator | workspace switcher, `/assignments` | NOT RUN | same, plus an MSP-linked client |
| U7 | Push a deliverable; after an uncertain answer, decide whether to push again | MSP operator | `/assignments/[id]` | NOT RUN | same |
| U8 | Accept a partner invite; then say whether the partnership is active | Ent. admin | `/settings/federation` | NOT RUN | same, plus a second org |
| U9 | As a member, find out why you can't change enterprise settings | Ent. member | `/settings/enterprise` | NOT RUN | same |
| U10 | Ask Voice about a Goal's outcome and say where the answer came from | SMB owner | `/ai` (Voice) | NOT RUN | same, plus live Voice (DEC-015, owner Algo) |

---

## 2. Screen readers (VoiceOver, NVDA)

**Prerequisites:**
- **Hardware:** a physical Mac with macOS 15 or later (VoiceOver with Safari), an iPhone with iOS 18 or later (VoiceOver with Safari), and a Windows 11 PC (NVDA 2025.x with Firefox ESR and Chrome).
- **Environment:** a hosted non-production workspace and test accounts.
- **Tester:** an experienced screen-reader user, QA or an accessibility specialist.

**Pass per cell:**
- every control is announced with its name, role and state;
- each state change is announced: pending, unconfirmed, refused, verified, workspace changed;
- focus is never lost or moved unexpectedly;
- the task completes with the keyboard or gestures only.

**Combinations:**
- **VO-mac:** VoiceOver on macOS with Safari.
- **VO-iOS:** VoiceOver on iOS with Safari.
- **NVDA-FF:** NVDA with Firefox.
- **NVDA-Ch:** NVDA with Chrome.

**Amendment, 2026-12-28 (owner decision, before any run).** VO-mac and NVDA-Ch are required for the first private pilot. VO-iOS and NVDA-FF move to broader launch validation. Reason: the pilot is limited in scope. No cell, criterion or flow is removed, and every cell stays NOT RUN. See [`PRIVATE_PILOT_CHECKLIST.md`](PRIVATE_PILOT_CHECKLIST.md).

| # | Flow | VO-mac | VO-iOS | NVDA-FF | NVDA-Ch | Prerequisite missing |
|---|---|---|---|---|---|---|
| S1 | Sign in and pick a workspace | NOT RUN | NOT RUN | NOT RUN | NOT RUN | devices, tester, hosted accounts |
| S2 | Approvals: approve, then hear the unconfirmed or refused state | NOT RUN | NOT RUN | NOT RUN | NOT RUN | same |
| S3 | Goal detail: hear the outcome state and the last-verified line | NOT RUN | NOT RUN | NOT RUN | NOT RUN | same |
| S4 | Run detail: execute approval, with the hold after an unconfirmed answer | NOT RUN | NOT RUN | NOT RUN | NOT RUN | same |
| S5 | Assignment push: hold, then reconcile | NOT RUN | NOT RUN | NOT RUN | NOT RUN | same |
| S6 | Workspace switch: hear that the page changed scope | NOT RUN | NOT RUN | NOT RUN | NOT RUN | same |
| S7 | Enterprise read-only state after a 403 (focus moves to the heading) | NOT RUN | NOT RUN | NOT RUN | NOT RUN | same |
| S8 | Federation: accept refused, then hear Core's reason | NOT RUN | NOT RUN | NOT RUN | NOT RUN | same |
| S9 | Voice: start, interrupt, unavailable state (DEC-016) | NOT RUN | NOT RUN | NOT RUN | NOT RUN | same, plus live Voice |
| S10 | Desktop app: sign-in and the approval notification | NOT RUN | — | NOT RUN | — | signed desktop builds (release owner) |

---

## 3. Hosted by role on gravitre.app

**Prerequisites:**
- **Authorization:** explicit authorization to sign in to production.
- **Accounts:** one authorized account per role in non-customer orgs.
- **Deploy alignment:** the Vercel deploy matches the merged commit, and Railway `/health` `git_sha` matches `main` (AGENTS.md).
- **Plays workflow:** the Plays production acceptance workflow is dispatched by a human.

**Per cell:**
- route loads, with no console errors;
- role gates are as mapped in FRONT-002;
- the visible state matches Core;
- the evidence is a screenshot, plus the request ID for actions.

| Route | SMB owner | SMB member | MSP operator (client) | Ent. admin | Ent. member | Platform admin | Prerequisite missing |
|---|---|---|---|---|---|---|---|
| `/goals`, `/goals/[id]` | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | — | authorization, accounts |
| `/plays`, `/workflows`, `/schedules` | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | — | same, plus the Plays acceptance workflow |
| `/approvals` | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | — | same |
| `/runs/[id]` | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | — | same |
| `/assignments`, `/assignments/[id]` | — | — | NOT RUN | — | — | — | same, plus an MSP-linked client |
| `/settings/clients` | — | — | NOT RUN | — | — | — | same |
| `/settings/enterprise`, `/roles`, `/security` | — | — | — | NOT RUN | NOT RUN | — | same |
| `/settings/federation` | — | — | — | NOT RUN | NOT RUN | — | same, plus a partner org |
| `/settings/billing` | NOT RUN | NOT RUN | — | NOT RUN | — | — | same, plus Stripe test mode |
| `/ai` (Chat, Voice) | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | — | same, plus live Voice (DEC-015) |
| `/admin/commercial` | — | — | — | — | — | NOT RUN | same, plus a platform admin account |
| Desktop app (Win/mac) | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | — | signed builds and devices (release owner) |

"—" marks a role the route doesn't serve; FRONT-002 records that gate.
