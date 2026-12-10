/**
 * Canonical type / radius / motion / semantic scale for Gravitre surfaces.
 *
 * UI 3.0 (2026-09-05): light-first Design System 3.0 · Hybrid A+B marketing
 * direction (A product stage + B living execution; C = GIBE sections).
 * SOT: docs/delivery/gravitre-design-system-3.0.md
 *
 * Why this file exists: an audit of the five main hub pages found the same role
 * expressed a different way on nearly every page — page titles as `text-xl`
 * (schedules), `text-lg sm:text-2xl font-bold` (assignments) and
 * `text-2xl md:text-3xl font-semibold` (marketplace); eyebrow labels using
 * `tracking-wide`, `tracking-wider` AND `tracking-[0.2em]`, two of them inside
 * the same file. Those are the same semantic element, so they must resolve to
 * one string.
 *
 * Rule: never hand-write these class strings in a page. Import the token, so a
 * change lands everywhere at once and pages cannot silently drift again.
 *
 * The marketplace/assets treatment is the agreed baseline.
 */

/** Text roles, largest to smallest (app / hub density). */
export const TYPE = {
  /** The single <h1> on a page — Nodus product scale (~20–24px), not marketing H1. */
  pageTitle:
    "font-sans text-xl leading-tight font-semibold tracking-[-0.02em] sm:text-2xl text-[color:var(--g-text-primary)]",
  /** Title of an immersive or expert workspace (builder, studio). */
  workspaceTitle:
    "font-sans text-xl font-semibold tracking-[-0.015em] text-[color:var(--g-text-primary)]",
  /** Supporting sentence under a page title. */
  pageLead: "font-sans text-sm text-pretty text-[color:var(--g-text-muted)]",
  /** Section heading inside a page (<h2>). */
  sectionTitle:
    "font-sans text-[21px] leading-[1.2] font-semibold tracking-[-0.018em] text-[color:var(--g-text-primary)]",
  /** IDs, versions, schemas, timestamps, environment metadata. */
  mono: "font-mono text-xs font-medium tabular-nums text-[color:var(--g-text-muted)]",
  /** Card / list-item heading (<h3>) / widget title. */
  cardTitle:
    "font-sans text-base font-semibold leading-tight tracking-[-0.012em] text-[color:var(--g-text-primary)]",
  /**
   * Label above a title or over a group of controls. Sentence case, no
   * tracking (master spec §9.1 — uppercase tracking is out).
   */
  eyebrow:
    "font-sans text-xs font-medium text-[color:var(--g-text-muted)]",
  /** Label under a metric. */
  metricLabel:
    "font-sans text-xs font-medium text-[color:var(--g-text-muted)]",
  /** Large number in a stat card. */
  metricValue:
    "font-sans text-2xl font-semibold tabular-nums text-[color:var(--g-text-primary)]",
  /** Default body copy. */
  body: "font-sans text-sm leading-relaxed text-[color:var(--g-text-primary)]",
  /** De-emphasised body copy. */
  bodyMuted: "font-sans text-sm leading-relaxed text-[color:var(--g-text-muted)]",
  /** Row meta, timestamps, counts. */
  meta: "font-sans text-xs text-[color:var(--g-text-muted)]",
  /** Table header labels (Nodus Product Image). */
  tableHead:
    "font-sans text-xs font-medium text-[color:var(--g-text-muted)]",
  /** Table cell primary values. */
  tableCell:
    "font-sans text-sm font-medium tabular-nums text-[color:var(--g-text-primary)]",
} as const

/**
 * Hub navigation (section tabs under a page header). Underline indicator on the
 * header's bottom edge — pair with a header that owns the border.
 */
export const HUB_TABS = {
  nav: "-mb-px flex items-end gap-x-5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden",
  link:
    "relative flex min-h-11 shrink-0 items-end whitespace-nowrap pb-2.5 pt-1 md:min-h-0 font-sans text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring after:absolute after:inset-x-0 after:bottom-0 after:h-[2px] after:rounded-full",
  active: "text-[color:var(--g-text-primary)] after:bg-[color:var(--g-text-primary)]",
  idle: "text-[color:var(--g-text-muted)] after:bg-transparent hover:text-[color:var(--g-text-primary)]",
} as const

