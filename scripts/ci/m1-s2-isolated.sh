#!/usr/bin/env bash
# Dedicated GitHub-hosted S2 case P signed-in read-only checkpoint. No use of managed project credentials.
set -euo pipefail
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/qualification/m1-registered-evidence-20261213
test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
work=$PWD
candidate="$work/candidate"
bootstrap="$work/bootstrap"
fixture="$work/fixture"
test "$(git -C "$candidate" rev-parse HEAD)" = "${M1_CANDIDATE:?}"
test "$(git -C "$candidate" rev-parse HEAD^{tree})" = "${M1_TREE:?}"
test "$(git -C "$fixture" rev-parse HEAD)" = "${S2_FIXTURE:?}"
test "$(git -C "$fixture" rev-parse HEAD:docs/delivery/m1-scenario-s2/fixture)" = 0ab00e85a3abe596865c048dcb04236a0232cc90
boot_sha=$(git -C "$bootstrap" rev-parse HEAD)
test "$boot_sha" = "${S2_BOOTSTRAP:?}"
# This immutable pin is a verified historical development head, not the current branch.
git -C "$bootstrap" switch --quiet -c development
boot_ref=$(git -C "$bootstrap" symbolic-ref HEAD)
test "$boot_ref" = refs/heads/development
# The runtime and fixture are pinned separately from the trusted base bootstrap.
# Require one reviewed append-only suffix; never accept a modified base migration.
test "$(git -C "$candidate" rev-parse HEAD:supabase/migrations)" = f9caa5707aa99529bac165096115fcba10e257a0
test "$(git -C "$bootstrap" rev-parse HEAD:supabase/migrations)" = ee0861906ef72bcb18fc48554295400c91f7511d

scratch=$(mktemp -d /tmp/m1-signed-in.XXXXXX)
state="$scratch/bootstrap-state"
service=m1fixture
chain=M1FIXTURE
stack=
proxy_pid=
out="$work/m1-s2-evidence"
test ! -e "$out"
mkdir "$out"
phase=bootstrap
cleanup() {
    local rc=$?
    if [[ ! -s "$out/result.json" ]]; then
        printf '{"checkout":"%s","tree":"%s","phase":"%s","runner_exit":%d,"paired_mechanics_pass":false,"m1_certified":false}\n' \
            "$M1_CANDIDATE" "$M1_TREE" "$phase" "$rc" >"$out/result.json"
    fi
    if [[ -n "$proxy_pid" ]]; then kill "$proxy_pid" 2>/dev/null || true; wait "$proxy_pid" 2>/dev/null || true; fi
    if id "$service" >/dev/null 2>&1; then sudo pkill -u "$service" >/dev/null 2>&1 || true; fi
    if [[ -n "$stack" && -x "$stack/bin/supabase" ]]; then
        "$stack/bin/supabase" stop --no-backup --workdir "$stack/stack" >/dev/null 2>&1 || true
    fi
    sudo rm -rf -- "$scratch"
}
trap cleanup EXIT
chmod 755 "$scratch"
# These values are the actual checked-out development branch and commit, not
# the signed-in candidate. The original bootstrap guard remains unchanged.
(cd "$bootstrap" && GITHUB_REF="$boot_ref" GITHUB_SHA="$boot_sha" MSP_BOOTSTRAP_ONLY=1 \
    MSP_BOOTSTRAP_STATE="$state" bash scripts/ci/qualify-msp-first-client.sh)
handoff_stack=$(cat "$state")
[[ "$handoff_stack" =~ ^/tmp/msp-qualification\.[[:alnum:]]+$ ]]
stack="$handoff_stack"
test -f "$stack/config/local.json"
python scripts/ci/m1-isolated-evidence.py check-local "$stack/config/local.json"

