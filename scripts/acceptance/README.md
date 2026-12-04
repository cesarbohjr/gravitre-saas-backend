# Independent engineering acceptance

Run from a trusted Core checkout containing this runner. Fetch the target commit into the local Git object store first. Docker Engine is required (Linux amd64 containers); no production credentials or paid-provider keys are required.

```bash
bash scripts/acceptance/run.sh core FULL_CORE_SHA ./evidence/core-run
bash scripts/acceptance/run.sh voice FULL_VOICE_SHA ./evidence/voice-run
bash scripts/acceptance/run.sh nexus FULL_NEXUS_SHA ./evidence/nexus-run
bash scripts/acceptance/run.sh integrated FULL_COMMON_SHA ./evidence/common-run
```

Replace each SHA with the full 40-character commit. Use fresh output directories. The image build needs package-network access. The test container uses no external network, no host credential injection and no production mounts. PostgreSQL and Redis run on loopback inside the disposable container. This is intentionally an offline acceptance slice, not a substitute for full hosted CI, dependency-security scanning or physical/live provider acceptance. The runner records the source SHA, runner hashes, image ID, resolved Python versions, logs and JUnit results. Missing tests or skipped cases fail the targeted gate. The image pins its Python base by digest and installs exact, SHA-256-verified Python distributions from the reviewed runner checkout. The lock includes CPU-only Torch and the source archive for docopt, built with the locked setuptools version. The runner rejects source commits with different backend dependency inputs. To refresh the lock, resolve both requirements files for CPython 3.12 on Linux amd64, select and hash each distribution, verify a clean install with pip check, and update the two input hashes. Debian packages still come from the configured repository, so fresh builds can differ.

Core covers the canonical compiler, event routing, 14 joined lineage cases and five real PG/Redis recovery cases. Voice covers six synthetic pipeline cases and governed side-effect regressions. Nexus covers six versioned learning PostgreSQL cases and provenance tests. Target branches must contain the named tests; missing paths fail instead of being silently skipped. Do not mark a track accepted solely from runner setup or a successful image build.

The integrated suite runs Core, Voice and Nexus in that order in one network-disabled container built from the selected commit. On the common preview branch, QA12 runs this suite and uploads its report, image ID, runner hashes and test evidence. This hosted runner has the same offline scope as the local command.
