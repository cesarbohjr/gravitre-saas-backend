# Nexus environment isolation: disposable PostgreSQL proof

This isolated engineering proof supplies a test-only `scope_proof` schema, **not a migration**. No router, selector, legacy learning RPC, or deployed storage path imports it. The preexisting versioned learning migration and its tests remain unchanged.

The database keys preference rows by exact tenant, environment, consumer, policy version, segment, and selected strategy. The service-only functions require all six scopes and a registered tenant/environment pair; there are no defaults, trimming, aliasing, or wider-segment reads. Canonical evidence is deduplicated within a tenant/environment across consumers, policies, strategies and segments. Identical retries return the first receipt; attempts to change polarity or attribution conflict. Rollback matches all scopes and the original receipt, checks the expected current version, retains evidence deduplication, and cannot change another environment's preference.

The fixture covers two environments of the same tenant receiving the same evidence ID, another tenant, invalid or missing environments, cross-environment rollback, concurrent replay, and denied direct table reads. It proves storage isolation given authoritative inputs, not that a caller is entitled to nominate an environment or that any real outcome has been independently verified. A trusted runtime adapter must derive the tenant/environment and canonical evidence from the governed receipt/decision binding, not request metadata. Before activating any bridge, prove the real consumer reads only the exact namespace, settled outcome ingestion applies at most once after failures, rollback/consent are linked to the source, and historical unscoped preference is never backfilled or substituted.

From `backend`, with disposable PostgreSQL binaries present:

```sh
GRAVITRE_PG_LOOPBACK=1 python -m pytest -q tests/db/test_nexus_environment_scope_pg.py tests/db/test_nexus_versioned_strategy_learning_pg.py
```

A consumer or policy revision does not inherit another revision’s preference, even when the environment, task and strategy are identical. The same verified event cannot be replayed with a different consumer or policy.
