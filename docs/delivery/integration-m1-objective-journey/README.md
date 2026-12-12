# Integration M1: signed-in client Objective journey (disposable stack)

Source `34712c298a3d114a2e3c469a483dd20921bc2e47`, tree `ff6dabf0013cf89f5d9f3579cea52ee544e6615e`.
This is verification evidence, not a certification. Every tenant is synthetic.

## How it ran

- **Stack:** `scripts/ci/qualify-msp-first-client.sh` in bootstrap-only mode (`MSP_BOOTSTRAP_ONLY=1`). It ran locally in an isolated container with no deploy permissions. Local differences from CI:
  - The GitHub-runner, ref and Docker-version assertions were skipped.
  - The migration count was raised from 329 to 330 (see finding 1).
  - The pinned `gotrue:v2.197.0` image was pulled from `ghcr.io` and re-tagged under its `public.ecr.aws` name (digest `sha256:1736a63078f5…`).
- **Database:** full ledger 330/330, including `20261211090000_objective_atomic_reviewer_claim.sql`. It was applied only to the disposable database.
- **Identities:** real GoTrue sign-up and password tokens. Each user's workspace comes from the sign-up trigger.
- **Routes:** `journey.py` drives the real routers (organizations, MSP program, connectors, goals, plays, workflows) with those tokens. Nothing is mocked, and nothing is written to the database directly.
- **Evidence:** `journey-redacted.json` keeps the step names, status codes and decisive fields.

## Path and first breaks

| # | Step | Result |
|---|---|---|
| 1 | Sign-up workspaces for an MSP owner and a client owner | 200, Node plan, trialing |
| 2 | MSP enrolls, then requests a link to the client | 200, then 201 `pending_client_approval` |
| 3 | Client approves `full` access for the MSP owner | 200. The MSP owner becomes a distinct admin of the client workspace. |
| 4 | Objective plan, then save ("Reduce SLA breaches by 20% this quarter") | 200, verdict `blocked`, 0 runnable steps (no support-desk connection) |
| 5 | Create a Freshservice connection with **no credentials** | 201. The connections list shows `status=error`, `authStatus=misconfigured`, `executable=false`. |
| 6 | Play readiness `sla-rescue` | Freshservice **AVAILABLE**, Act-with-approval earned (**defect, finding 3**) |
| 7 | Install `sla-rescue` in Act with approval mode, then replan | 200. Replan lists `connected: ["freshservice"]` and adds 6 Plays. |
| 8 | `POST /api/workflows` | **500** `NameError: resolve_entitlements` (finding 4). The local patch gives 201. |
| 9 | Bind the workflow to `sla-rescue` | 200 |
| 10 | `POST /api/workflows/{id}/versions` | **403** `Upgrade required: versioning` (Node plan) |
| 11 | Execute the Objective | 200, `started: []`. `sla-rescue` reports "Linked workflow has no active definition". **Hard stop.** |

The reviewer approval and the single claim of the same run were **not reached**. This journey records no approval, claim, receipt or outcome result.

## Findings (owner)

1. **CI (Integration/MSP):** `qualify-msp-first-client.sh` asserts exactly 329 migrations, but `development` has 330. The MSP qualification and browser-journey bootstraps would fail at the current head. Their path filters don't watch `supabase/migrations/**`, so nothing re-ran them.
2. **Core (workspaces):** `POST /api/organizations` (Create workspace) creates no `production` environment. Objective creation in that workspace returns 409 "Objective workspace is unavailable" until something calls `GET /api/environments`. In Web, only Settings → Trust & Safety → Environments does that. Sign-up workspaces and other membership paths do seed the environment.
3. **Core (capabilities/readiness):** Play readiness and Objective planning count a connection by its stored row status. `POST /api/connectors` stores `healthy`, while the availability service reports `misconfigured`, not executable. The result is that Act with approval is earned on an unauthenticated connection, and planning counts it as connected. The authorized-connection step is therefore **not proven**, and readiness should fail closed here.
4. **Core (workflows):** `create_workflow_route` calls `resolve_entitlements` but never imports it (ruff `F821`). The same code is on `main`, so `POST /api/workflows` (Workflows → New) should 500 for every caller.
5. **Product/Core (plans):** Objective-claimed Play runs require an active workflow version. Creating a version requires the `versioning` feature, and the Node plan has `versioning: False`. So no Objective can start on a Node workspace through the customer path. Node is the sign-up trial plan and the plan used for linked clients. Either the gate, the default plan or the active-definition requirement needs a decision.

