# Gravitre — engineering command centre

**Start here on [development](https://github.com/cesarbohjr/gravitre-saas-backend/tree/development).** This is the permanent navigation page for every founder, Codex, Claude, ChatGPT or other engineering agent. It links to the existing authoritative documents rather than copying them into divergent plans. Read the latest versions directly from `development`; historical SHA links are evidence only.

## One-click source of truth

| What | Authoritative source |
| --- | --- |
| Mandatory instructions for **every** agent, continuity, test reuse and no duplicate work | [AGENTS.md](AGENTS.md) |
| Whole-system architecture, Core/Nexus/Voice/Front, M1–M3 and dependency sequencing | [Gravitre Master Plan](docs/delivery/GRAVITRE_MASTER_PLAN.md) |
| M1 acceptance, S1/S2, AUTO-1–6, same-build certification | [M1 acceptance checklist](docs/delivery/M1_ACCEPTANCE_CHECKLIST.md) |
| All 43 findings, implementation status and closure evidence | [43-finding remediation register](docs/delivery/master-qa-remediation-register.v2.json) |
| Durable engineering history and prior evidence | [Consolidation/evidence ledger](docs/delivery/branch-consolidation-20261216/README.md) |
| Approved research/approval sequencing | [Research reconciliation](docs/delivery/branch-consolidation-20261216/approved-research-reconciliation.md) |
| Current blockers, decisions, approvals, and next action | [Engineering command centre — issue #638](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638) |
| Voice real-device evidence requirements | [Voice V7 physical run kit](docs/delivery/voice-v7-physical-run-kit.md) |
| Exact-build workflow status | [Development Actions](https://github.com/cesarbohjr/gravitre-saas-backend/actions?query=branch%3Adevelopment) |

## Mandatory operating sequence

1. **Read, don't rediscover:** verify current `development` SHA/tree, AGENTS.md, the Master Plan, existing checklists, the 43 findings and latest issue #638 checkpoint.
2. **Map before changing:** identify the canonical owner/component and all affected requirement IDs across Core, Nexus, Voice, Front, Integration and M1/M2/M3. Do not create disconnected frontend/backend systems or duplicate execution authorities.
3. **Credit what is already done:** preserve previously passing evidence and checked-off work. Run only new or materially invalidated tests, **except** required same-build integration, security and certification gates. Prior-build evidence never falsely certifies a changed build.
4. **Close every satisfied requirement:** update all affected existing checklists/registers with implemented SHA, exact test/run/artifact, acceptance conditions met, reviewer status and remaining gaps. Partial progress is not a certified PASS.
5. **Leave the next agent a handoff:** record completed work, evidence, blockers, owner and the **next executable action** in the existing delivery records and issue #638. Continue from that action, not from the beginning.

**Non-negotiable:** only direct, non-force commits to `development`; no new branches or PRs, no changes to `main`, no production/paid operations without separate authorization, and no weakening security or acceptance criteria. The links above are navigation, not evidence that unfinished M1–M3 gates have passed.

## Current status

**Building / not certified.** Read the latest issue #638 checkpoint and exact-commit Actions results for current status; do not freeze a stale percentage or CI snapshot in this README.
