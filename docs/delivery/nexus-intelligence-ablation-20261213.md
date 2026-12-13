# Router-intelligence live ablation: result (2026-12-13)

Preregistration: `backend/app/ml/ablation/intelligence_prereg.json` (`69b12d842`). Harness: `e0c99967f`. Result: `backend/app/ml/ablation/intelligence_result.json`.

Setup:
- Generator: gpt-4o-mini, the production default. Judge: gpt-5.5, blinded, both A/B orders.
- 120 synthetic cases; no customer, employee or HR data.
- The run completed within the cap: 1,590 calls, about $11.41 at the preregistered conservative prices. Actual billing is on the provider dashboard.

| Arm | Cases | Net preference | 95% CI | Preregistered verdict |
|---|---|---|---|---|
| adaptive | 59 | 0.593 | [0.390, 0.780] | contributes |
| relational | 74 | 0.338 | [0.135, 0.527] | contributes |
| contextual | 45 | 0.289 | [0.000, 0.556] | inconclusive |
| temporal | 72 | 0.153 | [-0.069, 0.375] | inconclusive |
| causal | 59 | 0.102 | [-0.119, 0.322] | inconclusive |
| predictive | 61 | 0.098 | [-0.115, 0.328] | inconclusive |
| control (identical input) | 120 | 0.067 | [-0.100, 0.217] | **inconclusive (expected no_value)** |
| sentiment | n/a | n/a | n/a | not measured: never runs on workspace surfaces |

## Reading
- **The instrument check failed under the preregistered rule.** The control should be `no_value`. It showed no bias (net 0.067, CI includes 0), but its CI is wider than ±0.10.
  - Cause: two generations from the identical prompt differ enough that the judge picks one in both orders 75% of the time.
  - Consequence: per the preregistration, **no verdict here is certified.**
- Exploratory reading, not certified:
  - adaptive's whole CI lies above the control's upper bound (0.39 > 0.22), a strong signal;
  - relational is positive, but its CI overlaps the control's;
  - contextual, temporal, causal and predictive cannot be told apart from noise at this sample size.
- Limits: the evidence is synthetic and fixture-shaped, and a model judge is not a customer outcome. Every manifest entry stays BLOCKED.

## Next (v2, a new preregistration; this one is not edited)
- Reduce generator variance:
  - several samples per arm, comparing majority preference; or
  - a fixed sample shared between the full and control arms, with the control comparing two generations of the full prompt against the ablated pair.
- Size the cohort so the control's CI fits inside ±0.10. At the observed variance that is roughly 4× the cases.
- Estimated cost at the same prices: about $45.

Spending more needs the owner's approval.
