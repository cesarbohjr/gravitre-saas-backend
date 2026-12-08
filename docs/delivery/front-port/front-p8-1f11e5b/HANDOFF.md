# Front handoff: the same receipt on replay is one result (from d6ddf0bb5)

Release status: **open**. This package claims none of M1, M2 or M3. `fee2a2b` is unchanged.

| | Commit | Tree |
|---|---|---|
| Base: P7 head | d6ddf0bb5ea22e613041e3a7afcb4fe3e01cfbb5 | 0675762ab5fcdc857fd1ca874f90a99328f34d4d |
| Head | 1f11e5b427e8d0c63a5e1ca1d8dd523dcc0bf3be | 88b388ec880b79be23b30d7226e6ef989b3efbe9 |

- **One commit, five files**, all in `apps/web` and `e2e/front-journey`. Pre- and post-image hashes are in `files.sha256`.
- **Verify:** `./verify.sh /path/to/clone-with-d6ddf0bb5`. It changes no branch.
- **Order:** apply after the P7 package (`d6ddf0bb5`).

## What changed

**Problem:** a replayed Core response could repeat a receipt in two ways.
- **Inside one run:** the same outcome was listed twice, and the ledger said "2 verified successes".
- **On a second linked run:** Core linked another run carrying the same receipt, and it was counted again under Verified.

**Now:**
- Outcomes are de-duplicated by outcome and receipt within a run.
- An older run whose receipts are all already on a newer listed run is still listed, because Core linked it. For that run:
  - **Title:** "Same result as a newer run".
  - **Trace:** "Same receipt as a newer run listed here: one result, not two", with the receipt id, then "Not counted again".
  - **Verified filter:** the run is left out, so the Verified count is one per result.
  - **Note:** the ledger adds "A receipt appears on more than one run. It's one result, and it's counted once here."
- Core's totals are untouched. Nothing is hidden or invented.

## Results by provenance (all mocked fixtures)

| Check | Result |
|---|---|
| New `outcome-replay.test.ts` before the fix | 2 fail, 2 pass (`evidence/negative-controls/replay-unit-before-fix.txt`) |
| Rendered replay case before the fix (desktop and phone) | 2 fail (`evidence/negative-controls/replay-rendered-before-fix.txt`) |
| Web targeted Vitest (replay, trace, ledger, Core shapes, goals, approvals, M1, IA, reconciliation) | 11 files, **118 passed, 1 skipped** (the joined M1 case) |
| Web `tsc --noEmit` / ESLint (changed files) | exit 0 / exit 0 |
| Production build | `next build` exit 0, 36 s |
| Full pinned front-journey suite (PW 1.61.1, CfT 149.0.7827.55, `next start` of `1f11e5b42`) | **73 passed, 0 failed, 43 skipped by design** (P7's 71 plus 2 replay cases) |

- **Not rerun:** desktop (no desktop change since P6: 72 of 72), the full web Vitest suite, and Rust.

## Still open (unchanged from P7)

- **Joined M1:** pending Algo's normal-run sanitized responses and a second-domain Goal capture. The replay rule above is ready for the "same receipt on replay" joined case.
- **AH, ID and SD:** not run. See `M2-M3-ACCEPTANCE.md` (unchanged from P7) for the role matrix, the checklist and the authorization each needs.
- **FRONT-007:** postlaunch.
