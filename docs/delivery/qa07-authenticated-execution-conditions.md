# QA07 authenticated execution conditions

Inspected prerequisite: PR #611 head `752c35af6322d26694dc93e3fc66aa6eac63eafb`.
[QA07 run 46200446971](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46200446971)
was a successful **pull_request** run. Dispatch job `141151205283` logged three
selected sources. Registered routes, broker recovery and conversational product
tests ran successfully. Authenticated browser jobs were skipped before steps ran.
This is source-trigger routing, not evidence of missing credentials at runtime.

| Source | Retained execution conditions | Environment after correction |
| --- | --- | --- |
| navigation-e2e | Manual dispatch only | acceptance |
| authenticated-click-audit | Manual, nightly 07:00 UTC, path-filtered main push | production |
| release1-authenticated-smoke | Manual or path-filtered main push | production (retained) |
| release1-authenticated-network-audit | Manual or path-filtered main push | production (retained) |
| release1-deployed-browser-credentials | Manual or path-filtered main push | production (retained) |

None of these sources subscribes to pull requests. Same-repository and fork PR
event replay confirms only the three offline sources are selected when QA07
changes. Enabling credential-bearing PR execution would be the wrong repair.
Environment declarations do not prove that GitHub reviewer/branch restrictions
are configured; their effective configuration has not been certified here.

## Confirmed defects and bounded correction

Executing the old click bootstrap step with empty Supabase variables returned 0
and `Missing Supabase secrets — skipping live crawl`. That could yield a successful
selected source without any browser execution. It now exits nonzero before
bootstrap. Strict shell error handling also prevents a failed bootstrap from
being hidden by later output commands. The job now declares the production
environment, read-only repository permissions and nonpersistent checkout credentials.

The old navigation preparation used generic SUPABASE secrets and silently fell
back to placeholder credentials with fixture seeding disabled. The app crawler
explicitly skips against those placeholders. The replacement requires all four
E2E_SUPABASE secrets and the existing E2E_SUPABASE_ALLOWED_URL variable, both URLs
exactly matching the established dedicated acceptance project. Rejected or
multiline configuration exports nothing. There is no generic-secret fallback.
Only URL and anon key are exported with NEXT_PUBLIC prefixes. Existing fixture
creation, per-user organization selection and application authorization stay intact;
no tenant IDs, auth bypass or production fixture writes are introduced.

Source contracts, staged candidate and installed QA07 are changed together.
Trigger contracts and all twelve installed lanes remain unchanged. Regression
tests execute the credential gates and replay PR routing; they run in the existing
QA12 `test_*workflow*.py` discovery command.

## Validation and limits

- Local: `python -m unittest discover -s scripts/tests -p 'test_*workflow*.py'`
  — 29 tests passed, including negative configuration subcases.
- Local: `python scripts/build-canonical-workflows.py --check` — passed;
  94 source contracts, 123 jobs, 12 lanes.
- Authenticated browser execution on the corrected commit: **NOT RUN**.
  Hosted CI must verify this exact correction. An authorized manual navigation
  run then requires the acceptance environment configuration and credentials.
- Production click audit mutates the existing smoke account password and crawls
  the deployed app; no such dispatch was performed during this inspection.
- No merge, deployment, environment configuration change, credential readback,
  tenant mutation or finding closure is claimed. Opus acceptance remains separate.
