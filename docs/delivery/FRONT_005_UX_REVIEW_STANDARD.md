# FRONT-005 — Expert-grounded UI/UX acceptance standard
Status: required; not implemented or certified. This supplements, and does not supersede, the canonical Master Plan.

## Source of truth and scope
Review actual authenticated Gravitre web screens and full user journeys across SMB, MSP and enterprise roles, Core, Nexus, Voice, connectors, approvals, billing and outcomes. Preserve the existing Claude-designed brand, approved typography, colours, tokens, components and interaction conventions. Do not authorize rebranding, new execution authority or misleading evidence labels.

## Reviewer competencies and references
Apply (a) usability heuristics, user research and task analysis; (b) information architecture, visual hierarchy and design-system consistency; (c) WCAG 2.2 AA and assistive technology/keyboard access; (d) enterprise SaaS multi-role/multi-tenant workflows; (e) human–AI interaction, user control, uncertainty, explainability and approval integrity. Use Nielsen Norman Group usability guidance, W3C WCAG and established human–AI interaction research as references, not as substitutes for observation.

## Evidence and repair contract
For each finding capture: screen/journey and exact build; role, workspace and environment; observed behavior and reproduction; principle and Master Plan requirement; severity; proposed brand-preserving fix; owner; regression test; independent reviewer disposition. Differentiate subjective recommendations from reproduced defects. Implement fixes through canonical Front components and APIs; preserve authorization, isolation, approval/revocation, source provenance and truthful verified/pending/unknown outcomes. Significant visual or architectural deviations require founder approval.

## Validation
Use Playwright browser journeys and screenshot baselines, axe-core accessibility checks, responsive/keyboard/error/loading-state tests, and representative task-based SMB/MSP/enterprise usability sessions. Independent review must challenge significant fixes. Calibrate AI judgments against experienced human designers and observed user performance. Record exact source SHA, browser/viewport, fixture, accessibility violations, usability findings, regressions and unresolved blockers. Automated checks are necessary but not sufficient for UX certification.

## Safe CI bootstrap
The initial `front-005-ux-policy.yml` workflow is **manual-only**, provider-free, read-only and checks this rubric's required coverage. It is **not** a Playwright, axe-core, screenshot, human-usability or full FRONT-005 acceptance gate. Those suites require authenticated non-production fixtures, approved screenshot baselines and safe CI wiring before activation. No secrets, production providers, deployments or privileged pull-request events are permitted by this bootstrap.

## Release criterion
Do not mark FRONT-005 certified until complete integrated journeys, independent design review, accessibility, regression and representative user evidence satisfy the applicable Master Plan contracts. Preserve all existing security, release and founder approval boundaries.

## Cross-surface acceptance: FRONT-004 / FRONT-005 / FRONT-006
The same expert-grounded rubric covers (1) the authenticated Next.js web app in supported browser engines and responsive viewports and (2) the actual packaged Windows and macOS desktop app. Test each independently and also test cross-surface continuity of sessions, roles, approvals, agent/Voice state, evidence and recovery. For desktop, inspect native window scaling, keyboard/screen reader behavior, deep links, tray, OS permissions, audio device routing, installation, update and failure recovery. Maintain an explicit surface-by-journey coverage matrix with exact web build/desktop binary SHA, OS/browser, tenant/role and result. Shared component screenshots or browser-only green checks cannot certify native desktop. Preserve platform-appropriate UX without imposing identical layouts. Linux remains per its existing scope; native mobile is postlaunch under FRONT-007.
