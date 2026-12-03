# Core environment-bound uncertain-write recovery

DEC-012. Isolated development from the authoritative Core checkpoint
`ad0549bf0f35a8588286f44ddadfb4f30306580b`.

The scheduler no longer constructs a provider-read context with the generic
production default. From a leased uncertain ledger row it resolves the
same-tenant authoritative workflow run and exact connected, undeleted
connector in that run's environment. Only IDs and scope metadata are requested.
The recovery service rechecks the run identity on its existing lease read.
Missing, changed, legacy unbound or mismatched scope is deferred with the
existing lease backoff; it does not access a connector, settle the outcome,
or resend a write. The scheduler remains disabled by default.

This change does not infer historical scope, bind a new immutable environment
UUID on old Core rows, or change claim, dispatch, and approval authority. A
durable scope from the original execution is still needed before scheduling
legacy/non-run-bound recovery safely. Validation is offline; no hosted app
database, provider or deployment was changed.
