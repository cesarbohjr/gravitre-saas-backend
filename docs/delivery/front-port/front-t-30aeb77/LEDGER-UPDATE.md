# Ledger update: front-t-30aeb77

| Item | Disposition |
|---|---|
| DEC-016, Push fix, Push timing fix | Already integrated per Algo. Not replayed; the batch shares 0 files with them. |
| `front-s-9035049` (`90350498c`) | Prerequisite for parts A and C. Front doesn't know whether Algo applied it. |
| M1 harness: same Goal, workspace, environment UUID, run and receipt; provenance; WebSocket refusal; UTC/Vancouver | New `319f61ad7`. **Harness fixed. Joined acceptance stays open:** the `2691874d8` captures lack the fields listed in `M1-CAPTURE-FIELDS.md`, and `79ce705` is not available. |
| Desktop QA isolation | New `8d47a688e`, `7ed0eb314` (and flake fix `70196e370`). Fixed locally. Signing, notarization, devices and feed publishing are open (release owner). |
| FRONT-002 capability map | New `26560bced`. Still **Partial**; nothing certified. |
| FRONT-001 contrast comparisons | New `424599351`. Evidence only. **Design approval PENDING.** |
| MSP and enterprise route cases | New `9e3e478b2`. Green on Chromium, Firefox and WebKit against `next start`. |
| Screenshot baselines | New `5efd2dece`, `610565912`. Chromium only. Firefox/WebKit baselines are not established. |
| Build-backed verification, paired performance, QA matrices | New `30aeb77c3`. Usability, VoiceOver/NVDA and hosted-by-role are **NOT RUN**, with prerequisites. |
| 30 local delivery-copy commits on `claude/pensive-edison-wq49yx` | All **documentation-only**; see `LOCAL-COMMITS.md`. Not pushed. |
| Durable Push reconciliation, DEC-015, joined Core evidence, E01–E24, deployed routing | Unchanged owners (Core / Algo / release owner). |
| FRONT-007 native mobile | Postlaunch, unchanged. Responsive web stays prelaunch. |
