# Proposal: brand action green to WCAG 2.2 AA (for review, not applied)

**Status:** proposal only. Nothing in `apps/web` changes until the brand owner approves. Patch: `brand-green-aa-token-correction.patch` (apply with `git apply`, from the repo root).

## Problem

The action green `#0b8a5c` is used for primary buttons, selected tabs, links and status text. **In light mode it fails AA for normal-size text** in both directions: white text on the green, and green text on light surfaces. After the other fixes in this branch, it is the only remaining axe failure on approvals, connectors, connector detail and marketplace.

| Pair | Today `#0b8a5c` | Proposed `#087a51` |
| --- | --- | --- |
| White text on green (buttons, selected tabs) | 4.37:1 ✗ | **5.37:1** ✓ |
| Green text on white (links, status text) | 4.37:1 ✗ | **5.37:1** ✓ |
| Green text on the canvas `#f4f4f1` | 3.97:1 ✗ | **4.87:1** ✓ |

## What the patch changes (scoped)

- **Light-mode token values only:**
  - in `app/globals.css`: `--color-brand`, `--signal-600`, `--brand`, `--g-brand`, `--g-emerald`;
  - in the surface kits: `--gs-green`, `--mp-green`, and `--gv-brand` (workspace, home).
- **Hover and pressed states stay darker than the base:**
  - `--g-brand-hover` changes from `#0a7a51` to `#0a6b47`. The old value would barely differ from the new base.
  - `--g-brand-active` changes from `#0a6b47` to `#085a3c`.
- **Dark mode is pinned to today's value**, wherever a light-mode token is not already overridden in dark: `--signal-600`, `--mp-green` and `--gv-brand`. Dark mode is therefore pixel-identical.
- **Not changed:**
  - the bright accent `#19c37d`;
  - the illustration and gradient hex values;
  - the logo;
  - marketing pages;
  - any token name, component or layout.
- **Size:** 5 files, +17/−11 lines. No hue change: the new value is the same green, about 10% darker.

## Evidence (local test harness, not production)

- **axe (WCAG 2.2 AA) with the patch applied:** 0 violations at 1440 and 390 px on approvals, connectors, connector detail, marketplace, settings and home. Results are in `brand-green-evidence/axe-after-*.json`; the earlier results are in `axe-before-1440.json`.
- **Before/after screenshots:** `brand-green-evidence/*-before-1440.png` and `*-after-1440.png`, for marketplace and connector detail.
- **Web Vitest with the patch applied:** 330 files, 2057 tests, all passed. No test pins the old value.

## Decision needed

Approve `#087a51` as the light-mode action green, or name another value that is at least 4.5:1 against both white and `#f4f4f1`.

On approval, Front applies the patch as one commit, re-runs the rendered axe pass, and hands it to Algo.

## Separate follow-up (not in this patch)

In dark mode, `#0b8a5c` used as **text** on the dark canvas `#0f100f` measures 4.36:1, which also fails. Dark surfaces should use their existing brighter green, as the settings kit already does (`--gs-green: #2fae74` in dark), wherever green is used as text. This should be reviewed on its own, because it changes the dark-mode appearance.
