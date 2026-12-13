# Router-intelligence live ablation v3 (framed forecast): result (2026-12-13)

- **Preregistration:** `backend/app/ml/ablation/intelligence_prereg_v3.json`, committed in `78d0ec2f6` before any call.
- **Approval:** the owner approved this run with a cap of about $15.
- **Result file:** `backend/app/ml/ablation/intelligence_result_v3.json`.

## Question

v2 found that forecast evidence makes answers worse: net -0.196, CI [-0.333, -0.058]. In v2, that evidence was a bare range.

v3 changes the framing, and only the framing. The forecast now states:
- the current value;
- the unit;
- the horizon;
- `is_fact=false`;
- a one-line reading that says it is a projection, not an observed result.

v3 then asks whether framed forecasts still make answers worse. The other capabilities are present in every prompt but are not ablated.

## Setup

- **Cohort:** 100 fresh synthetic cases, generated with seed 20261216. No customer, employee or HR data.
- **Scoring:** each case score is the mean of 3 independently judged pairs. Each pair has a full answer and an ablated answer (forecast slot removed).
- **Models:** the generator is gpt-4o-mini, the production default. The judge is gpt-5.5, blinded to which answer had the forecast, and judges both orders.
- **Spend:** 2,055 calls, about $15.09 at the preregistered conservative prices.
  - The run stopped at the cap.
  - The $0.09 over the cap comes from calls that were already in flight when the cap was reached. The preregistration allows this.
  - **The run is incomplete.** 94 of 100 cases were scored, so the preregistered `min_cases: 100` was not met.

## Result

**Instrument check: NOT MET.** The identical-input control is inconclusive, not `no_value`: net -0.011, CI [-0.114, 0.085]. Its lower bound falls just outside -0.10. Under the preregistration, no verdict is certified.

| Arm | Cases | Net preference | 95% CI | Verdict |
|---|---|---|---|---|
| predictive (framed forecast) | 94 | -0.064 | [-0.202, 0.078] | inconclusive |
| control (identical input) | 94 | -0.011 | [-0.114, 0.085] | inconclusive |

## Reading

- With the framing, forecast evidence is no longer measurably harmful. v2 measured a significant regression; in v3 the CI includes zero.
- Framed forecasts also show no benefit. The point estimate is still slightly negative, and the full answer won fewer cases than the ablated one (37 to 46).
- This is uncertified evidence. The run is incomplete and the control was not `no_value`. It does not show that the framing helps.

## Preregistered follow-up rule

The rule says:
- if framed forecasts are not `regresses`, propose the framing;
- if they still regress, propose keeping predictive evidence out of chat prompts.

Read literally, the rule points to proposing the framing. That reading rests on an uncertified, incomplete run, and no benefit was shown. Nexus therefore puts both options to the owner as a decision, with this evidence:

- **A. Adopt the framing.** Add the current value, unit, horizon and the projection reading to the router's predictive evidence. This removes the measured harm, but no gain was shown.
- **B. Keep forecast evidence out of chat prompts.** A per-org switch for this already exists. Re-measure later against real outcomes.

**Nexus recommends A.** The framing is a correctness improvement in its own right: it stops the model presenting forecasts as facts. Once A is in place, re-measure with real outcome lineage before any claim that forecasts improve answers.

## What this does and does not change

- No default, flag, prompt or policy changed. Production learning stays off.
- The `predictive` manifest entry records v3 and stays **BLOCKED**. This is model-judge evidence on synthetic cases, with no customer-outcome lineage.
- v1 and v2 are not edited.