/**
 * Page-introduction families (G-STRUCT A1, 2026-09-24).
 * Not one universal header — pick by job. Route exceptions stay in coverage matrix.
 */
export const PAGE_FAMILY = {
  operating: {
    id: "operating",
    shell: "space-y-[var(--g-space-4)]",
    title: TYPE.pageTitle,
    lead: TYPE.pageLead,
    actions: "flex flex-wrap items-center gap-2",
  },
  expert: {
    id: "expert",
    shell: "space-y-[var(--g-space-2)] border-b border-[color:var(--g-border-subtle)] pb-3",
    title: "font-sans text-lg font-semibold tracking-[-0.015em] text-[color:var(--g-text-primary)] sm:text-xl",
    lead: "font-sans text-xs text-[color:var(--g-text-muted)]",
    actions: "flex flex-wrap items-center gap-1.5",
  },
  empty: {
    id: "empty",
    shell: "mx-auto flex max-w-lg flex-col items-start gap-3 py-10",
    title: TYPE.pageTitle,
    lead: TYPE.pageLead,
    actions: "flex flex-wrap items-center gap-2",
  },
  immersive: {
    id: "immersive",
    shell: "relative z-10 flex items-start justify-between gap-3",
    title: "font-sans text-sm font-semibold tracking-tight text-[color:var(--g-text-primary)]",
    lead: "font-sans text-xs text-[color:var(--g-text-muted)]",
    actions: "flex flex-wrap items-center gap-1.5",
  },
} as const

export type PageFamilyId = keyof typeof PAGE_FAMILY

/**
 * Full-width hub page body. The first child is the shared page header (which owns
 * its own page padding); later sections inset to the same page gutter.
 */
export const PAGE_FRAME =
  "min-w-0 space-y-6 px-[var(--np-page-pad-sm)] pb-8 sm:px-[var(--np-page-pad)] [&>*:first-child]:-mx-[var(--np-page-pad-sm)] sm:[&>*:first-child]:-mx-[var(--np-page-pad)]"

/**
 * Intelligence pages (Overview, Knowledge, Forecasts, Impact, Reports, Data,
 * Models): the v3 design centres the page in a 1320px column with 40px gutters
 * on desktop, 24px on tablets and 16px on phones.
 */
export const INTELLIGENCE_PAGE_FRAME = `${PAGE_FRAME} intel-frame mx-auto w-full max-w-[1320px] pb-24 [--np-page-pad-sm:16px] [--np-page-pad:24px] lg:[--np-page-pad:40px]`

/** Window Manager chrome tokens (presentation-only). */
export const WINDOW_CHROME = {
  frame:
    "border border-[color:var(--g-wm-border)] bg-[color:var(--g-wm-surface)] shadow-[var(--g-wm-shadow)]",
  header:
    "flex min-h-10 shrink-0 flex-wrap items-center gap-2 border-b border-[color:var(--g-border-subtle)] px-3 py-1.5",
  identity:
    "font-mono text-[10px] text-[color:var(--g-text-muted)]",
  dockWidth: "var(--g-wm-dock-width)",
} as const

/**
 * Marketing / editorial type roles (UI 3.0 Phase 3+). Geist sans only —
 * Phase 0.5 mock serif is not production. Unused by live pages until Phase 3.
 */