A workspace the MSP creates (`POST /api/msp/program/clients`) has only the MSP owner as a member. Inviting a member needs email, and email is excluded from this stack. The full-access link is therefore the only product path to a distinct reviewer here.

## M1 registered run (journey_m1.py), development `eb272826`

Uses Core's provider-free Nango/Freshservice stand-in (`backend/tests/e2e/nango_freshservice_fixture_server.py`, contract `docs/delivery/m1-acceptance-fixture.md`). Run from `backend/` against a stack from `MSP_BOOTSTRAP_ONLY=1 scripts/ci/qualify-msp-first-client.sh`, with the Marketplace catalog seeded (platform setup).

- First failing step: **2**. `POST /api/connectors/managed-auth/freshservice/session` returns 503 `INTERACTIVE_OAUTH_UNAVAILABLE`. Freshservice is a BASIC Nango provider; Core connectors owns this, plus a product decision.
- Diagnostics D1–D5 (not the customer path) confirm fail-closed readiness: `EXTERNAL_CONNECTION_REQUIRED`, ACT WITH APPROVAL refused 409, Marketplace connector blocker only, nothing started, stand-in saw no connection, read or write.
- Receipt: issue #638 comment 7647583238.

## M1 acceptance assertions (test-only, synthetic records)

FIXTURE: these qualify the assertions. They are not M1 acceptance.

- **Candidate:** `6c5badf02` / tree `84525b60e`, which is development `090b1c62` plus two test-only files (commits `bae00423d` and `6c5badf02`) and no product change.
- **Verdict:** `m1_acceptance.evaluate(readback)` decides A1–A9 from raw rows and does not import the product. It returns `assertions_pass` and `m1_accepted` separately. Only a registered readback with a candidate SHA and tree and no diagnostic substitute can be accepted. A substitute counts whether it is declared as a `JOURNEY_SELFTEST_*` switch or visible in the rows (self-test attestor handoff, ACTIONED on a run that did not complete).
- **A9 (source match):** every credited result must name the connector, environment, provider account and record its measurement re-read, and each must equal the original authorized write's. Missing on either side fails. Today's product rows record no measurement source, so A9 fails on them until the measurement owner adds it (gap in `intake-f1-c1-o1-reviewer.json`).
- **Tests:** `test_m1_acceptance_assertions.py` has 63 cases (50 before A9):
  - the positive case;
  - the directive's three negatives: approval without a receipt, missing independent measurement, duplicate credit;
  - replay drift;
  - binding and independence negatives;
  - a cross-check against the product's `credit_objective_results`.
- **Real rows:** `m1_readback_check.py` runs the verdict on disposable rows. The self-test matrix's runs fail only A1, because the run ends `verification_inconclusive` (Core F2).
- **Evidence:** full results and the receipts still needed from owners are in `m1-acceptance-assertions.json`.

## Intake and candidates after "Do all 3" (F1, C1, O1, reviewer)

Full record: `intake-f1-c1-o1-reviewer.json`. None of this is M1 acceptance, and nothing was pushed to `development`.

- **F1:** Core's patch `dd794e46` was taken in on development `9d0d04bff` (tree `8fa878b3a`). Its own tests and the write-path PostgreSQL suites pass. With its dispatch hook reverted, the throttled case comes back `uncertain`.
- **C1:** Core's selector `3490c030`, with test head `9e9b78eb` merged onto development `9d0d04bff` (tree `18eaec4c9`). C1 and Nexus pass 15; the full database suite passes 448 with 10 skipped. With the selector reverted, 6 fail.
- **O1:** `patches/o1-actioned-observed-recommendation.patch` (applies to `9d0d04bff`). It adds the migration file `20261212110000_objective_actioned_observed_recommendation.sql`, applied only to disposable clusters.
- **Reviewer:** `patches/nexus-goal-reviewer-factory.patch` (applies to the C1 intake tree `18eaec4c9`). Default off. This is Nexus factory evidence, not M1.
- **F1b option:** `patches/f1b-option-bounded-refill-wait.patch`, Integration's bounded wait for a refill before commit. It is held for the connector limits owner's review.
