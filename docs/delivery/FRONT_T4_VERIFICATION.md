# Front T4: build-backed verification

**Scope:** local results only. They certify nothing; M1, M2, M3 and release status are not claimed.

**Raw logs:** `docs/delivery/front-t4-evidence/`.

## Exact source

| | Head (this batch) | Base, for the paired check |
|---|---|---|
| Commit | 5efd2dece9ade9a5af6d8432783217e1def97e27 | 90350498ca67ddfd44004f1da50c04bdbc461b93 (the previous Front head) |
| Tree | 02706a0af2127ca7238053ce7dfc8a15a4c0f871 | c6eb563a5d67de3c63e765a9ba46d6f77393537b |
| Working tree at build | clean (untracked `apps/mobile` excluded) | clean worktree |
| `next build` | Next.js 16.4.5 (Turbopack), exit 0, 03:06:35–03:08:12Z | exit 0 |
| BUILD_ID | `bYwOdAocs2oqYEPF--C-A` | `U1qI5eievYwU_qmEOmqsV` |
| Build trace | `.next/trace` (180,719 B) and `.next/trace-build` were collected | — |
| Served by | `next start --port 3003` | `next start --port 3004` |

**Backend and fixtures:**
- There is no backend. `FASTAPI_BASE_URL=http://127.0.0.1:9` is unreachable on purpose, and Supabase points at a localhost placeholder.
- Every API answer comes from the isolated journey fixtures in `e2e/front-journey/fixtures.ts` at the head commit.
- Requests to any other host are aborted.

Later commits after 5efd2dece add only test files and documents:
- 610565912: screenshot baselines;
- this record, the QA matrices and the paired-performance spec.

None of these changes the built app.

**Runner:** Playwright 1.61.1, one worker, no retries.
- Chromium build 1228 (149.0.7827.55), Firefox build 1532 and WebKit build 2311, all under the pinned browser path.
- WebKit needed five system libraries installed in the container: libgtk-4-1, libevent-2.1-7t64, libgstreamer-plugins-bad1.0-0, libavif16 and libwoff1.

## Journey suite against `next start`, by engine

Each engine was run separately; results are not merged.

| Engine | Project(s) | Passed | Failed | Skipped | Log |
|---|---|---|---|---|---|
| Chromium | desktop 1280×800 and Pixel 7 | **179** | 0 | 51 | `t4-chromium.txt` (list reporter, then the JUnit XML printed in the same log; 03:09:42–03:15:40Z) |
| Firefox | desktop 1280×800 | **62** | 8 (see below) | 45 | `t4-firefox.txt` |
| WebKit | desktop 1280×800 | **62** | 8 (see below) | 45 | `t4-webkit.txt` |

### What passed on all three engines

| Area | Per engine |
|---|---|
| axe-core WCAG 2.2 A/AA (`accessibility-axe`) | 16 pages, 0 serious or critical. Chromium ran both projects. |
| Approvals, run, assignment unconfirmed-answer holds | Every case. |
| Push hold, safeguard and read | Every case. |
| Governed outcome journey, outcome trace | Every case. One case is skipped on desktop by design. |
| Workspace switch authority | Every case. Two phone cases are skipped by design. |
| MSP clients isolation, enterprise federation (new) | 4 and 3 cases. |
| Play start safeguard | 3 cases. |

Chromium also ran the responsive cases (40, desktop project only) and the screenshot baselines (16, reviewed).

### The 8 Firefox and 8 WebKit failures

The 8 failures on each engine are all `visual-baselines`, with "A snapshot doesn't exist". Only Chromium baselines were reviewed and committed. Playwright wrote unreviewed Firefox and WebKit images; they were **deleted, not committed**.

- **Firefox and WebKit visual baselines:** NOT ESTABLISHED. They need a reviewed run per engine.
- **No functional failure** on any engine.

### Skips

| Skip | Where | Why |
|---|---|---|
| `perf-paired` | every engine | Needs `PERF_*`; run separately below. |
| `front-001-contrast-comparisons` | every engine | On demand (`FRONT001_SHOTS=1`). |
| `responsive-cases` | every project except desktop Chromium | Each case sets its own viewport and runs once. |
| Existing per-project skips | governed journey, workspace switch | Unchanged from the existing specs. |

## Unit, type and lint checks (head)

| Check | Result |
|---|---|
| Web vitest | 380 files passed, 3 skipped; **2541 tests passed**, 5 skipped |
| Web `tsc --noEmit` | exit 0 |
| Web eslint | 0 errors, 204 warnings (all pre-existing) |
| Desktop vitest | **101/101** (15 files) |
| Desktop `tsc -b` | exit 0 |
| Desktop node tests | **11/11** |
| Desktop cargo `secrets` | 3/3 (T2; the Rust code is unchanged since) |

## Paired performance check

**Spec:** `e2e/front-journey/perf-paired.spec.ts`. **Results:** `front-t4-evidence/t4-perf-paired.json`.

**Matched conditions:**
- the same machine, browser binary (Chromium 149.0.7827.55), fixtures and viewport (1280×800);
- one warm-up visit per page and build;
- then **9 alternating pairs** (A B, then B A), each sample in a fresh context with a cold HTTP cache;
- both builds served by `next start` on loopback, with no other load.

**Result:**
- **Timing:** median paired differences are within ±30 ms for TTFB, DOMContentLoaded, load and LCP, with mixed signs across pages. There is no consistent regression or gain; this is within noise at n=9.
- **JavaScript:** +19,434 encoded bytes, consistently, on `home`, `approvals` and `settings-enterprise`. On the other pages the difference is about 1 byte.
- **Cause:** this batch registers the clients and federation shot surfaces in `app/e2e/shots/shot-view.tsx`. That is the fixture harness (`/e2e/shots`, served only with `PLAYWRIGHT_E2E`), not a customer route. Customer route code is unchanged between base and head, except `lib/m1-consumer-view.ts`, which is the harness's consumer view.
- **Limit:** these are loopback numbers on fixture routes. They say nothing about hosted latency (NOT RUN; it needs a hosted deploy and authorized accounts).

## Not run here

**Human usability, VoiceOver/NVDA and hosted-by-role testing:** **NOT RUN**. The preregistered matrices and exact prerequisites are in `FRONT_QA_MATRICES.md`.

| Not run | Prerequisite |
|---|---|
| Firefox/WebKit phone projects | none defined; Pixel 7 is Chromium only |
| Firefox/WebKit screenshot baselines | a reviewed baseline run per engine |
| Real Safari, Edge or Chrome on Windows/macOS | devices |
| Hosted Plays production acceptance | `workflow_dispatch` by a human with production secrets |
| Signed and installed desktop builds | signing identities and devices (release owner) |
