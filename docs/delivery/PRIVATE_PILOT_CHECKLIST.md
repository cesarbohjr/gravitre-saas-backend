# First private pilot: scope and checklist

**Status: NOT OPEN.** Owner decisions of 2026-12-28. These set the pilot's scope only. They are not M2 sign-off, not release approval, and they waive nothing in the Master Plan. The evidence is in [`m1-gap-ledger.md`](m1-gap-ledger.md), "M2 checklist against existing evidence".

## 1. Changes Gravitre may make

| App | In the pilot | Evidence |
|---|---|---|
| Freshservice | **One action: change a ticket's status**, with approval. It is the only Freshservice change Gravitre has | Synthetic data and a stand-in for Freshservice (M2-13 and the journeys). Not yet run against a real Freshservice account |
| HubSpot, Salesforce, Jira, Zendesk | **No changes** | Not qualified. When the app gives no answer to an update, Gravitre can count a record that merely matches as proof. The Freshservice timeout result does not apply to them |
| Any other app | **No changes** | No M2 evidence |

**How changes are kept out.** Gravitre has no setting that turns off changes for one app. The "read-only in live" limit is set per agent and covers only what that agent does. So in a pilot workspace, either:
- the app is not connected, or
- it is connected with a provider account that can only read, checked by trying a change and seeing the provider refuse it.

## 2. Reading, tracked separately

Reading is a separate decision for each app. Approval to read never allows a change.

| App | Reading in the pilot | What is missing |
|---|---|---|
| Freshservice | Yes: ticket, ticket list and ticket activity | The same reads against a real account |
| HubSpot, Salesforce, Jira, Zendesk | **Not decided** | An owner decision for each app, a read-only provider account, and a live read check. The HubSpot and Zendesk live-provider checks are DEFERRED in the Master Plan |

## 3. Screen readers

| Pairing | First pilot | Broader launch validation | Result |
|---|---|---|---|
| NVDA with Chrome, Windows | **Required** | Required | **BLOCKED**: no tester or computer named |
| VoiceOver with Safari, macOS | **Required** | Required | **BLOCKED**: no tester or computer named |
| VoiceOver with Safari, iPhone | Not required | **Required** | **NOT RUN** |
| NVDA with Firefox ESR, Windows | Not required | **Required** | **NOT RUN** |

A desktop pass is not a phone pass, and a Chrome pass is not a Firefox pass. Do not say that iPhone VoiceOver or NVDA with Firefox was tested.

**Commitments checked on 2026-12-28.** No current launch commitment requires either moved pairing by name. Two things still apply:
- The Master Plan (FRONT-005) puts mobile web, the supported browser engines and accessibility before launch. So both pairings move to a later stage; they are not dropped.
- The website and self-registration have been open to the public since 2026-10-16, so people on iPhones and Firefox can already use it. No public page found promises screen-reader support.

## 4. Before the pilot opens

| # | Item | Owner | Status |
|---|---|---|---|
| P1 | M2 closed under its own rules | Integration and the owner | OPEN |
| P2 | Both required screen-reader pairings passed on the exact build | Front | BLOCKED |
| P3 | Freshservice reads and one approved status change checked against a real, disposable ticket, after an authorized deployment | Integration; the owner authorizes | NOT RUN |
| P4 | Each pilot workspace checked: no other app connected, or only through an account that cannot change anything | Integration | NOT RUN |
| P5 | Public wording clarification (section 6) approved and live | The owner approves; Front publishes | DRAFT, NOT PUBLISHED |
| P6 | Participants have the text in section 5 | The owner | DRAFT, NOT SENT |
| P7 | Release approval | The owner | NOT GIVEN |
| P8 | Freshservice automatic start confirmed off in each pilot workspace (section 4a). Confirms a default; does not hold up opening the pilot | Integration | NOT RUN: no pilot workspace exists yet |
| P9 | Migration `20261228180000` applied through the governed release, after the web app of the same commit. Until then a member can still read teammates' emails straight from the database | Integration; the owner authorizes | NOT APPLIED |

### 4a. Freshservice automatic start is off

People start Freshservice work by hand in the pilot (owner decision, 2026-12-28). Starting from a ticket event is off on the server unless `FRESHSERVICE_AUTO_START_ENABLED=true` is set, whatever is saved on a connection, and the setup panel is on no page. In each pilot workspace:

