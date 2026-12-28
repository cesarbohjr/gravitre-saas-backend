# Hands-on checks before opening the Gravitre pilot

**Status: Not run.** These checks come after a separately approved deployment but before any pilot customer gets access. They supplement the [12 automated journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567); they do not change those results or the engineering-only certification. Do not deploy or turn on paid providers from this guide.

## Before you start

Integration gives each tester the approved test address, deployed build ID, disposable test workspace and sign-ins, approved connector fixture, and (for Desktop) both signed downloads. Use synthetic records and isolated test accounts. Keep customer traffic out. Stop and mark **NOT RUN** if any required input or approval is missing, or if the system points at customer records. Use a fresh workspace or fresh decisions for each pairing. Do not put credentials, customer data, or unredacted secrets in evidence.

**Labels.** Buttons and menu names are in **bold**. Those in part 1, and the web Voice labels in part 3, were read off the running test build on 2026-12-28. Anything marked **[preflight]** was read from the app's source or runbook and has not been seen on a deployed or signed build. Front, Desktop and Voice each walk their part once on the approved build and correct this guide before a tester starts. If a tester can't find a button, they stop that step, write down the first difference and take a redacted screenshot. Don't guess, and don't count it as a pass.

**Fill in this sheet before the session.** The tester needs every line.

| What | Value |
|---|---|
| Web address and build | |
| Test workspace name | |
| **Requester** sign-in: owns the workspace, starts the Goal | |
| **Approver** sign-in: an admin of the same workspace, not the requester | |
| Test ticket number in the Freshservice test account. Its status must be **Open** at the start | |
| First and second Desktop installers, with version numbers | |

The workspace needs one connected Freshservice test account and the **SLA Rescue** Play installed in **Act with approval** mode. A Play is a ready-made job Gravitre can run. Do not install or reconnect anything in a customer workspace.

## 1. Can someone run and approve a Goal using a screen reader?

**Devices and apps:** Windows 11 with Chrome and NVDA. Then macOS 15 or later with Safari and VoiceOver. Do the whole part on each, with a fresh workspace.

**Set up:** Turn the screen reader on first. Open the web address in two separate browser profiles or windows that don't share a sign-in: one for the requester, one for the approver. If the approver sees another workspace, open the workspace name at the top left and choose the test workspace. Don't use the mouse. **Tab** moves forward, **Shift+Tab** back, **Enter** presses. The first Tab on a page reaches **Skip to main content**; use it. In Safari, first turn on Settings → Advanced → **Press Tab to highlight each item on a webpage**.

### Before the run, as the requester

| Do | You should hear or find | It fails if |
|---|---|---|
| 1. Open **Goals** in the left menu, then **Set a measured goal**. | A dialog named “Set a measured goal”, with focus in **Your goal**. | Focus stays behind the dialog, or the field has no name. |
| 2. Enter `Reduce SLA breaches by 20% this quarter`. Choose **Review options**. | What it counts as, the target “A 20% change from your starting point”, and the options. Each says what it does, the app it uses, whether it asks for approval, and what evidence exists. **SLA Rescue** is one of them. There is nothing to select. | The options appear without being announced or reachable, or evidence is claimed that isn't there. |
| 3. Choose **Save this goal**. | The Goal page opens with focus on its title, and “Goal saved. Nothing has started yet.” | It sounds as if work has started. |
| 4. Move to **Choose the ticket SLA Rescue should change**. Before filling it in, find **Start ready steps**. | With the button's name you hear “No ticket is chosen yet, so SLA Rescue won’t start.” Don't press it yet. | No warning is heard with the button. |
| 5. Enter the **Ticket number**. Set **New status** to **Resolved**. Choose **Confirm this ticket**. | “Ticket … will be set to Resolved after you start the plan and the change is approved.” Focus is on that sentence. | You can't tell which ticket or what will change. |

### During the run

| Do | You should hear or find | It fails if |
|---|---|---|
| 6. Requester: choose **Start ready steps**, then **Start steps**. | “1 run started”, with focus on it. Under **Next step** the Goal says “Waiting for an approver”. | The requester is told the decision is waiting on them. |
| 7. Requester: open **Approvals**. | The request is listed under **Pending decisions**, says “Waiting for someone else to approve”, and has no **Approve** button. | The requester is offered **Approve**. |
| 8. Approver: open **Approvals** and the request. | “Set Freshservice ticket … to Resolved”, who asked, and **Approve** and **Reject** by name. On a phone, if the bar can't show everything, its first button is **Review all 2 changes** (with the real number), **Review the full change** or **Review the full request**. It opens the details, decides nothing, and then **Approve** appears. | The change or the ticket is missing, or a button has no name. |
| 9. Approver: choose **Reject**. Try to finish with the reason empty, then enter `Wrong ticket, please use a different status` and choose **Reject**. | A dialog, “Reject this request?”, with focus in **Reason for rejecting**. **Reject** is unavailable until a reason is entered. Then “Rejected. Nothing ran. Your reason is saved.” Focus goes to the next request or the page heading. | It rejects without a reason, or focus is lost. |
| 10. Requester: return to the Goal. | Under **Next step**, “The change was rejected. That run made no change after the rejection.” **See what happened** opens the run, which gives the reason and who rejected it. | It sounds as if the change was made, or no reason is given. |
| 11. Requester: on the Goal, choose the same ticket again, set **New status** to **Closed**, confirm it, then **Start ready steps** → **Start steps**. | A new request is waiting for the approver. | The page offers to repeat the rejected one. |
| 12. Approver: open the new request, choose **View the run**, then **Approve and continue** once. | The decision, then separately what the run did. Focus goes to the run's title. | “Approved” is presented as “finished”, or focus is lost. |

