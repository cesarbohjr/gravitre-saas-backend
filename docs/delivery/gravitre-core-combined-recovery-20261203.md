# Core combined uncertain-write recovery preview

DEC-012. This isolated candidate combines the exact readback evidence repair
`0dff38065df8cd554f2b43b237e7b47c6406bf6d` and original-environment repair
`99b6eda15295dd6df378fed3eb56a9b2a6dfeb0d` on integrated preview source
`fd035f953f4609b08f0c84d2b770dd73c47e8ec1`.

Added joined scheduler-worker-reconciler coverage: match confirms one real
fixture record on the sandbox connector; competing records leave the claim
uncertain and defer it. Also retain the independent real PostgreSQL lease,
readback, dispatcher crash/duplicate, and joined Agent/Play approval checks.

The prior candidates' hosted results do not transfer to this tree. The
comprehensive QA01 lane and release/native acceptance are separate. The
shared preview, scheduler enablement and production settings are unchanged.