phase=extend_disposable_schema
install -d "$scratch/schema"
git -C "$candidate" archive HEAD supabase/migrations | tar xf - -C "$scratch/schema"
python - "$scratch/schema/supabase/migrations" "$stack/stack/supabase/migrations" <<'PY_SCHEMA'
from pathlib import Path
import shutil
import sys
candidate, local = map(Path, sys.argv[1:])
old = {p.name: p for p in local.glob("*.sql")}
new = {p.name: p for p in candidate.glob("*.sql")}
additions = {
    "20261212110000_objective_actioned_observed_recommendation.sql",
    "20261213130000_workflow_steps_service_role_writes.sql",
    "20261214040000_write_receipt_verified_create_record.sql",
    "20261214140000_objective_continuation_unique_active.sql",
}
if (set(new) - set(old) != additions or set(old) - set(new)
        or any(new[key].read_bytes() != file.read_bytes() for key, file in old.items())
        or min(additions) <= max(old)):
    raise SystemExit("Unexpected disposable migration suffix")
for key in sorted(additions):
    shutil.copyfile(new[key], local / key)
PY_SCHEMA
(cd "$stack/stack" && "$stack/bin/supabase" migration up --local) >"$scratch/private-migrations.log" 2>&1 || {
    echo 'STOP: exact S2 disposable migration suffix failed'; exit 2; }
docker exec -e PGOPTIONS=-cdefault_transaction_read_only=on supabase_db_stack \
    psql -XqAtw -h /var/run/postgresql -U postgres -d postgres -v ON_ERROR_STOP=1 \
    -c 'SELECT version FROM supabase_migrations.schema_migrations ORDER BY version COLLATE "C"' \
    >"$scratch/migration-versions"
python - "$scratch/schema/supabase/migrations" "$scratch/migration-versions" <<'PY_LEDGER'
from pathlib import Path
import sys
root, journal = map(Path, sys.argv[1:])
expected = sorted(f.name.split("_", 1)[0] for f in root.glob("*.sql"))
actual = journal.read_text().splitlines()
if expected != actual or len(expected) != len(set(expected)):
    raise SystemExit("Exact S2 disposable migration ledger mismatch")
print(f"Disposable S2 migration ledger verified: {len(actual)}")
PY_LEDGER


phase=registered_scope_preflight
# Read only system metadata from the verified disposable database. No tenant
# rows, schema writes, external providers, or managed environments.
docker exec -i -e PGOPTIONS=-cdefault_transaction_read_only=on supabase_db_stack \
  psql -XqAtw -h /var/run/postgresql -U postgres -d postgres -v ON_ERROR_STOP=1 \
  >"$scratch/core-nexus-scope.json" <<'SQL_SCOPE'
SELECT jsonb_build_object(
  'connector_environment_checks', COALESCE((
    SELECT jsonb_agg(pg_get_constraintdef(c.oid) ORDER BY c.conname)
    FROM pg_constraint c
    WHERE c.conrelid = 'public.connectors'::regclass
      AND c.contype = 'c' AND pg_get_constraintdef(c.oid) ILIKE '%environment%'
  ), '[]'::jsonb),
  'attestor_role_exists', EXISTS(SELECT 1 FROM pg_roles WHERE rolname = 'gravitre_model_attestor'),
  'attestor_role_can_login', COALESCE((SELECT rolcanlogin FROM pg_roles WHERE rolname = 'gravitre_model_attestor'), false),
  'attestor_rpc_signatures', (SELECT count(*) FROM pg_proc p
    JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public' AND p.proname = 'attest_nexus_moderated_model_call'),
  'receipt_lookup_signatures', (SELECT count(*) FROM pg_proc p
    JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public' AND p.proname = 'observed_recommendation_for_receipt')
);
SQL_SCOPE
python - "$scratch/core-nexus-scope.json" "$out/result.json" "$M1_CANDIDATE" "$M1_TREE" <<'PY_SCOPE'
import json
import sys
from pathlib import Path
source, out, commit, tree = sys.argv[1:]
report = json.loads(Path(source).read_text())
assert set(report) == {"connector_environment_checks", "attestor_role_exists",
    "attestor_role_can_login", "attestor_rpc_signatures", "receipt_lookup_signatures"}
constraints = report["connector_environment_checks"]
assert isinstance(constraints, list) and all(isinstance(x, str) for x in constraints)
report.update(checkout=commit, tree=tree, scope="read_only_disposable_database_metadata",
              signed_in_journey_run=False, m1_certified=False)
Path(out).write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
print("Core/Nexus schema preflight recorded; the signed-in journey was not executed.")
PY_SCOPE
