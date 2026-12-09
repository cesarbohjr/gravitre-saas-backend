# Front handoff: an older or equivalent delivery time keeps a push held (from P12 head da64fcfb8)

Release status: **open**. This package claims none of M1, M2 or M3. `fee2a2b` is unchanged.

| | Commit | Tree |
|---|---|---|
| Base: P12 head | da64fcfb801d78d0882c2e4cfbb94e7a02485caa | c5f41c524bb2c7199eaa891ce6c9f14758e73775 |
| 1 (head) | e53a330a73f4d146b331014fd0744485735e4de2 "Assignment push: an older or equivalent delivery time keeps the hold" | 8224c60eb1b580a3efcfb74a6b8653715fef0300 |

- **One commit, four files**, all in `apps/web` and `e2e/front-journey`. Hashes are in `files.sha256`.
- **Verify:** `./verify.sh /path/to/clone-with-da64fcfb8`. If your base differs, `./check-preimages.sh <checkout>` reports file by file.
- **Order:** P11 → P12 → this package. It is meant to go in together with P11 and P12.

## The fix (Algo's review of P12)

P12 released a held push when Core's `pushed_at` merely **differed** from the value Core had when the push was sent. A stale read with an older time, or the same instant written another way (`…Z` against `….000+00:00`, or another zone), released it.

Now `lib/assignments/push-hold.ts` releases it only when `pushed_at` is a readable instant **strictly later** than that value, or there was no value then. Times are compared as instants, never as text.

| Core's `pushed_at` after the held push | P12 | Now |
|---|---|---|
| Older (a stale read) | released | **held** |
| Equal, or the same instant in another format or zone | released when the text differs | **held** |
| Unreadable or not a string | released | **held** |
| Later by less than a millisecond (Core writes microseconds) | released | **held**. The browser compares to the millisecond; it stays on the held side. |
| Strictly later | released | released |
| Remembered value unreadable | released | **held** |

`outcome_uncertain` still holds whatever the time.

**Changed existing test:** the P12 unit case "released only by a delivery Core recorded after it" used placeholder times (`t0`, `t1`). It now uses real ISO times, because unreadable times no longer release.

## Results (all mocked fixtures)

| Check | Result |
|---|---|
| Before-fix (P12's lib, new tests) | Unit: 3 fail, the control passes. Rendered: the new case fails on desktop and phone. `evidence/negative-controls/` |
| Web Vitest, full suite | 373 files: **2,462 passed, 5 skipped** |
| `tsc` / ESLint (changed files) / `next build` | exit 0 / clean / exit 0 |
| Full pinned front-journey suite (PW 1.61.1, `next start` of the head) | **101 passed, 0 failed, 43 skipped by design** (P12's 99 plus 2) |

## Still open

- **Durable reconciliation is Codex's:** a way out of `outcome_uncertain`, and Core refusing a second push itself. Until then a held push stays held, and the Front never releases one on its own.
- **Joined M1**, **AH, ID and SD** not run. **FRONT-007** is postlaunch.
