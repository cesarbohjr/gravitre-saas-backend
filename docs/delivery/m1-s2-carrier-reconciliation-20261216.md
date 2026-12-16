# M1 signed-in S2 carrier reconciliation (2026-12-16)

Status: BLOCKED. Do not dispatch another S2 run on caccf07, weaken approval/identity restrictions, or count this static check as product acceptance.

- Product: caccf07b1589620de944efe4241dc37a7b2156e3, tree a6dc55901071ce5f6cfe904e2284b3e2764b8ad4.
- Harness: da7e28f4e84bacf2a3b482e406710112b22a1881.
- Run 49826960831, artifact 17015291610: exact PostgreSQL 17 replay 355/355, zero missing/extra/duplicates; failed before slot 1 with ModuleNotFoundError, all 5 slots unverified, no ranking. Artifact does not identify the exact missing import. Static inspection identifies the absent top-level review module and five related module contracts.
- Prior integrated candidate: 099f55e71b180e182ce0df0b9fc907db4c454947 (common ancestor 59e9f19bf3e4ffeda5680dabac6c8ab16ccfa1f1; 68 and 122 commits on divergent sides).
- A static preflight on the local product tree (same tree as caccf07) reported six absent modules, three absent opt-in settings, and two absent RPC migration declarations. A source-only positive control using the exact prior integrated branch contract files reported no missing contracts. This does not establish runtime compatibility, or any same-build M1 gate.

## Reconciliation order

1. Prefer the previously integrated M1 candidate as the review baseline for merging, not as a certified build. Preserve the newer recovery/scope/approval safeguards from caccf07. Review changes against the common ancestor; do not overwrite a whole divergent module or replace real calls with fixture stubs.
2. Reconcile the scoped Nexus reviewer, attestor-only policy-default provenance, and immutable environment/policy reader with the canonical Core pending-review dependency. Require evidence of original recommendation lineage and no learned fallback; DB changes must be additive, reviewed and migration-order safe. No production flag enablement.
3. Reconcile signed-in qualification scope and configuration in the planner and scheduler; preserve synthetic scope only unless the existing loopback and exact organization/workspace checks are satisfied. Validate defaults off and negative control cases.
4. Port the real PostgreSQL scheduler rank and fresh shortfall proofs without losing the current dated receipt and revision fences. Require the same workspace, one saved revision and replay no-op.
5. Pin the resulting reconciled commit/tree and qualify focused changes first, then both signed-in journeys, AUTO-1–6, learning attribution and independent Master Plan review. No new autonomy expansion.

The added preflight is staged on this evidence-only checkpoint and not yet published to the registered workflow branch. It checks declared module symbols, configuration defaults, RPC declarations, and exact product commit/tree before any disposable bootstrap. It is necessary, not sufficient; do not mark M1 certified from this check.