### After the run

| Do | You should hear or find | It fails if |
|---|---|---|
| 13. Requester: open the Goal from the run with **Open the Goal**. | Under **Next step**, that measurements are still being confirmed and there is nothing to do yet. Under **Runs**, “Run finished. Not verified yet.” That is the expected result here, not a failure: the run doesn't count until the source system confirms it. | It says success, or the state is given only by color or an icon. |
| 14. Refresh the page. Then turn the network off for ten seconds, turn it on again, and wait. | The same Goal, state and result. | The state changes, or the page goes blank. |

### When access is removed

| Do | You should hear or find | It fails if |
|---|---|---|
| 15. Requester: confirm the ticket once more with **New status** set to **Open**, and start it. Approver: open that run and leave it on screen. | **Approve and continue** is offered. | |
| 16. Requester: open **Settings** → **Team members**. Next to the approver choose **Edit**, then **Remove from team**, then **Remove member**. | A question naming the person, then that they were removed. | You can't tell which person you are removing. |
| 17. Approver: without refreshing, choose **Approve and continue**. The page may already have said that access is gone; record that instead. | “You no longer have access to this workspace. Nothing was done.” and to ask a workspace owner to add you again. Focus is on that message. The decision buttons are gone. | Any other result, or silence. |
| 18. Requester: open the run. | It is still waiting, and the ticket is unchanged. | The change was made. |

Save a recording of the screen reader's speech if you can, otherwise write down the words you heard. iPhone VoiceOver and NVDA with Firefox are separate, later checks: **NOT RUN**. [Full screen-reader procedure](FRONT_HUMAN_VERIFICATION_CHECKLIST.md#g-m2-signed-in-goal-and-approval-journey-with-a-screen-reader).

## 2. Does the real Desktop app install and update correctly?

**Devices:** One clean machine for each supported system: Windows 10, Windows 11, Mac with Apple silicon and Mac with Intel. "Clean" means Gravitre was never installed there. **App:** the first and second signed installers. **Account:** the requester. Use the Goal from part 1, or save one on the web first.

**The Desktop app has no Goals screen.** Its **Open Gravitre** button opens Gravitre in your browser, and the Goal is there. **The app doesn't install updates itself.** You install the newer version over the older one.

Every label in this part is **[preflight]**.

| Do | You should see | It fails if |
|---|---|---|
| 1. **Windows:** run the first installer (`Gravitre_<version>_x64-setup.exe`) and follow it. **Mac:** open the first `.dmg` and drag **Gravitre** into **Applications**. | On Windows, Gravitre's verified publisher name if Windows asks. | An unknown-publisher, damaged or can't-be-opened warning. Stop. Don't bypass it. |
| 2. Open **Gravitre** from the Start menu or Applications. | A window titled “Sign in to Gravitre”. | It doesn't open. |
| 3. Choose **Sign in with your browser**. Check that the code in the browser matches the one in the app, and approve it. | The app opens signed in, with **Home**, **Ask**, **Assignments**, **Approvals**, **Activity** and **Voice** in the left menu. | The codes differ. Stop. |
| 4. Choose **Open Gravitre**. In the browser open **Goals** and the test Goal. | The same workspace and Goal. Write down the Goal's name and state. | A different workspace. |
| 5. In the app, open the account menu → **Settings** → **Updates**. | “Version” and the first version's number. | Another number. |
| 6. Choose **Check for updates**, then **Download**. | The new version is offered, and the download page opens in your browser. The release owner has to publish the second version for the test first. If they haven't, use the second installer you were given and mark this step NOT RUN. | It says you're up to date when the second version is published. |
| 7. Quit Gravitre. **Windows:** run the second installer over the first. **Mac:** drag the new **Gravitre** into **Applications** and choose **Replace**. | It installs without removing the old one first. | Any security warning. Stop. |
| 8. Open Gravitre again. Look at **Settings** → **Updates**. | The second version's number, and you are still signed in to the same workspace. | You have to sign in again, or the number didn't change. |
| 9. Choose **Open Gravitre** and open the Goal. | The same name and state as in step 4. | It is missing or different. |

Save both version numbers, a screenshot of each **Updates** screen, and any warning. [Desktop runbook](FRONT_006_DESKTOP_RUNBOOK.md).

