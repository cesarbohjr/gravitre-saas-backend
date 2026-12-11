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

## Firefox and WebKit: candidates for review (not baselines)

No Firefox or WebKit baselines are reviewed. On those engines the spec's browser check fails, and each page comparison is skipped. To prepare images for a reviewer:

1. Run `next build`, then `next start`, with the journey fixture environment (see `playwright.front-journey.config.ts`).
2. Run `PLAYWRIGHT_BASE_URL=<that server> scripts/front/visual-candidates.sh <out-dir>`.
   - Candidates are written under `<out-dir>/<project>/`. The config refuses any directory inside `__screenshots__`.
   - The browser versions go into `<out-dir>/BROWSER.candidate.json`.
   - The script fails if any reviewed baseline changed.
   - `<out-dir>/review.html` shows each page as the Chromium baseline next to each candidate, with a verdict line per page.
3. A person reviews layout, copy and state, not anti-aliasing. For each approved engine:
   - copy its images into `__screenshots__/<project>/`;
   - add the engine's version to `BROWSER.json`;
   - add a table here.
   Do all three in one commit.

**Status:** tooling only. The pipeline was checked on `05a4f6763` against a **dev server** (16 images, Firefox 151.0 and WebKit 26.5; reviewed baselines unchanged). Dev renders can't be baselines. The `next start` candidate run and the human review are **NOT RUN**.
