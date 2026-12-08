# M2/M3 acceptance: exact-role web matrix and desktop install checklist

Prepared on Front head `d6ddf0bb5`; the Approvals row was updated on `6c81146f1` and `da64fcfb8`. Nothing in this file has been run with a real sign-in, on an installed device or on a signed build.

## Evidence kinds

| Code | Kind | Who can produce it | Certifies |
|---|---|---|---|
| **LR** | Local render: production build, isolated fixtures, pinned Chrome for Testing 149.0.7827.55 | Front, here | What the Front shows and asks for. Not Core enforcement. |
| **AH** | Authenticated hosted: exact build on a non-production deployment, isolated sign-in per role | Front plus an approved environment | The rendered journey against a real Core and real authorization |
| **ID** | Installed device: an unsigned build installed on Windows and macOS | Front plus machines | Install, keychain, deep links, notifications, uninstall |
| **SD** | Signed distribution: signed, notarized, with updater artifacts | Release owner plus keys | Distribution, update and signature checks |

An LR result never stands in for AH, ID or SD.

## FRONT-004/005: exact-role web matrix

**Roles** (one browser context each):
- **S-O:** SMB owner.
- **S-M:** SMB member.
- **M-OP:** MSP operator, owner in the MSP org and member in a client org.
- **E-A:** enterprise admin.
- **E-M:** enterprise member.
- **P-A:** platform admin with no selected org.

**Each cell gives:** what is local evidence today, then **AH:** what must run with isolated sign-in.

| Journey | S-O | S-M | M-OP | E-A | E-M | P-A |
|---|---|---|---|---|---|---|
| Onboarding / welcome | LR: welcome shot renders at 5 widths (responsive suite); onboarding checklist mobile offset (unit). **AH:** first sign-in, connect a source, first Goal | **AH** | **AH:** client invitation acceptance | **AH** | **AH** | **AH:** lands with no org, no admin controls |
| Goals: number, ledger, run trace | LR: unmeasured, measured zero, incomplete, run trace (desktop + phone, keyboard). **AH:** same Goal against Core | LR (same pages, read-only) **AH** | **AH:** client Goal visible only inside the client | **AH** | **AH** | **AH:** no Goal without an org |
| Plays: plan, start, pipeline | LR: plays and play-detail at 5 widths. **AH:** start a plan step (writes pause for approval) | **AH:** start denied or allowed per role | **AH** | **AH** | **AH** | **AH** |
| Approvals: approve, reject, unconfirmed | LR: an unconfirmed decision is held on every web decision surface (the Approvals page, the Trust & Safety queue, the run page's execute, in-graph and batch approvals, the assignment review dialog, and Home's quick Approve), on desktop + phone; 403 stays a refusal. An unconfirmed assignment push stays held across reloads until Core's record settles it; a 409 Core recorded as outcome_uncertain is held; a 403 read shows no access. **AH:** push to a real test destination with the connection dropped; no second push after a reload or from a second tab. **AH:** approve a real pending request; no second decision after a timeout on each surface | **AH:** no decide controls without `approve_writes` | **AH:** member in client: no decide | **AH** | **AH** | **AH** |
| Billing and entitlement (trial, past due, 402 late) | Unit: trial state; late 402 scoped to the workspace that sent it. LR: billing-states shot. **AH:** each billing state from Core | **AH** | **AH:** client billing never shown in the MSP org | **AH** | **AH** | **AH** |
| Client and workspace switching | LR: same-tab late answer, same-tab grant, cross-tab, environment switch (5 specs, desktop + phone). **AH:** real switch with a slow Core | **AH** | LR: accessible denial in the client. **AH:** switch MSP ⇄ client with requests in flight | **AH** | **AH** | **AH** |
| Denied actions | LR: role withdrawn → refusal, card back, no retry; 403 removes controls and moves focus to the section heading | LR: member cannot dismiss | LR | LR: admin read-only after 403 | **AH** | **AH** |
| Recovery (timeout, reconnect, stale) | LR: unconfirmed Approve; stale admin answers dropped. **AH:** network drop mid-decision, reload shows Core's record | **AH** | **AH** | **AH** | **AH** | **AH** |
| Accessibility | LR: status/alert roles, focus after refusal and unconfirmed decision, trace adds no tab stops, 8 pages × 5 widths without sideways scroll. **AH:** screen-reader pass (VoiceOver Safari, NVDA Chrome) on Goals, Approvals, assistant | **AH** | **AH** | **AH** | **AH** | **AH** |
| Performance | LR observation: goal-detail navigation timing on the local production build, desktop and phone. This is an observation, not a budget. **AH:** Web Vitals on the hosted build, throttled phone profile | **AH** | **AH** | **AH** | **AH** | **AH** |

