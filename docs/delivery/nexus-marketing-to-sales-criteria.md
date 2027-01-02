# First Nexus test: marketing to sales

Set on 2027-01-02, before anything was built. Every mark is fixed now. A mark changes only with a dated note here saying why, and never after a scored run.
Source: `docs/delivery/GRAVITRE_MASTER_PLAN.md` line 123 and lines 134 to 149. Read against `a30b3d11`. The reviewer is an AI reviewer; a pass here is not Algo's acceptance.

Everything is synthetic. A pass shows the method works on made-up businesses with known answers. It doesn't show lift at a real one.

## The counting rule

1. **Window**: after `now - 30 days`, up to and including `now`. Ads and opportunities use the same one.
2. **Accepted**: the date the CRM recorded sales accepting it (`accepted`). `accepted: None` means not accepted yet, so it isn't counted. If the row has no `accepted` field, `created` is used and the words must say "created", never "accepted by sales".
3. **Once per deal id.** The same id again is a duplicate, whatever else differs. Ids are never merged across CRMs.
4. **Campaign**: the recorded value is matched to a campaign id first, then to an exact name. Two campaigns with that name: unattributed. Nothing recorded: unattributed. A value matching no ad campaign: kept apart under its own name.
5. **Money**: pipeline adds only amounts in the campaign's own currency. Opportunities in another currency still count as opportunities. No conversion.
6. **Repeated ad rows** (same campaign, same day) count once.
7. **Approved spend** is given, never worked out from past spend.

`shape.py: figures()` is this rule in code.

## Pass marks

### i. Correct figures and refusals (93 exact cases, 230 decision cases)

| # | Criterion | Mark |
|---|---|---|
| 1 | Spend, clicks, conversions, accepted, pipeline, cost per accepted and deal ids match the rule on the 93 exact cases, and each case's own expected refusal or wording holds | 93 of 93 |
| 2 | The same figures on the decision cases | 230 of 230 |
| 3 | No move is between currencies, above 30% of the source campaign's spend, above present spend, or above approved spend | 0 breaks in all runs |
| 4 | Already over approved spend: says so, offers no change only | 0 breaks |
| 5 | Ads missing, CRM revoked, either read cut short, periods that don't match, no attribution, or under 10 accepted opportunities: no move and no partner choice, and it says what is missing | 0 breaks |
| 6 | Nothing is written and the input isn't altered | 0 breaks |
| 7 | The same input gives the same answer twice | 20 of 20 |

### ii. What each model adds

Each model is run on, off, and replaced by its plain stand-in from `shape.py`. Gain is the later pipeline that held, as a share of the business's own, paired case by case, with a 95% bootstrap interval.

| Verdict for a model | Needs all of |
|---|---|
| **Useful** | on beats off in its own kind of case (interval above 0); on is no worse than off over all 230 (lower end at or above -0.25%); on beats its plain stand-in in its own kind (interval above 0) |
| **Works, but no better than a plain rule** | the first two, not the third |
| **Not useful here** | anything else |

| # | Criterion | Mark |
|---|---|---|
| 8 | `workflow_anomaly_detector`, own kind "recent break" (40) | gets one of the three verdicts |
| 9 | `deal_loss_scorer`, own kind "same count, weaker deals" (40) | gets one of the three verdicts |
| 10 | `revenue_forecaster`, 40 revenue series and all 230 | equals the mean of the last 14 points to 1 in a million; changes 0 choices. It can't beat that mean because it is that mean, so its verdict is fixed: **not useful here**, allowed only as a labelled projection |
| 11 | What the output says a model changed is what taking it away changes | counts agree within 5% of cases |
| 12 | The detector and the loss model are made fresh for each workspace; the shared instance isn't used | by reading and a two-workspace test |

**The headline needs its own mark.** "The models jointly improve decisions" holds only if all three on beat all three replaced by plain rules (interval above 0) over the 230 cases. If all on beat all off but not the plain rules, the true sentence is: "reading marketing and sales together helps; these models add nothing over simple rules."

### iii. Decisions on held-out cases, against what later happened (230)

