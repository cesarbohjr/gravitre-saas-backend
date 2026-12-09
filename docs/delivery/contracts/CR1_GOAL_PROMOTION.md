# CR-1 — Promote a legacy goal to a measured goal (proposal)

**Owner:** Core (Codex). **Consumer:** Front (Goals overview and Goal detail).
**Status:** Superseded on 2026-12-08. Core's actual CR-1 in common source `4ae2a4bb` is the contract: `POST /api/goals/objectives/resolve/{goal_id}` (read-only preview) and `POST /api/goals/objectives/promote/{goal_id}` (owner/admin, draft legacy goals only, `expectedUpdatedAt` concurrency, replay by fingerprint, no Idempotency-Key). Front ports to that contract; see `docs/delivery/front-port/FRONT_PORT_4ae2a4bb.md`. The text below is kept for history only.

## Why

Some goals were created before measured objectives existed: they have no metric, target or plan, so Gravitre can't count verified results for them. Today the Goals overview says "Needs a number", and its **Add a measure** action opens the ordinary edit flow. That edit does **not** make the goal measurable, and Front won't fake that it does.

The customer needs one explicit step that turns this goal into a measured goal without losing its identity, history or links.

## What exists today (main)

- `POST /api/goals/objectives/plan`: preview a brief from a statement. It writes nothing.
- `POST /api/goals/objectives`: create a **new** objective. It always mints a new goal ID.
- `PATCH /api/goals/{goal_id}`: edit fields on a goal. It can't attach a metric contract, plan or revision.
- `GET /api/goals/objectives/{id}/progress`: the authoritative verified progress.

Combining create + cancel on the client would produce a second goal with a new ID. That is exactly the "silent duplicate objective" we must not ship, so Front will not do it.

## Proposed endpoints

### 1. Preview (read-only)

`POST /api/goals/{goal_id}/promote-to-objective/preview`

Request:

```json
{ "statement": "optional override; defaults to the goal title", "metric_key": "optional", "target": 40, "period": "optional" }
```

Response `200`:

```json
{
  "goalId": "g_123",
  "goalRevision": 7,
  "eligible": true,
  "ineligibleReason": null,
  "brief": { "...": "same shape as POST /objectives/plan" },
  "preserved": ["id", "title", "owner", "department", "due_date", "linked_workflows", "linked_agents", "history"],
  "changes": [{ "field": "metric_key", "from": null, "to": "meetings_booked" }]
}
```

Possible `ineligibleReason` values:
- `already_measured`
- `cancelled`
- `completed`
- `forbidden`
- `needs_metric`, with `brief.clarifications` populated.

### 2. Promote (write, atomic)

`POST /api/goals/{goal_id}/promote-to-objective`

Headers:
- `Idempotency-Key: <uuid>` (required);
- `x-org-id`.

Request:

```json
{ "expected_revision": 7, "brief_ref": "opaque token from preview", "confirm": true }
```

Response `200`:

```json
{ "goal": { "id": "g_123", "category": "objective", "revision": 8, "status": "draft|active" }, "progressUrl": "/api/goals/objectives/g_123/progress" }
```

## Invariants Core must enforce

These are server-side rules, not client politeness.

1. **The same ID.** The promoted record keeps `goal_id`, and no second goal row is created.
2. **Optimistic concurrency.** A mismatch with `expected_revision` returns `409` with `{ currentRevision }`. Nothing is written.
3. **Atomic.** The metric contract, the initial plan (revision 1) and the `category` change are committed together or not at all.
4. **Idempotent.** A replay with the same `Idempotency-Key` returns the original `200` body. The same key with a different body returns `422`.
5. **Explicit.** `confirm: true` is required. Chat, Voice, Nexus and background jobs must never promote implicitly.
6. **Authorized.** Core decides who may promote (for example the owner or an admin). It returns `403` with a reason code, and Front only hides the action when Core says the user can't promote.
7. **Tenant isolation.** The goal must belong to `x-org-id`. Otherwise Core returns `404`, never `403`, so it doesn't leak that the goal exists.
8. **History preserved.** The goal's history gains `{ change: "promoted_to_objective", by, at, fromRevision }`. Prior history and links are kept.
9. **No fabricated progress.** Promotion starts with `current` read from the source and `attributedToObjective` empty. Earlier runs are not back-counted as verified results.
10. **Status.** The result is `draft` until the definition is confirmed, matching `POST /objectives` (`definition_confirmed`).

## Front UX once served

- The overview row shows **Make this measurable** in place of **Add a measure** when preview says `eligible`.
- A dialog lists what changes and what is kept (taken from `changes` and `preserved`). Its primary button reads "Make measurable" and it has a Cancel.
- On `409`, the dialog says "This goal changed since you opened it" and offers a reload. No auto-retry.
- On an uncertain network result, Front re-reads the goal. If `category === "objective"` it shows success; otherwise it offers a retry with the **same** idempotency key.
- After success, Front routes to `/goals/objective/{same id}`.

## Tests Front will add when served

- The dialog is shown only for eligible goals and only when the user is authorized.
- The idempotency key is reused across a retry.
- `409` and `403` copy.
- No client-side create + cancel path exists.
