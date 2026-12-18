# Router-intelligence live ablation v2: result (2026-12-13)

Preregistration: `backend/app/ml/ablation/intelligence_prereg_v2.json` (`fb4c78cdd`, committed before any call; owner-approved $45 cap). Result: `backend/app/ml/ablation/intelligence_result_v2.json`.

Setup:
- 140 fresh synthetic cases; no customer, employee or HR data.
- Each case scored as the mean of 3 independently judged full/ablated pairs. Generator gpt-4o-mini (production default); judge gpt-5.5, blinded, both orders.
- The run completed within the cap: 5,721 calls, about $42.36 at the preregistered conservative prices.

**Instrument check: PASSED.** The identical-input control is `no_value`: net 0.010, CI [-0.067, 0.086], inside ±0.10. Under the preregistration, the verdicts below therefore stand.

| Intelligence | Cases | Net preference | 95% CI | Verdict |
|---|---|---|---|---|
| adaptive (verified past strategy outcomes) | 74 | 0.545 | [0.374, 0.694] | **contributes** |
| temporal (trend, seasonality) | 72 | 0.417 | [0.269, 0.560] | **contributes** |
| relational (linked records) | 74 | 0.252 | [0.090, 0.405] | **contributes** |
| contextual (connected systems, current vs target) | 79 | 0.207 | [0.038, 0.371] | **contributes** |
| causal (correlational drivers) | 75 | -0.004 | [-0.138, 0.120] | inconclusive |
| predictive (forecast range) | 75 | **-0.196** | [-0.333, -0.058] | **regresses** |
| sentiment | n/a | n/a | n/a | not measured (never runs on workspace surfaces) |

## Reading
- Four intelligences measurably improve answers when their evidence is present.
- Causal evidence (correlational, `causation_established: false`) neither helps nor hurts at this size.
- **Forecast evidence makes answers worse.** Transcripts suggest the model cites the forecast range as loose support ("suggesting significant opportunities") instead of giving concrete steps, and the judge penalizes forecasts treated as facts.
  - This is a hypothesis, not a measured cause.
  - The synthetic forecast fixture is a bare range without the current value or units, which may contribute.

## What this does and does not change
- No default, flag, prompt or policy changed. Production learning stays off. Every manifest entry stays **BLOCKED**: this is model-judge evidence on synthetic cases, with no customer-outcome lineage.
- Proposed follow-ups need owner direction before any runtime change:
  - Predictive: test a v3 arm with forecast evidence that includes its current value and an explicit "this is a forecast, not a fact" framing, versus none. Until then, consider keeping predictive evidence out of the prompt (it can already be turned off per org).
  - Causal: no action; re-measure when real causal estimates exist.