export const TYPE_MARKETING = {
  display:
    "font-sans text-[length:var(--g-type-display)] font-semibold leading-[1.05] tracking-[var(--g-type-display-tracking)] text-[color:var(--g-text-primary)]",
  h1: "font-sans text-[length:var(--g-type-h1)] font-semibold leading-tight tracking-tight text-[color:var(--g-text-primary)]",
  h2: "font-sans text-[length:var(--g-type-h2)] font-semibold leading-snug tracking-tight text-[color:var(--g-text-primary)]",
  h3: "font-sans text-[length:var(--g-type-h3)] font-semibold tracking-tight text-[color:var(--g-text-primary)]",
  lead: "font-sans text-lg leading-relaxed text-[color:var(--g-text-secondary)] md:text-xl",
  body: "font-sans text-[length:var(--g-type-body)] leading-relaxed text-[color:var(--g-text-secondary)]",
  label:
    "font-sans text-[length:var(--g-type-label)] font-semibold uppercase tracking-[var(--g-type-label-tracking)] text-[color:var(--g-text-muted)]",
  caption: "font-sans text-[length:var(--g-type-caption)] text-[color:var(--g-text-muted)]",
} as const

/**
 * Semantic color roles → CSS custom properties (UI 3.0).
 * Prefer these over raw hex / Tailwind palette for brand-adjacent UI.
 */
export const SEMANTIC = {
  canvas: "var(--g-canvas)",
  graphite: "var(--g-text-primary)",
  intelligence: "var(--g-intelligence)",
  intelligenceSoft: "var(--g-intelligence-soft)",
  intelligenceSurface: "var(--g-intelligence-surface)",
  emerald: "var(--g-emerald)",
  emeraldSoft: "var(--g-emerald-soft)",
  emeraldSurface: "var(--g-emerald-surface)",
  signal: "var(--g-signal)",
  signalSoft: "var(--g-signal-soft)",
  signalSurface: "var(--g-signal-surface)",
  approval: "var(--g-approval)",
  approvalSoft: "var(--g-approval-soft)",
  approvalSurface: "var(--g-approval-surface)",
  danger: "var(--g-danger)",
  success: "var(--g-success)",
  warning: "var(--g-warning)",
} as const

/**
 * Radius roles. The audit found `rounded-lg`, `rounded-xl`, `rounded-2xl`,
 * `rounded-3xl` and `rounded-full` all used for surfaces of the same rank.
 *
 * The hierarchy is shape-by-role (3.0 Plus visual convergence, 2026-09-25):
 *
 *   - Controls and fields share one sharp 8px radius: button, input, select,
 *     textarea. Pills made every action look equally loud (master spec §6.2).
 *   - Status/meta labels are 4px tags; only presence dots and avatars are round.
 *   - Containers step up with their size: tile -> card -> panel.
 *
 * These are enforced in the primitives (components/ui/button.tsx, badge.tsx,
 * tabs.tsx, input.tsx, textarea.tsx, select.tsx), so ordinary call sites should
 * pass no radius at all. Reach for these tokens only for a bespoke element that
 * isn't already a primitive — a hand-rolled anchor styled as a chip, say.
 *
 * Two traps that produced the original mix of pills and rectangles:
 *   1. A convention that relies on each page opting in will drift. Only 6 of
 *      ~175 files with buttons ever imported this file, so ~97% of the app kept
 *      the primitive's default shape. Shape belongs in the primitive.
 *   2. Never re-declare a radius in a `cva` size variant. cva appends variant
 *      classes after the base, so the variant silently wins — that is exactly
 *      how `sm`/`lg` buttons stayed square while `default` ones were pills.
 */
export const RADIUS = {
  /** Click targets: buttons, chips, segmented controls. */
  control: "rounded-[var(--np-radius-md)]",
  /** Text entry: input, textarea, select trigger. */
  field: "rounded-[var(--np-radius-md)]",
  /** Status and meta tags. */
  tag: "rounded-[4px]",
  /** Cards and list rows. */
  card: "rounded-[var(--np-radius-lg)]",
  /** Panels and toolbars that contain cards. */
  panel: "rounded-[var(--np-radius-lg)]",
  /** Small square affordances: icon tiles, avatars, swatches. */
  tile: "rounded-lg",
} as const

/**
 * Shared motion timings (UI 2.0 Phase 9 — single source for MOTION + animations.timing).
 * Durations stay short enough to feel like feedback rather than animation;
 * every consumer must still honour `useMotionPrefs()` / `useReducedMotion()`.
 *
 * Scale: micro 150 · ui/base 200 · major 320 · slow 600 (seconds for Framer).
 */