## 3. Does Voice behave correctly on actual devices?

**Devices:** a Windows computer and a Mac, each with its built-in microphone and speakers, then with a headset. **Apps:** Gravitre in Chrome on Windows and Safari on Mac, then the signed Desktop app. **Account:** the requester. Only an approved speech provider, and only the sentences below.

**Where to start Voice**

- **Web:** choose **Ask Gravitre** at the bottom right. In the panel, choose the waveform button to the left of the message box, named **Start voice**. Allow the microphone if the browser asks.
- **Desktop [preflight]:** choose **Voice** in the left menu, then the round button under “Tap the orb to talk”. To check the microphone first, use **Settings** → **Test microphone**.

| Do | You should hear and see | It fails if |
|---|---|---|
| 1. Start Voice. | “I'm listening”, and buttons named **Mute microphone** and **End voice session**. | You can't tell whether it is listening. |
| 2. Say “What is my goal to reduce SLA breaches waiting on?” | A spoken answer that agrees with the Goal page. | It claims a result the Goal page doesn't show. |
| 3. Say “Explain that in more detail”. While it is speaking, say “Stop. Just tell me who has to approve it.” | The old answer stops, and the new one answers the correction. | The old answer continues or comes back, or words are cut or repeated. |
| 4. Choose **Mute microphone** and speak. Then unmute and speak. | No reply while muted. A reply after. | It hears you while muted. |
| 5. Turn the network off for ten seconds, then on. | A clear message, and either it continues or you can start again. Nothing is done twice. | It looks connected but isn't. |
| 6. Choose **End voice session**. Block the microphone for this site in the browser, then start Voice again. | A message that the microphone is blocked and how to allow it. You can still type. | Nothing happens, or it looks as if it is listening. |
| 7. Unblock it, unplug or turn off every microphone, and start Voice again. | “No microphone was found. Connect one, then start voice again. You can also type instead.” | Nothing happens. |

**Timing.** The Voice owner records the room with a second device and measures from the recording, not from server logs: from the moment the tester starts to interrupt until the old answer can no longer be heard. The limit is 300 ms for 95 of every 100 interruptions. Also measure 500 ms (half of answers) to the first meaningful sound and 5 seconds (half) for a plan. The Voice owner sets the number of attempts before starting. Report each separately, with every sample.

**When each is due**

| Check | Due | Status |
|---|---|---|
| Steps 1 to 7 above on real devices | After an approved deployment, before the private pilot | **NOT RUN** |
| 300 ms interruption | After an approved deployment, before the private pilot | **NOT PASSED** |
| 20-minute conversation | After launch | **NOT RUN / NOT PASSED** |
| Phone app microphone | After launch | **NOT RUN / NOT PASSED** |
| In-car audio | After launch | **NOT RUN / NOT PASSED** |

If the provider, device or recording setup is missing, mark the check NOT RUN and say what was missing. [Voice test plan](gravitre-voice-3-master-engineering-qa-plan.md).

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

**Known limits, so testers don't report them twice.** On a page with many controls, keyboard users who don't use **Skip to main content** press Tab 40 or more times. For chat, browser extension and tool requests only, the Desktop app's **Approvals** may show **Approve** to the person who asked; Gravitre checks again when it is chosen. If it shows **Approve** to the requester of the test Goal, that is a failure: report it. **Assignments** still uses “waiting on you” for its own items. If a change to one ticket was never confirmed and the same Play later succeeds on another ticket, the Goal's **Next step** moves on; the unconfirmed run stays under **Runs**. A goal worded “Resolve 95% of tickets” is read as a 95% change; the review says so before saving and suggests “to 95%”.

## Record every step the same way

One sheet for each device and browser or app. One row for each step.

| | |
|---|---|
| Tester, date, time and time zone | |
| Web address and build, or Desktop version | |
| Device and exact OS version | |
| Browser and screen reader versions, or microphone and speaker | |

| Step | Expected | What actually happened, in the words you saw or heard | PASS / FAIL / NOT RUN | Screenshot or recording |
|---|---|---|---|---|
| | | | | |

- **PASS** only if the step did what this guide says, without help. **FAIL** if it didn't, or you needed help to find the button. **NOT RUN** if you couldn't do it; say why.
- For a failure, write how to make it happen again. Leave out passwords and customer data.
- A walkthrough done by a script, or by someone who already knows the screens, doesn't count.
- Integration attaches the sheets to the deployed build and gets an independent review before the pilot opens.

## Where these fit in the 12-test QA plan

- Screen reader: companion to the signed-in customer journey, approval/rejection and access-removal checks.
- Signed Desktop: companion to sign-in, session continuity and recovery checks; test the real installer and update, not the browser fixture.
- Real-device Voice: companion to Voice reconnect, recovery and timing checks; capture audible behavior that automated timings do not establish.

These are hands-on additions, not replacements for any of the 12 automated tests.
