# Nexus QA reviewer access components

Development-only staging, not a public endpoint or a launcher. This folder contains only new reviewer access and observer handoff code, plus fully synthetic controls. It contains no private candidate snapshot, outcome key, production credentials, or evidence from a real run.

The entry point authenticates the designated subject against Acceptance Auth and calls a trusted current-membership reader supplied by the QA supervisor. The read and acknowledgment operations are session, phase, and reviewer scoped. The supervisor must check the live database identity, continuously retain the original signed app and SQL observations, screen evidence before injection, and independently retain access and intervention receipts. The supervisor must remain live and retain the app and database session across both checkpoints. The in-memory handoff is single-process: a restart, lost observation receipt, or intervention invalidates the test rather than authorizing retry. HTTP success alone is not independent proof of custody.

The hosted unit/preflight workflow uses synthetic identities and request data. It neither contacts Acceptance Auth nor authorizes a Railway cutover, account invitation, managed migration, or the blinded comparison. A deployable run still needs a supervisor built from a reviewed reachable development pin, verified QA-only identities and workspace, an approved evidence channel, and the pinned restoration of the prior QA deployment.

## Manual witness listener (not deployed)

The QA supervisor can attach the same `ReviewExchange` to a pre-bound loopback listener with `serve_manual_witness`. The listener has no reviewer token, automatic inspection, acknowledgment, or retry path. It must not be bound directly to a public interface. A verified isolated QA ingress, real Acceptance Viewer seat, supervisor identity binding and restoration check are still required before handoff. Closing the listener invalidates its exchange and wakes blocked supervisor waits.

A separate authenticated reviewer opens and confirms each offered original before sending the two ordered original digests to the current phase's acknowledgment route. The reviewer can instead POST JSON `null` to `/rehearsal/{session}/{phase}/refuse`; refusal invalidates the same exchange and is not an acknowledgment. The scope and current membership are verified on every request. Do not copy tokens to chat, pass them in URLs, or mount the operator/dummy witness on this entry point.

Run the provider-free TCP controls from this directory: `python -m pytest -q manual_witness_checks.py`. They validate the listener and protocol with fake identities; they do not constitute a hosted Acceptance rehearsal or learning comparison.