export const MOTION = {
  /** Hover / press / exit micro interactions (150ms). */
  micro: 0.15,
  /** Alias of micro — prefer `micro` in new code. */
  fast: 0.15,
  /** Standard UI enter/exit (200ms). */
  ui: 0.2,
  /** Alias of ui — existing hub consumers; keep in sync with `ui`. */
  base: 0.2,
  /** Major surface / route transitions (320ms). */
  major: 0.32,
  /** Emphasis / slow reveals (600ms). */
  slow: 0.6,
  /** Staggered list reveals. */
  stagger: 0.04,
  /** Sliding indicators (tab pills, segmented controls). */
  spring: { type: "spring" as const, stiffness: 400, damping: 32 },
} as const

/** Nucleo Sharp 24 Outline sizes (UX Reset 2.0, locked). */
export const NUCLEO_SIZE = {
  /** Dense row / table actions */
  row: 14,
  /** Default product icon */
  default: 16,
  /** Secondary controls */
  secondary: 18,
  /** Composer / command controls */
  composer: 20,
  /** Identity / graph emphasis only */
  identity: 24,
} as const

/**
 * Motion concepts (UI 3.0 grammar). Labels only — intensity and reduced-motion
 * behaviour live in `animations.ts` / voice presentation / CSS `--g-motion-*`.
 *
 * Canonical: FLOW · PULSE · WAVE · TRACE · RESOLVE · TRANSFER · FOCUS.
 * `ORBIT` is legacy compat — do not use in new UI 3.0 work.
 */
export const MOTION_CONCEPT = {
  FLOW: "flow",
  PULSE: "pulse",
  WAVE: "wave",
  /** @deprecated UI 3.0 — prefer FLOW / TRACE / TRANSFER. Kept for existing callers. */
  ORBIT: "orbit",
  TRACE: "trace",
  RESOLVE: "resolve",
  TRANSFER: "transfer",
  FOCUS: "focus",
  /** Shared packet motif (Design Pass 2) — marketing Intelligence Field first. */
  SIGNAL: "signal",
  REVEAL: "reveal",
  EXPAND: "expand",
  COLLAPSE: "collapse",
  CONNECT: "connect",
  EXECUTE: "execute",
  COMPLETE: "complete",
  /** Emerald Intelligence: responsibility moves between owners. */
  HANDOFF: "handoff",
  /** Emerald Intelligence: several paths coordinate into one result. */
  ORCHESTRATE: "orchestrate",
} as const

/**
 * Status label ink (Carbon: dot + label, no fill). The paired STATUS_DOT
 * carries the hue; only states that need the reader's attention colour the
 * label. Never invent TRAINED/live claims from these alone.
 */
export const STATUS = {
  pending: "text-[color:var(--status-approval-text)]",
  approved: "text-[color:var(--g-text-secondary)]",
  rejected: "text-[color:var(--status-failed-text)]",
  running: "text-[color:var(--g-text-secondary)]",
  failed: "text-[color:var(--status-failed-text)]",
  verified: "text-[color:var(--g-text-secondary)]",
  estimate: "text-[color:var(--status-approval-text)]",
  paused: "text-[color:var(--g-text-secondary)]",
  idle: "text-[color:var(--g-text-muted)]",
} as const

export type StatusTone = keyof typeof STATUS

/** Dot fill paired with STATUS chip tones (Nodus status column). */
export const STATUS_DOT: Record<StatusTone, string> = {
  pending: "bg-[color:var(--status-pending)]",
  approved: "bg-[color:var(--status-approved)]",
  rejected: "bg-[color:var(--status-rejected)]",
  running: "bg-[color:var(--status-running)]",
  failed: "bg-[color:var(--status-failed)]",
  verified: "bg-[color:var(--status-verified)]",
  estimate: "bg-[color:var(--status-estimate)]",
  paused: "bg-[color:var(--status-pending)]",
  idle: "bg-[color:var(--status-idle)]",
}

