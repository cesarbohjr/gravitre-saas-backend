# Nexus workflow model evidence: separate execution from simulation

NEXUS-LEARN-001 and NEXUS-DG-001 remain open. Master Plan authority: `5fb76af23e17aacc0c977765798195e9a0f9bc0e`. Audit base: `a92dc16f0030d07b0d37b70dc5980715faeb3cff`.

The shared workflow feature reader serves anomaly, duration and success training; Predictive Operations uses it to select observed runs for inference. It previously read all run types under the 500-row cap, even though `workflow_runs.run_type` explicitly distinguishes `execute`, `digital_twin` and `dry_run`. A matched offline replay drove both the trainer input and predictive path with simulated runs while displacing genuine executions.

The candidate filters to canonical `execute` rows before the limit and rechecks org, identity and run type before step lookup. Existing thresholds, operational success labels, consent gates, run history and simulation functions are unchanged. Execution status is not proof of a business outcome, and this guard does not qualify operational features for Decision Genome. The new tests exercise the actual PostgREST request via a simulated HTTP transport, the trainer's minimum-data gate, and the Predictive Operations inference boundary. No provider was called or model trained.

Prior artifact lineage is not certified: the change does not prove which already-stored training runs or models included simulations, fix those artifacts, or authorize retraining or promotion. Next audit the provenance of any serving artifact built with the previous collector, as well as independent process-mining optimization and execution KPI readers. Do not relabel simulations or erase historic records.
