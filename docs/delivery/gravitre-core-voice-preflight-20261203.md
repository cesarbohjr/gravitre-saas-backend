# Early Core and Voice compatibility

This isolated lane candidate inherits the QA01 repairs at `1fd874b`.
Before the slower database, runtime, and comprehensive phases, the Backend
job now runs eight explicit Core/Voice regression cases with outbound access
disabled and emits attempt-specific JUnit. The report check requires the
exact test names, one occurrence per case, and no failures, errors or skips.
The mandatory WebRTC/Voice SDK suite is moved earlier, but its commands and
six cases are unchanged. The full suite keeps its existing selection, timeout,
required status and exact evidence upload. No acceptance threshold changes.

The eight regressions cover Core claim fencing and approval revocation, Voice
history refresh, downstream trace, approval cancellation and uncertain
recovery, and prefetch/gate ordering. This is a fail-fast checkpoint, not
certification of full QA, browser timing, physical-device behavior or providers.

Local validation: eight exact cases in approximately five seconds of pytest,
35 compiler/routing/report tests, and canonical workflow regeneration parity.
A separate isolated hosted proof runs only the early steps and does not restart
the in-progress comprehensive QA01.
