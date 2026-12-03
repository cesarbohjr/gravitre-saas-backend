# Joined Nexus receipt-to-planner acceptance proof

This test joins prior isolated proofs without activating runtime learning. It starts from two **synthetic** governed write receipts for the same CRM record and plan. Input snapshots are stored and reloaded from disposable PostgreSQL. Only one receipt has the modeled independently verified outcome. The real attribution resolver identifies that exact plan step, and the test-only scoped PostgreSQL functions apply its preference once.

The actual IntelligenceRouter model-selection stage, ModelSelector, and strategy preference algorithm consume the result using a **test-only** state reader that requires tenant, environment, consumer, policy version, exact task segment and strategy. Equal historical strategy scores are fixture inputs; no provider call is made. The expected behavior is standard → fast → standard after audited rollback. Another environment, tenant, consumer, policy or task must stay at standard. Provider execution without verification and withdrawn consent do not authorize learning, and replay after rollback cannot reapply the event.

To replay with the locked dependencies and private PostgreSQL, run from `backend`:

```sh
GRAVITRE_PG_LOOPBACK=1 python -m pytest -q tests/db/test_nexus_governed_receipt_planner_pg.py tests/db/test_nexus_environment_scope_pg.py tests/db/test_nexus_versioned_strategy_learning_pg.py
```

This joins the test boundary to the actual selection algorithm; it **does not** prove that shipping code persists the decision link or reads only this namespace. The next gate is a trusted adapter for the existing authoritative Core records and an environment-scoped runtime reader, followed by a real governed write / independent readback rehearsal. Do not infer authorization from historical rows or use a department fallback.
