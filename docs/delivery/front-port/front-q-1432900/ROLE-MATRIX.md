# Hosted role matrix (prepared; every AH cell NOT RUN)

Carried forward from `front-p12-da64fcf/M2-M3-ACCEPTANCE.md` and updated for head 1432900c1.

**Changes in this batch**
- **Push:** a later delivery time from Core no longer releases a held push. It is shown as information, and only Core's answer to the push request clears the hold. LR: a second tab and a reload send zero POSTs.
- **Voice turn:** an upstream stream that closes before its first byte reads "Voice service unavailable" with no retry.
  - **AH:** a Voice turn with the Voice service stopped, per role.
- **Desktop callback:** in a QA deployment with `NEXT_PUBLIC_DESKTOP_CALLBACK_SCHEME=gravitre-qa`, `/desktop/connect` returns to the QA app only.
  - **AH:** sign the QA desktop app in through that deployment.
- **Engines:** WebKit and Firefox must be added to the hosted run. Local runs were Chromium only.
- **Screen readers:** VoiceOver with Safari and NVDA with Chrome.

**Roles**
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
| Approvals: approve, reject, unconfirmed | LR: an unconfirmed decision is held on every web decision surface (the Approvals page, the Trust & Safety queue, the run page's execute, in-graph and batch approvals, the assignment review dialog, and Home's quick Approve), on desktop + phone; 403 stays a refusal. An unconfirmed assignment push stays held across reloads and tabs; a later delivery time from Core is shown but does not release it (1432900c1); a 409 Core recorded as outcome_uncertain is held; a 403 read shows no access. **AH:** push to a real test destination with the connection dropped; no second push after a reload or from a second tab. **AH:** approve a real pending request; no second decision after a timeout on each surface | **AH:** no decide controls without `approve_writes` | **AH:** member in client: no decide | **AH** | **AH** | **AH** |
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

