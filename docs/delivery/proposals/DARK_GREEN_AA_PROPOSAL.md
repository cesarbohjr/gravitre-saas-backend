# Dark-mode green: WCAG 2.2 AA correction (proposal, not applied)

Owner: Claude (Front). Status: **for review**. Light mode is unchanged by this proposal.

## Finding (rendered axe, dark mode, 1440 px)

The kits pin `#0b8a5c` in dark mode, so the same green does two jobs, and it fails both:

| Use | Example | Contrast | Needs |
| --- | --- | --- | --- |
| Fill under white text | primary buttons, active tabs (home, approvals, marketplace, goals) | 4.37:1 | 4.5:1 |
| Text on the dark canvas `#0f100f` | "All 7 agents →", "+ Hire an agent" | 4.36:1 | 4.5:1 |
| Text on dark cards `#171917` | "Ask Gravitre what to connect" (connectors, plays, workflows, schedules) | 4.04:1 | 4.5:1 |
| Marketplace department chips | light-mode inks such as `#8a5a06` on `#171917` | 2.98:1 | 4.5:1 |

No single green passes both jobs: `#087a51` is 5.37:1 under white but 3.29:1 as text on cards, and `#2fae74` is 6.25:1 as text but 2.83:1 under white.

## Proposal: two roles, both from values already in the system

- **Fill:** dark `--gv-brand` and `--mp-green` become `#087a51`, the approved light value. White text on it measures 5.37:1.
- **Text:** a new `--gv-brand-text` role.
  - Light: `var(--gv-brand)`, so light mode is unchanged.
  - Dark: the kit's existing `--gv-brand-strong` (`#3fd99a`), at 9:1 or better on `#0f100f` and `#171917`.
  - It applies to 14 CSS and 3 inline text uses, as `var(--gv-brand-text, var(--gv-brand))`.
- **Department chips:** the hue is passed as `--mp-dept`. Dark mode lifts it with `color-mix(… 45%, #fff)`, keeping each department's colour.

13 files, +68/−22. No new colours, no hue change, and no light-mode change.

## Evidence

- Rendered dark axe, at 1440 px (home, approvals, marketplace, connectors, agents, goals, assignments) and at 390 px (also plays): 0 violations after the change.
- Light pixel diff before and after on home, connectors, agents, goals, marketplace and approvals: no green pixel changed. The remaining differences are time-based fixture state (an SLA chip turning red) and anti-aliasing.
- `brand-green-contrast.test.ts`: 13 tests. They check fill ≥ 4.5:1 under white in dark, text ≥ 4.5:1 on dark surfaces, light text role = brand, and no kit stylesheet using the fill green as text.
- Web suite on the patched tree: 332 files, 2,081 tests pass; `tsc` passes.

## Files

- Patch: `docs/delivery/patches/front-dark-green-aa.patch`
- Bundle (branch `front/dark-green-aa`, base `5116ade97`): `docs/delivery/patches/front-dark-green-aa.bundle`
- Apply: `git am docs/delivery/patches/front-dark-green-aa.patch`

**Visible change:** in dark mode, green buttons get slightly deeper and green links get brighter. This needs a brand owner's approval before it is applied.
