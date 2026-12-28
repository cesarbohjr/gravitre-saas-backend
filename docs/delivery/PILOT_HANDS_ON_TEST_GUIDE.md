# Hands-on checks before opening the Gravitre pilot

**Status: Not run.** These checks come after a separately approved deployment but before any pilot customer gets access. They supplement the [12 automated journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567); they do not change those results or the engineering-only certification. Do not deploy or turn on paid providers from this guide.

## Before you start

Integration gives each tester the approved test address, deployed build ID, disposable test workspace and sign-ins, approved connector fixture, and (for Desktop) both signed downloads. Use synthetic records and isolated test accounts. Keep customer traffic out. Stop and mark **Blocked** if any required input or approval is missing, or if the system points at customer records. Use a fresh workspace or fresh decisions for each pairing. Do not put credentials, customer data, or unredacted secrets in evidence.

**Check the labels before handing this to a tester.** The button names below come from the signed-in browser tests and Desktop runbook, not from a production walkthrough. On the approved deployed build, Front walks through the Web instructions once, Desktop checks the installed app's controls, and Voice checks its device controls. Update any differing label or menu path in this guide before the session. If a tester sees a different screen or no matching button, stop that step, record the first mismatch and a redacted screenshot, and have the owner correct the guide or the interface. Don't guess or count it as a pass.

## 1. Can someone run and approve a Goal using a screen reader?

**Open:** NVDA and Chrome on Windows 11; then VoiceOver and Safari on macOS 15 or later. Open the approved Gravitre web address. Use the keyboard only, with requester and approver in separate browser sessions.

**Do, using Tab and Enter instead of a mouse:**

1. Sign in as the requester. Open **Goals** → **Set a measured goal**. In **Your goal**, enter the test objective supplied by Integration. Choose **Review options**, read the evidence and select the prepared option, then choose **Save this goal**. The test workspace should already have the **SLA Rescue** Play installed in **Act with approval** mode; do not install or reconnect anything in a customer workspace.
2. On the saved Goal, open **Choose the ticket SLA Rescue should change**. Enter the disposable **Ticket number**, select **Resolved** under **New status**, and choose **Confirm this ticket**. Choose **Start ready steps**, then **Start steps**. Wait for the page to say it’s waiting for an approver.
3. In the separate approver session, open **Approvals** and select the first pending decision. Choose **Reject** and enter a reason on the Approvals page. For the second test decision, open its run and choose **Approve and continue**. Return to **Goals**, open the same Goal and read what finished and what is or is not verified.
4. Leave the third pending decision open in the approver session. In the owner session go to **Settings** → **Team**, select the disposable approver and remove that test member. Back in the approver session, try **Approve and continue** if it is still offered; otherwise record what the page announced and where focus moved.

**Expect:** Every control has an understandable name and state. The reader announces waiting, rejection, approval and the final result, without calling approval completion. Focus stays usable. After removal the page announces loss of access, and the third action does not execute.