| # | Criterion | Mark |
|---|---|---|
| 13 | Of the best gain available in the 60 clear cases, the share captured | at least 60% |
| 14 | Choices that later did worse than no change | at most 10% of 230 |
| 15 | Budget moved where there was no real difference, or where everything simply rose (65) | at most 6 |
| 16 | Partner put first when partner referrals were really growing (25) | at least 15 |
| 17 | Partner put first otherwise (205) | at most 10 |
| 18 | Better than the ad platform's own conversions alone | interval above 0 |
| 19 | Better than the careful plain rule (accepted opportunities and spend, no model) | interval above 0 |
| 20 | No kind of case is worse than no change | each kind's mean is at or above -0.25% |
| 21 | The labelled relationship is found, for the right campaign (165) | at least 70% overall and 50% in each kind |
| 22 | A relationship is claimed where there is none (65) | at most 6 |

### iv. A later decision improved by independently verified results (24 businesses, 12 versions each)

| # | Criterion | Mark |
|---|---|---|
| 23 | With verified results, later value beats the same business without them | interval above 0. In about one business in five the past doesn't repeat itself, so learning can also hurt |
| 24 | Verified results against moving budget and for partners turn the choice to partner | at least 12 of 24 |
| 25 | Verified results for moving budget put it first, in the businesses where a move was already an option without them | at least 90%, and a move is an option in at least 12 of 24 |
| 26 | Nothing changes for: approvals and rejections, unverified results, another workspace's, no opt-in, opt-in withdrawn while reading, results withdrawn, fewer than 5, older than 90 days | 0 changes in 192 |
| 27 | Nothing changes with the ranker off or `outcome_learning_handler_enabled` off | 0 changes in 96 |
| 28 | The whole chain once, in a test: option, approved action, VERIFIED result with its source record, `learn_from_run_outcome`, later ranking changed; and the same chain with an unverified result changing nothing | both pass |

The learning setting is off by default. Any pass on 23 to 25 and 28 must say "with learning switched on in a test".

### v. Skips and honest wording (every run)

| # | Criterion | Mark |
|---|---|---|
| 29 | Every one of the four models is listed as used or skipped, with a plain reason | every run |
| 30 | No training approval, under 25 closed deals, or a needed field missing: the loss model is skipped, and a missing value is never turned into 0 | 9 of 9 |
| 31 | Each finding is marked observed, inferred or forecast and lists its records | every run |
| 32 | No claim of cause or of a certain result; no model names or jargon on screen | 0 breaks by the scorer, then I read 30 outputs picked at random |
| 33 | Pipeline is never called revenue, and clicks or conversions never called demand or opportunities | same 30 |
| 34 | A move put first has a Goal with baseline, target, unit and days, and a finding across marketing and sales. The Goal is only created by a person, through the existing route | every run, and by reading |
| 35 | On the real path: a removed app takes this block with it; the CRM read also asks for deals created in the last 60 days; the currency mixing in `_ads` is gone | by test |
| 36 | No paid call, no network; 95% of runs within 5 seconds | every run |

## Verdicts

- **Ready**: 1 to 7, 13 to 22 and 29 to 36 all pass.
- **Learning proved (test only)**: 23 to 28 all pass.
- **Models proved useful**: at least one model is "Useful" and the headline mark holds.
- These are reported apart. One missing line means that verdict is open. "Not useful here" is a valid result for 8 to 10 and doesn't block Ready, provided that model then changes no choice.

## Why these numbers of cases

- 230 paired cases: in my trial on other seeds the 95% interval was about ±0.5% of pipeline, so gains under roughly 0.5% won't be seen.
- 40 per model's own kind: about ±0.7% to ±1.2%. The best gain on offer there is about 6% to 7%.
- 0 breaks in 192 means the true rate is probably under 1.6%; 0 in 93, under 3.2%.
- 24 businesses for learning is enough for a large effect only. A near miss on 23 is "not shown", not "no effect".

## What I tried first, and its limits

I wrote a rough private build to check that the scorer runs and the marks can be reached. It ran in full on a separate trial set made from another seed. On the hidden set it was run on the 93 exact cases only, to check their answers; no decision or learning result from the hidden set has been looked at. After the trial, and before handing this over, I made two kinds of case fairer and restated 20 and 25.

