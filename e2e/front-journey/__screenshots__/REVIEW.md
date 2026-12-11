# Screenshot baseline review

- **Source:** 5efd2dece (tree 02706a0af), `next build` BUILD_ID `bYwOdAocs2oqYEPF--C-A`, served by `next start`, Next.js 16.4.5.
- **Runner:** Playwright 1.61.1, pinned Chromium (build 1228), Linux.
- **Projects:** `desktop-chromium` (1280×800) and `mobile-chromium` (Pixel 7).
- **Determinism:** the page clock is fixed at 2026-12-09T12:00:00Z and Math.random is seeded with 20261209. Light scheme, reduced motion, animations and caret off, no network.
- **Reproducibility:** a second run against the same build matched all 16 images.
- **Reviewed by:** Claude, the Front agent, on 2026-12-09. All 16 images were checked for layout, copy and state.
  - Human design review: **PENDING**.
  - Agent review does not count as design approval.

| Page | Desktop | Phone | Note |
|---|---|---|---|
| home | ok | ok | |
| goal-detail | ok | ok | Shows "11 · Incomplete" and the decision waiting. |
| approvals | ok | ok | |
| play-detail | ok | ok | The setup panel shows "Could not load Play setup / Try again". The fixture set has no Play-setup reply, so this is the honest error state, not a defect. |
| run-detail | ok | ok | "None recorded" uses the 28d470bed color. |
| assignment-detail | ok | ok | |
| settings-enterprise | ok | ok | |
| billing-states | ok | ok | On the phone, the settings tabs scroll sideways inside their strip. The page itself doesn't. |

To refresh the baselines, rebuild, run `next start`, run with `--update-snapshots=all`, review every changed image, then update this file and `BROWSER.json` (the exact browser version the new images were reviewed on). The spec refuses to compare on any other browser.

## Firefox and WebKit

Desktop baselines for Firefox and WebKit were reviewed and approved on 2026-12-11 (below). On any other engine version the spec's browser check fails and each page comparison is skipped. To refresh them, prepare candidates for a reviewer:

1. Run `next build`, then `next start`, with the journey fixture environment (see `playwright.front-journey.config.ts`).
2. Run `PLAYWRIGHT_BASE_URL=<that server> scripts/front/visual-candidates.sh <out-dir>`.
   - `<out-dir>` must be outside the repository checkout; the script and the config both refuse one inside it.
   - Candidates are written under `<out-dir>/<project>/`.
   - The script refuses a server that isn't serving the finished build: the page's `BUILD_ID` must match `apps/web/.next/BUILD_ID`. A dev server reports `development`.
   - Every file under `__screenshots__` is hashed before and after the capture (`reviewed-hashes.before.txt`, `.after.txt`). The script fails if any changed.
   - The source commit, `BUILD_ID` and browser versions go into `<out-dir>/BROWSER.candidate.json`, with `reviewOnly: true`.
   - `<out-dir>/review.html` shows each page as the Chromium baseline next to each candidate, with a verdict line per page.
3. A person reviews layout, copy and state, not anti-aliasing. For each approved engine:
   - copy its images into `__screenshots__/<project>/`;
   - add the engine's version to `BROWSER.json`;
   - add a table here.
   Do all three in one commit.

**Status: approved and promoted (2026-12-11).**
- **Source.** Captured from `a4ea19624` against `next start` on a finished frozen-lockfile production build: BUILD_ID `J8PscXvKQah3wb9IGnETk`, Next.js 16.4.5, `next build --webpack` (Turbopack runs out of memory in this container). The web tree on `development` is unchanged since that commit.
- **Engines.** Firefox 151.0 (`desktop-firefox`) and WebKit 26.5 (`desktop-webkit`), 1280×800, same fixtures, clock, seed and network rules as Chromium. Both versions are pinned in `BROWSER.json`.
- **Reviewed files.** The 16 Chromium baselines hashed the same before and after the capture (hash list `8924cb47…`).
- **Human review.** Cesar, the repository owner, approved all 16 images ("The screenshots are great and approved") on the private review sheet `review.html` (sha256 `93b18b10…`). Each image was shown next to its Chromium baseline. The committed files are byte-identical to the reviewed ones.
- **Earlier set.** The `727044c` capture was not promoted: every row showed the old top-bar layout, with "Production" clipped in Firefox at 1280 px.

| Page | Firefox 151.0 | WebKit 26.5 | Verdict |
|---|---|---|---|
| home | `193177f0…` | `b1d6e363…` | approved |
| goal-detail | `0c18c792…` | `8471520f…` | approved |
| approvals | `4168885a…` | `786cbd97…` | approved |
| play-detail | `18d21e9b…` | `2df5d95b…` | approved |
| run-detail | `ca16330b…` | `0a0a7c60…` | approved |
| assignment-detail | `6d6b6222…` | `0a020d00…` | approved |
| settings-enterprise | `ffc7c9ba…` | `6a86fb70…` | approved |
| billing-states | `0dd9dfed…` | `f8eee94c…` | approved |

Phone baselines exist for Chromium only (`mobile-chromium`). Firefox and WebKit are compared at desktop size.