### Exact-build steps (AH)

1. **Build.** Deploy exactly the integrated commit to a non-production project with its own Supabase project, a staging Core and synthetic orgs. Record the commit, the build ID and the URL. Record that `/e2e/shots` returns 404 there, because `NEXT_PUBLIC_PLAYWRIGHT_E2E` is unset.
2. **Fixture suite.** Run the LR suite against a fixture build of the same commit. This repeats the local evidence; it does not certify AH.
3. **Signed-in suite.** For each role, use per-role storage states created by an independently verified isolated sign-in, then run the journeys above with the browser pointed at the hosted URL.
   - **Record:** screenshots, console errors, and request scopes (`x-org-id`, `x-environment`).
4. **Sign-off.**
   - Front owner: the rendered results.
   - Core owner: enforcement (403s, scopes).
   - Algo: integration.
   - The product or release owner approves the hosted environment and the test accounts.

**Needs isolated sign-in:** every **AH** cell. No real or customer account may be used.

## FRONT-006: desktop install, update, uninstall, invalid signature and recovery

### Source facts
- Version `0.4.1`, identifier `app.gravitre.desktop`, product name `Gravitre`.
- Bundle targets: `all`.
- `createUpdaterArtifacts: false`, and no updater plugin.
- Windows `certificateThumbprint: null`; no Apple signing identity.
- Deep-link scheme: `gravitre`.

### Build artifacts

Build with `pnpm tauri build` from the exact commit. Expected artifacts:

| OS | Artifacts | Location |
|---|---|---|
| Windows x64 | `Gravitre_0.4.1_x64-setup.exe` (NSIS), `Gravitre_0.4.1_x64_en-US.msi` (WiX) | `src-tauri/target/release/bundle/{nsis,msi}/` |
| macOS | `Gravitre.app`, `Gravitre_0.4.1_<arch>.dmg` | `src-tauri/target/release/bundle/{macos,dmg}/` |

Record the SHA-256 of each artifact. The front-end bundle must match `evidence/build/desktop-dist.sha256` when built from this head.

### Checklist

| # | Check | Windows | macOS | Proof | Kind | Sign-off |
|---|---|---|---|---|---|---|
| 1 | Install the unsigned build | SmartScreen warning is expected | Gatekeeper blocks; right-click → Open | Installer log, first launch | ID | Front |
| 2 | Deep link `gravitre://` opens the app and only allowed routes | Registry handler | LaunchServices | Link test page; unknown link refused | ID | Front |
| 3 | Sign in, then quit and relaunch: the session is restored from the keychain | Credential Manager | Keychain | No token in web storage; `secret_get` after restart | ID + AH sign-in | Front, plus approval for the sign-in |
| 4 | Workspace switch and sign-out | | | Agent choice, unconfirmed decisions, tray counts cleared; Voice, Ask and Quick Ask stop | ID (behaviour already LR/unit) | Front |
| 5 | Notifications permission: granted, denied, revoked | | | No notification after a switch or sign-out | ID | Front |
| 6 | Update notice: newer, required, malformed or unreachable release file | | | Current / available / required / unknown; nothing downloaded | ID (logic unit-tested) | Front |
| 7 | Update by reinstall over 0.4.1 | | | Version shown; session kept or cleanly re-asked | ID | Front |
| 8 | Rollback: install the previous build over the newer one | No downgrade guard today | Replace the app | Older build runs; session valid or re-asked | ID | Release owner (downgrade policy) |
| 9 | Uninstall | Credential Manager and WebView2 data remain | Keychain items and WebKit data remain | List of what remains | ID | Product (credential clearing policy) |
| 10 | Signed install | Authenticode-signed MSI/NSIS | Developer ID signed and notarized | Signature verification output | SD | Release owner plus keys |
| 11 | Signed update: valid artifact accepted, tampered artifact refused, current build kept | | | Updater log | SD (needs an updater key and `createUpdaterArtifacts: true`) | Release owner plus keys |
| 12 | Recovery after a failed update or crash: relaunch restores the session; unconfirmed decisions are reconciled from Core | | | Store recovery tests (unit) plus device run | ID | Front |

Unsigned builds and local tests do not certify distribution. FRONT-007 native mobile stays postlaunch, and responsive web still gates release.
