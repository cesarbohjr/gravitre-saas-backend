# Core DEC-012 recovery recheck on the current authority head

Authority: `5fb76af23e17aacc0c977765798195e9a0f9bc0e`. Earlier combined proof: `6aeab1be41ebdb95c2e7389a90dd69aab9f3b05c` on preview `fd035f953f4609b08f0c84d2b770dd73c47e8ec1`. That proof cannot certify a different source revision.

This isolated candidate applies only the reviewed combined recovery delta to the authority tree. It pairs strict provider-record readback with original environment resolution for leased recovery, including conservative handling for missing or conflicting evidence and duplicate protection. No unrelated Voice, Nexus, web or dependency changes are included. All checks run offline or with disposable database services and simulated provider responses.

The unchanged expanded Core gate requires exactly 14 joined lineage, 74 combined-recovery, eight write-lease, four dispatch, and five real PostgreSQL/Redis wakeup cases, with no skips, on the candidate source. The independent runner is a separate wrapper. This recheck does not establish live source-of-record, integrated M1, or Nexus held-out decision quality. No promotion, deployment, production credential use, or production learning.
