# Independent engineering acceptance

Run from a trusted Core checkout containing this runner. Fetch the target commit into the local Git object store first. Docker Engine is required (Linux containers); no production credentials or paid-provider keys are required.

```bash
bash scripts/acceptance/run.sh core FULL_CORE_SHA ./evidence/core-run
bash scripts/acceptance/run.sh voice FULL_VOICE_SHA ./evidence/voice-run
bash scripts/acceptance/run.sh nexus FULL_NEXUS_SHA ./evidence/nexus-run
```

Replace each SHA with the full 40-character commit. Use fresh output directories. The image build needs package-network access. The test container uses no external network, no host credential injection and no production mounts. PostgreSQL and Redis run on loopback inside the disposable container. This is intentionally an offline acceptance slice, not a substitute for full hosted CI, dependency-security scanning or physical/live provider acceptance. The runner records the source SHA, runner hashes, image ID, resolved Python versions, logs and JUnit results. Missing tests or skipped cases fail the targeted gate. The image uses a versioned base tag and repository requirement ranges, not yet a digest-pinned dependency lock; capture the image ID and dependency manifest for repeatability, then reuse an independently verified image for identical dependencies. Do not claim bit-for-bit reproducibility across fresh builds.

Core covers the canonical compiler, event routing, 14 joined lineage cases and five real PG/Redis recovery cases. Voice covers six synthetic pipeline cases and governed side-effect regressions. Nexus covers six versioned learning PostgreSQL cases and provenance tests. Target branches must contain the named tests; missing paths fail instead of being silently skipped. Do not mark a track accepted solely from runner setup or a successful image build.