1. Confirm that variable is not set on the deployed server.
2. Run this read-only query with the workspace's ID. All three numbers must be 0. The second and third cover two general features an admin could use to start any workflow without a person: a workflow's own signed web address, and a schedule.

```sql
SELECT
  (SELECT count(*) FROM connectors c WHERE c.org_id = :'workspace'
     AND c.config ->> 'freshservice_triggers' IS NOT NULL AND c.config -> 'freshservice_triggers' <> '[]') AS ticket_triggers,
  (SELECT count(*) FROM workflow_defs w WHERE w.org_id = :'workspace' AND w.webhook_config ->> 'enabled' = 'true') AS open_webhooks,
  (SELECT count(*) FROM workflow_schedules s WHERE s.org_id = :'workspace' AND s.enabled) AS schedules_on;
```

If a number isn't 0, ask the workspace's owner whether they want it, and turn it off in the product if not. Don't open the Freshservice trigger address to check: reading it creates a webhook secret.

## 5. Text for participants (draft)

> **What Gravitre can change in this pilot**
>
> Gravitre can make one kind of change: updating the status of a Freshservice ticket. Someone you choose approves each change first.
>
> Gravitre will not make changes in HubSpot, Salesforce, Jira, Zendesk or any other app during the pilot. Please don't connect them unless we have agreed read-only access with you.
>
> **If Freshservice doesn't answer**
>
> Gravitre marks the change as unconfirmed and doesn't send it again. It may or may not have gone through. Check the ticket in Freshservice before you run it again.
>
> **Screen readers**
>
> [Complete only after testing: name the pairings that passed.] We have not tested VoiceOver on iPhone, or NVDA with Firefox.

## 6. Public wording: draft clarification, NOT PUBLISHED

**Is one needed? Yes.** The public pages imply that every connected app has the same write proof:

| Page | What it says now | Problem |
|---|---|---|
| Guide, Connect integrations | Lists HubSpot, Salesforce, Jira and Zendesk under "production-ready vendors" | Reads as equal support for changes. Freshservice is not listed |
| Their four integration pages | HubSpot "actions", "query and update" Salesforce, "create and search" Jira, "update support records" in Zendesk | Nothing about a change that gets no answer |
| Blog, AI transparency and approval | "If neither is available, we tell you it failed rather than showing a false success" | Not accurate for any app. An unanswered Freshservice change is unconfirmed, not failed. In the other four, a matching record can be counted as success |

**Proposed text**

1. Guide "Connect integrations", a note directly under the vendor table:

   > **Changes in connected apps.** This list covers connection and setup. It doesn't mean every app has the same support for confirming or recovering a change. If an app doesn't answer after Gravitre sends a change, check the record in that app before you run it again.

2. HubSpot, Salesforce, Jira and Zendesk pages, one line under the introduction:

   > If a change gets no answer from {app}, check the record in {app} before you run it again.

3. Blog, in the takeaways, the question "What happens if an AI action does not return clear proof it worked?" and the "Failed" item. Replace the sentence saying an action without proof is marked failed with:

   > If an app doesn't confirm a change, it may or may not have gone through. Check the record in that app before you run it again. How well Gravitre can confirm a change depends on the app.

The draft does not mention the private pilot, remove any app, or change what is said about reading. It does not add a Freshservice page.

## Mandatory hands-on checkpoint before the pilot