/**
 * Semantic label ink for important status (Ready / Watch / Error). No fills:
 * pair with a dot or a 2px edge when the state must stand out.
 */
export const HIGHLIGHT = {
  brand: "text-[color:var(--brand-text)]",
  signal: "text-[color:var(--status-running-text)]",
  intelligence: "text-[color:var(--intelligence-text)]",
  warning: "text-[color:var(--warning-text)]",
  danger: "text-[color:var(--danger-text)]",
  neutral: "text-[color:var(--g-text-secondary)]",
} as const

export type HighlightTone = keyof typeof HIGHLIGHT

/** Shared geometry for highlight / status pills. */
export const CHIP = {
  base: "inline-flex w-fit max-w-full items-center gap-1.5 whitespace-nowrap text-xs font-medium",
  compact: "inline-flex w-fit max-w-full items-center gap-1.5 whitespace-nowrap text-xs font-medium",
  /** Status column: colored dot + graphite label (no fill). */
  plain: "inline-flex w-fit max-w-full items-center gap-1.5 text-sm font-medium text-[color:var(--g-text-primary)]",
} as const

/**
 * Map a raw API / UI status string onto a STATUS tone.
 * Unknown values fall back to `idle` (muted) — never invent "live/trained".
 */
export function resolveStatusTone(status: string): StatusTone {
  const key = status.trim().toLowerCase().replace(/[\s-]+/g, "_")
  const map: Record<string, StatusTone> = {
    pending: "pending",
    awaiting_approval: "pending",
    awaiting: "pending",
    queued: "pending",
    approved: "approved",
    approve: "approved",
    success: "approved",
    completed: "verified",
    verified: "verified",
    rejected: "rejected",
    reject: "rejected",
    denied: "rejected",
    failed: "failed",
    error: "failed",
    running: "running",
    in_progress: "running",
    processing: "running",
    active: "running",
    estimate: "estimate",
    estimated: "estimate",
    partial_success: "estimate",
    flagged_for_review: "pending",
    warning: "pending",
    idle: "idle",
    paused: "paused",
    draft: "idle",
    cancelled: "idle",
    canceled: "idle",
    muted: "idle",
  }
  return map[key] ?? "idle"
}

/**
 * Icon-only button sizing for app chrome (top bar, page toolbars).
 *
 * A 32px square holding a 16px glyph is comfortable with a mouse but sits under
 * the 44px touch-target guidance and reads as visually tiny on a phone — so the
 * larger step is the mobile default and desktop opts back down.
 *
 * The phone size is in px, not rem: a touch target is a physical size. In rem it doubled with
 * the reader's text size (2.75rem = 88px at 200%), and the phone top bar ran past the screen,
 * squeezing the navigation toggle to nothing and cutting off the Account menu (WCAG 1.4.4/1.4.10,
 * e2e/front-journey/reflow.spec.ts). At the default text size 44px is exactly 2.75rem.
 */
export const TOUCH_ICON_BUTTON = "h-[44px] w-[44px] sm:h-8 sm:w-8 [&_svg]:size-5 sm:[&_svg]:size-4"

/** Canonical hover/focus transition for interactive surfaces. */
export const INTERACTION =
  "transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background"


/** Emerald Intelligence composition families. Shared tokens, different spatial grammars. */
export const COMPOSITION = {
  discover: "discover",
  understand: "understand",
  manage: "manage",
  operate: "operate",
  create: "create",
  configure: "configure",
} as const

/** Data-rich surfaces keep their analytical vocabulary; styling changes, capability does not. */
export const DATA_VIZ = {
  primary: "var(--g-emerald)",
  verified: "var(--g-emerald-deep)",
  selected: "var(--g-emerald)",
  secondary: "var(--g-electric)",
  attention: "var(--g-warmth)",
  grid: "var(--g-border-subtle)",
  tooltip: "var(--g-carbon)",
} as const
