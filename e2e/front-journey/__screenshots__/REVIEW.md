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