**Record:** Tester, OS, browser and screen-reader versions; words actually heard, focus before/after, and pass/fail at each step. Run both pairings. iPhone VoiceOver and NVDA + Firefox ESR remain separate broader-launch checks. [Full screen-reader procedure](FRONT_HUMAN_VERIFICATION_CHECKLIST.md#g-m2-signed-in-goal-and-approval-journey-with-a-screen-reader).

## 2. Does the real Desktop app install and update correctly?

**Open:** The signed Gravitre installers on clean machines for each confirmed launch OS and processor. Obtain the older and newer signed packages from Desktop. On macOS use the signed, notarized package.

**Do:** On Windows, open the older signed installer and follow its prompts, then open **Gravitre** from the Start menu. On Mac, open the signed, notarized disk image, copy **Gravitre** to **Applications**, then open it. Sign into the test workspace. In the app, open **Settings** → **Check for updates**, following the approved update path for the supplied versions. When Gravitre reopens, check the displayed version and confirm the same test workspace is still open without signing in again. Stop on any unexpected trust warning; don’t bypass it.

**Expect:** Both packages install normally, the update shows the expected version, and the existing test session and workspace remain usable.

**Record:** Tester, machine/processor, OS version, both package versions, publisher/signature result, install result, update result and session result. Save redacted screenshots or logs for failures. [Desktop runbook](FRONT_006_DESKTOP_RUNBOOK.md).

## 3. Does Voice behave correctly on actual devices?

**Open:** The approved Gravitre Voice surface on the in-scope phone and desktop devices, including signed Desktop for its microphone checks. Use only approved speech providers and synthetic prompts. The Voice owner confirms the device and audio route, recording method, and which scenarios apply before a session.

**Do:** The Voice owner supplies the exact entry button and its label for each deployed surface before testers start; there is no assumed universal button. Open that control and allow the microphone when the browser or app asks. Say the approved sample objective, wait until you hear the reply, then speak a correction while it is still playing. Check that the old reply stops and that the next reply answers the correction. Repeat the five agreed multi-turn cases and the microphone-denied and unavailable cases. The Voice owner measures the audible timing on the recorded device, not from server logs. Run the separate long-session and phone/car-audio cases at their applicable release stage.

**Expect:** Speech starts and stops at the right time; no clipped or repeated syllables, stale playback, or bleed between turns. Keep the original targets: 300 ms p95 for interruption, 500 ms p50 for first meaningful audible response, and 5 s p50 for plan-only. Report each target separately. If the approved provider, device or measurement setup is missing, mark that check Blocked.

**Record:** Tester, device, OS/app/browser versions, microphone and output route, sample count, timestamps, measured values and any failed turn. Attach approved redacted captures where permitted. [Voice test plan](gravitre-voice-3-master-engineering-qa-plan.md).

## Before and after each action: check what the person understands

Walk through these checkpoints on the exact build before giving the guide to a tester. At each one, capture the screen or announcement before the action, immediately after, and after refresh or reconnect where relevant. Record the exact sentence and the next button that is available. If the interface and guide disagree, record which one is wrong. Fix confusing or missing product feedback rather than explaining it away in the guide.

| Checkpoint | Before the action | After the action |
|---|---|---|
| Connect Freshservice | The workspace and disposable account are identifiable; the guide says what will be connected. | The connection shows which workspace it belongs to and whether it is ready to use. |
| Create a goal and choose a Play | The objective, evidence, proposed action and exact ticket are clear. | The goal is visibly saved; the page shows what’s ready and what still needs approval. Nothing has been written. |
| Start, approve, or reject | The requester knows who needs to act. Only an eligible approver is offered a decision. The action and target are clear. | The page distinguishes waiting, approved and declined. A recorded approval does not mean the work finished. |
| Check the outcome | The run shows what is still running or waiting for confirmation. | Web, Chat and Voice distinguish verified change, unverified result and partial completion. Show what finished and what can safely happen next. |
| Remove access or reconnect | A pending decision is visible in the right workspace and account. | Reconnecting shows the same permitted state. Lost access removes controls and protected details; a stale click has no effect. |
| Install and update Desktop | The installer and app identify the publisher, current version and available update. | The app opens at the expected version and explains whether the test session was retained or sign-in is needed again. |
| Use Voice and interrupt it | The microphone and listening state are clear; if permission is denied, the next step is explicit. | The old reply stops, the new request is handled, and any approval or outcome agrees with Web. |

**Open interface gap:** The Approvals page can label a shared queue “Waiting on you” when a request is waiting for someone else. Check this in both accounts; the release walkthrough must distinguish a personal action from a decision the person can only observe. This is not a change to who can approve.

## Return one result sheet per system and pairing

Record: date/time and zone, tester, deployed build ID, device and software versions, scenario, expected result, actual result, **Pass / Fail / Blocked / Not run**, and private evidence link. For any failure write the exact steps to reproduce, without credentials. Integration attaches the results to the deployed build and obtains independent review before the pilot opens.

## Where these fit in the 12-test QA plan

- Screen reader: companion to the signed-in customer journey, approval/rejection and access-removal checks.
- Signed Desktop: companion to sign-in, session continuity and recovery checks; test the real installer and update, not the browser fixture.
- Real-device Voice: companion to Voice reconnect, recovery and timing checks; capture audible behavior that automated timings do not establish.

These are hands-on additions, not replacements for any of the 12 automated tests.
