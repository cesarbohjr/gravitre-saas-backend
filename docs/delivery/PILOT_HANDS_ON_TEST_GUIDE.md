# Hands-on checks before opening the Gravitre pilot

**Status: Not run.** These checks come after a separately approved deployment but before any pilot customer gets access. They supplement the [12 automated journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567); they do not change those results or the engineering-only certification. Do not deploy or turn on paid providers from this guide.

## Before you start

Integration gives each tester the approved test address, deployed build ID, disposable test workspace and sign-ins, approved connector fixture, and (for Desktop) both signed downloads. Use synthetic records and isolated test accounts. Keep customer traffic out. Stop and mark **Blocked** if any required input or approval is missing, or if the system points at customer records. Use a fresh workspace or fresh decisions for each pairing. Do not put credentials, customer data, or unredacted secrets in evidence.

## 1. Can someone run and approve a Goal using a screen reader?

**Open:** NVDA and Chrome on Windows 11; then VoiceOver and Safari on macOS 15 or later. Open the approved Gravitre web address. Use the keyboard only, with requester and approver in separate browser sessions.

**Do:** Sign in as requester. Open a Goal, review its choices and evidence, and start it. In the approver session, reject one pending decision with a reason, approve a second and check its final result, then leave a third pending. Have the workspace owner remove the approver through Settings → Team while the third decision is still open. Try to approve it if the control remains.

**Expect:** Every control has an understandable name and state. The reader announces waiting, rejection, approval and the final result, without calling approval completion. Focus stays usable. After removal the page announces loss of access, and the third action does not execute.

**Record:** Tester, OS, browser and screen-reader versions; words actually heard, focus before/after, and pass/fail at each step. Run both pairings. iPhone VoiceOver and NVDA + Firefox ESR remain separate broader-launch checks. [Full screen-reader procedure](FRONT_HUMAN_VERIFICATION_CHECKLIST.md#g-m2-signed-in-goal-and-approval-journey-with-a-screen-reader).

## 2. Does the real Desktop app install and update correctly?

**Open:** The signed Gravitre installers on clean machines for each confirmed launch OS and processor. Obtain the older and newer signed packages from Desktop. On macOS use the signed, notarized package.

**Do:** Verify the publisher signature, install the older package, open it and sign into the test workspace. Install the signed update normally, relaunch and check that the expected session is retained and the same workspace opens. Do not bypass an operating-system trust warning.

**Expect:** Both packages install normally, the update shows the expected version, and the existing test session and workspace remain usable.

**Record:** Tester, machine/processor, OS version, both package versions, publisher/signature result, install result, update result and session result. Save redacted screenshots or logs for failures. [Desktop runbook](FRONT_006_DESKTOP_RUNBOOK.md).

## 3. Does Voice behave correctly on actual devices?

**Open:** The approved Gravitre Voice surface on the in-scope phone and desktop devices, including signed Desktop for its microphone checks. Use only approved speech providers and synthetic prompts. The Voice owner confirms the device and audio route, recording method, and which scenarios apply before a session.

**Do:** Test microphone permission and denied/unavailable microphone guidance. Run five consecutive multi-turn cases, interrupt a reply while it is audibly playing, and verify the new turn. Measure audible interruption as well as first meaningful audible response and plan-only response under the original measurement conditions. Run the separate long-session and phone/car-audio cases at their applicable release stage; do not substitute desktop evidence for them.

**Expect:** Speech starts and stops at the right time; no clipped or repeated syllables, stale playback, or bleed between turns. Keep the original targets: 300 ms p95 for interruption, 500 ms p50 for first meaningful audible response, and 5 s p50 for plan-only. Report each target separately. If the approved provider, device or measurement setup is missing, mark that check Blocked.

**Record:** Tester, device, OS/app/browser versions, microphone and output route, sample count, timestamps, measured values and any failed turn. Attach approved redacted captures where permitted. [Voice test plan](gravitre-voice-3-master-engineering-qa-plan.md).

## Return one result sheet per system and pairing

Record: date/time and zone, tester, deployed build ID, device and software versions, scenario, expected result, actual result, **Pass / Fail / Blocked / Not run**, and private evidence link. For any failure write the exact steps to reproduce, without credentials. Integration attaches the results to the deployed build and obtains independent review before the pilot opens.

## Where these fit in the 12-test QA plan

- Screen reader: companion to the signed-in customer journey, approval/rejection and access-removal checks.
- Signed Desktop: companion to sign-in, session continuity and recovery checks; test the real installer and update, not the browser fixture.
- Real-device Voice: companion to Voice reconnect, recovery and timing checks; capture audible behavior that automated timings do not establish.

These are hands-on additions, not replacements for any of the 12 automated tests.