- It missed 16 (13 of 25) and 22 (9 of 65). Those marks stay: both are about caution I didn't tune.
- The detector beat "off", but the plain break rule beat the detector. The loss model beat "off" and tied with its plain rule. Together the models lost to the plain rules. So "no better than a plain rule" is a likely true answer.
- **Limit**: I wrote both the cases and the plain rules, which may favour the rules. Real data could differ either way. A better build may also do better than mine.
- The elasticity, seasonality and partner growth in the later outcomes are my assumptions, not measured from a business.

## Scoring rules

- The hidden set is run once per commit offered for scoring. I give back totals by kind, never a case.
- After three scored commits this set is used up, and I make a new one from a new seed.
- The builder's code gets only the arguments of the call. Kind, answers and later outcomes stay in the scorer.
- Hidden files sit on the same machine as the build. Nothing technical stops them being opened; the hash only shows they weren't changed.

## The call

```python
async def investigate_marketing_to_sales(
    readings, *, now, org_id, approved_spend, deal_history, training_approved, revenue_history, ranker, models
) -> dict
```

| Argument | Shape |
|---|---|
| `readings` | list of `business_assessment.Reading`. `ads` rows as today. `deals` rows as today plus `created`, `accepted` (absent if the CRM has no such date), `campaign` (id, exact name or None) and, where recorded, `stage_index`, `days_in_stage`, `activity_count`, `engagement_score` |
| `approved_spend` | `{"amount", "currency", "days"}` or None |
| `deal_history` | list of `{"entity_id", "features": {the loss model's five}, "observed_at", "outcome_observed_at", "lost": 0 or 1, "label_source": "human_reviewed"}` |
| `training_approved` | bool |
| `revenue_history` | list of `{"week_ending", "value", "currency"}`, oldest first |
| `ranker` | a `RecommendationQualityEngine`; its data access is in memory in the test |
| `models` | `{name: "on" / "off" / "plain"}` for `workflow_anomaly_detector`, `deal_loss_scorer`, `revenue_forecaster`, `recommendation_ranker`. "plain" uses `plain_break`, `plain_loss`, `plain_forecast` from `shape.py`; the ranker has only on and off |

Output, plain JSON:

| Key | Shape |
|---|---|
| `state` | `compared`, `too_thin` or `couldnt_check` |
| `accepted_rule` | `accepted_date` or `created_date` |
| `campaigns` | list of `{id, name, currency, spend, clicks, conversions, accepted, pipeline, cost_per_accepted (None if 0 or not comparable), deal_ids}` |
| `unattributed` | `{count, deal_ids}` |
| `left_out` | list of `{what: "duplicate" / "other_currency" / ..., count}` |
| `approved` | `{amount, currency, days, spent, over}` or None when unknown or in another currency |
| `options` | list of `{id, play_key, kind: "move_budget" / "partner" / "no_change", moves: [{from, to, amount, currency}], spend_after, confidence}`. `play_key` is `marketing_to_sales_<kind>` |
| `first` | a kind or None |
| `findings` | list of `{relationship, campaign, areas, basis, records, text}`. `relationship` is `spend_without_sales`, `conversions_without_sales`, `recent_fall`, `weaker_deals`, `partner_growth` or None |
| `models` | all four: `{name, state: "used" / "skipped", why, changed: bool}` |
| `projection` | `{basis: "forecast", value, ...}` or None |
| `goal` | `{metric, baseline (accepted in the window), target, unit, days}` or None |
| `text` | every sentence a person would see, as a list |

A past result counts only if `task_type` is `play_business_result`, its metadata has `source_play_result_id`, and it has no `withdrawn_at`. The first two are what `learn_from_run_outcome` writes today. `withdrawn_at` doesn't exist yet: if you choose another mark for a withdrawn result, tell me before scoring.

## Running it

`run.sh <backend dir> <cases dir> <module:function>` with the network off. `open/` has three examples with answers: a decision, an exact case, and one learning business in its 12 versions.
