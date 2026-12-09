# FRONT-001 · Annotated comparisons: contrast fixes in 28d470bed

**Status:** evidence for review. **Design approval: PENDING.** It is separate from this record and nothing here approves it.

## Why these three

The axe-core WCAG 2.2 A/AA journey check (`e2e/front-journey/accessibility-axe.spec.ts`) found text below 4.5:1 in three places. Commit 28d470bed fixed each one with an **existing** design token, so no new color was added. These are the only FRONT-001 changes that findings justify in this batch. No other visual change is proposed.

| # | Where (fixture page, persona) | Before | After | axe ratio before → after |
|---|---|---|---|---|
| 1 | Amber status pills: Play result "pending" states, activity "attention", workflow task/approval (`/e2e/shots/play-detail/pipeline_recovery`, SMB owner) | `--g-approval` #e2a33a on its 12% tint #fcf4e7 | `--g-approval-bright` #8a5a06, same tint | **2.01 → 5.42** |
| 2 | Run detail "None recorded" (`/e2e/shots/run-detail`, SMB member) | muted-foreground at 70% (#88918b on #f4f4f1) | muted-foreground #59665f | **2.94 → 5.45** |
| 3 | Enterprise Command center small text: updated time, weights, axis, footnote (`/e2e/shots/settings-enterprise?section=command-center`, enterprise admin) | `--gs-faint` #8a8b85 on white | `--gs-muted` #6a6b64 | **3.43 → 5.38** |

Dark mode is unchanged. `--g-approval-bright` is already a light amber there.

The 28d470bed message gives 5.46:1 for #2. axe measures 5.45:1 on this render. Both pass AA.

## How the images were made

- **Generator:** `e2e/front-journey/front-001-contrast-comparisons.spec.ts`. It runs on demand only, so the default suite skips it:
  ```
  FRONT001_SHOTS=1 PLAYWRIGHT_BASE_URL=http://localhost:<port> PLAYWRIGHT_BROWSERS_PATH=<pinned> \
    node node_modules/@playwright/test/cli.js test -c playwright.front-journey.config.ts --trace off front-001-contrast
  ```
- **Viewports:** the journey config's projects, `desktop-chromium` (1280×800) and `mobile-chromium` (Pixel 7). Both use the light color scheme with reduced motion.
- **Fixtures:** the isolated journey fixtures (`e2e/front-journey/fixtures.ts`), with no network.
- **"After"** is the page as built from this source.
- **"Before"** is the same rendered element with the 28d470bed pre-image `color` value put back inline. The commit changed only these colors. It is **not** a build of the parent commit.
- **Measurement:** axe-core's `color-contrast` rule (the copy the lockfile already pins) measures each state on that element alone. The generator fails unless "before" fails AA and "after" passes.
- **Run evidence:** the generator run above, recorded on the dev server. The images show color only, so a dev-server render is sufficient for a color comparison. This is not a build or release pass.

## Files (`docs/delivery/front-001-contrast/<project>/`)

| File | Contents |
|---|---|
| `<id>-annotated.png` | Before and after side by side, with values, colors and ratios. **Review this.** |
| `<id>-before.png`, `<id>-after.png` | The raw crops. |
| `<id>.json` | Page, persona, selector, viewport, measured foreground and background, ratio, verdict. |

Ids: `1-amber-pending-pill`, `2-run-none-recorded`, `3-enterprise-small-text`.

## Open

- Design approval of the three replacement tokens: **PENDING** (design owner).
- Not checked: Firefox and WebKit rendering, Windows high-contrast or forced colors, and screen-reader or human review. All are **NOT RUN**; the prerequisites are in the T-batch QA matrices.
