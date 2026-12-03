# Core DEC-012 recovery readback evidence

Exact authoritative parent: `ad0549bf0f35a8588286f44ddadfb4f30306580b`.
Core's uncertain-write reconciler now requires one explicit stable provider
record ID on a recognized result collection. Duplicates that disagree on
identity, matching rows without an ID, envelope or owner objects, and known
partial pages cannot create a terminal receipt. The recovery worker also
refuses a verified adapter response that lacks a concrete provider record ID.

Disposable PostgreSQL exercises the actual poller and settlement. A matching
record settles once; ambiguous readback is deferred while the ledger stays
uncertain and creates no replayable result. Existing approval, lease,
resend restrictions and the provider dispatch transaction are unchanged.

This is a conservative evidence-quality improvement, not proof that a matching
natural-key record was caused by an earlier dispatch. A provider-specific,
write-correlated receipt is still stronger. No production deployment, provider
writes or broader certification.