The pilot remains **NOT OPEN**. M2 is certified only for the independently accepted synthetic engineering scope. After separately authorized deployment and before any pilot access, Front must pass both desktop screen-reader pairings, Desktop must pass signed install and update with session retention, and Voice must complete the applicable device checks under their original criteria (including 300 ms p95 for interruption). The 20-minute Voice conversation, phone app microphone and in-car audio tests are not among them: the founder moved those until after launch on 2026-12-28, and they stay NOT RUN. Keep all deferred outcomes unpassed until verified. Integration records exact-build results and obtains independent review before pilot opening. No production change, paid use, or live data is authorized by this record. See [the M2 decision](m1-gap-ledger.md#m2-certified-for-the-engineering-scope-only--2026-12-28-utc).

Testers: use the [plain-language hands-on test guide](PILOT_HANDS_ON_TEST_GUIDE.md) for systems, steps, expected results, and what to record.

## 7. After deployment: one list for M3 and the 43 findings

What the 43 findings and M3 still need from a live system, a real device or a person. **All are NOT RUN**; the 300 ms interruption check in A10 stays recorded as **NOT PASSED**. Their criteria are unchanged. They don't hold up engineering certification; they do hold up what the "When" column says. If this list and the ledger's row-by-row list ("The 43 findings") ever differ, the ledger governs. ECO-001 is counted under ECO-002.

Every finding also needs three things that this table doesn't repeat: independent review of the released build, a rollback result (A2) and Cesar's approval.

Use disposable test records and test accounts. Write down the date, the version shown on `/health`, what you did and what you saw.

| # | Check | How | Pass | When | Covers |
|---|---|---|---|---|---|
| A1 | One version everywhere | Open the web, API and worker version pages | All show the released commit; the website uses the real API address, and one signed-in request on each web address reaches it | Right after deployment | P27-01, DEC-017 |
| A2 | Rollback | Roll back to the named build, then forward | Finished work is still there; nothing runs twice | Right after deployment | P27-01, P27-08, all release rows |
| A3 | Restart | Restart the worker while a run is going | The website keeps answering; the run ends once; no second change | Right after deployment | P27-05, P27-08, DEC-006 |
| A4 | Workspaces stay apart | Two test workspaces; open one's records from the other | Refused everywhere; no private text in the logs. After deleting a test workspace, none of its saved memory is left in the database | Before the pilot opens | P27-06, ECO-003, DEC-011 |
| A5 | One real ticket | Ask for a status change on a disposable Freshservice ticket; refuse one, approve one | Refused: ticket unchanged. Approved: changed once, one receipt, one notice, one charge | Before the pilot opens | ECO-002, ECO-005, ECO-010, ECO-012, ECO-013, P27-02 to P27-04, DEC-003, DEC-005, DEC-012 |
| A6 | Account states | Connect, let expire, then remove a test account | Ready only when it can do the action; refused in the other states | Before the pilot opens | ECO-015, DEC-004 |
| A7 | Saved records agree | Read-only comparison of run copies and the two audit stores | Same totals and same results; read the hosted table's columns first | Before the pilot opens | ECO-014, DEC-007, DEC-008, DEC-019 |
| A8 | Path share | Read which path a week of requests took, and why | Every hand-off has a named reason | First week | ECO-011, DEC-001, DEC-018 |
| A9 | What real use touches | Compare a month of traffic with the list of routes, functions and modules | Each unused item has an owner's decision | First month | ECO-006, DEC-020 |
| A10 | Voice on real devices | [Hands-on guide](PILOT_HANDS_ON_TEST_GUIDE.md), section 3, steps 1–7 (including mute, reconnect and a blocked or missing microphone) | First useful sound at most 500 ms, half the time or better; a plan within 5 seconds, half the time or better; silent within 300 ms of an interruption, 95 times in 100; words and record numbers right; new voices sound right; each spoken reply plays once, in order; another person's voice connection is refused | Before the pilot opens | ECO-004, ECO-009, P27-07, DEC-010, DEC-015, DEC-016 |
| A11 | Hosts and workflows | Read DNS, version, traffic and cost of both website hosts, and the protected-environment settings | The owner keeps or retires the old host | First month | ECO-008, DEC-013, ECO-007 |
| A12 | Screen readers | Hands-on guide, section 1 | Both required pairings pass. The later pairings in section 3 keep their own schedule | Before the pilot opens | FRONT |
| A13 | Signed Desktop | Hands-on guide, section 2 | Installs and updates, and is still signed in to the same workspace and showing the same state afterwards | Before the pilot opens | FRONT |
| A14 | One hour of load on a separate copy of the system, and two hosts | The existing load plan, unchanged limits | Every limit in every run | Deferred, NOT PASSED; Cesar sets when | M3A |
| A15 | 20-minute Voice, phone app and in-car | Hands-on guide, section 3 | As written there | After launch | M3C |
| A16 | An alert reaches a real inbox | Set the operator address and mail settings, cause a harmless alert | It arrives | Right after deployment | Integration |
| A17 | Four decisions for Cesar | DEC-002: keep the older agent engine, or plan its removal ([record](dec-002-agent-engine-record-2026-12-31.md)). DEC-009: what conversation text the turn record may hold. DEC-011: how long each kind of memory is kept. DEC-014: which hosted voice models are allowed, after reading the configured one | Each decision is written in the ledger. For DEC-009, one turn is then read back from the released database | Before the pilot opens | DEC-002, DEC-009, DEC-011, DEC-014 |
