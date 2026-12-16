#!/usr/bin/env bash
# Dedicated GitHub-hosted M1 runner. No use of managed project credentials.
set -euo pipefail
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/qualification/m1-registered-evidence-20261213
test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
work=$PWD
candidate="$work/candidate"
bootstrap="$work/bootstrap"
scenario="${M1_SCENARIO:?}"
case "$scenario" in clean|restart_reinstall) ;; *) exit 2 ;; esac
test "$(git -C "$candidate" rev-parse HEAD)" = "${M1_CANDIDATE:?}"
test "$(git -C "$candidate" rev-parse HEAD^{tree})" = "${M1_TREE:?}"
boot_sha=$(git -C "$bootstrap" rev-parse HEAD)
test "$boot_sha" = bcddf2657195fb84cfb9c113b1d7c4415d1c2c0e
git -C "$bootstrap" switch --quiet -c development
boot_ref=$(git -C "$bootstrap" symbolic-ref HEAD)
test "$boot_ref" = refs/heads/development
test "$(git -C "$bootstrap" rev-parse HEAD:supabase/migrations)" = ee0861906ef72bcb18fc48554295400c91f7511d
test "$(git -C "$candidate" rev-parse HEAD:supabase/migrations)" = 87c03ff4903a1ef0320db06f383e0946608c321d

scratch=$(mktemp -d /tmp/m1-signed-in.XXXXXX)
state="$scratch/bootstrap-state"
service=m1fixture
chain=M1FIXTURE
stack=
cleanup() {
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
    "20261215031000_nexus_exact_scope_state_reader.sql",
    "20261215182000_nexus_policy_default_receipt_lineage.sql",
}
if (set(new) - set(old) != additions or set(old) - set(new)
        or any(new[key].read_bytes() != file.read_bytes() for key, file in old.items())
        or min(additions) <= max(old)):
    raise SystemExit("Unexpected disposable migration suffix")
for key in sorted(additions):
    shutil.copyfile(new[key], local / key)
PY_SCHEMA
(cd "$stack/stack" && "$stack/bin/supabase" migration up --local) >"$scratch/private-migrations.log" 2>&1 || {
    echo 'STOP: exact S1 disposable migration suffix failed'; exit 2; }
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
    raise SystemExit("Exact S1 disposable migration ledger mismatch")
print(f"Disposable S1 migration ledger verified: {len(actual)}")
PY_LEDGER

echo 'Installing candidate backend requirements before isolation'
install -d "$scratch/src"
git -C "$candidate" archive HEAD backend docs/delivery/integration-m1-objective-journey |
    tar xf - -C "$scratch/src"
python -m venv --copies "$scratch/venv"
"$scratch/venv/bin/pip" install -q --no-cache-dir -r "$scratch/src/backend/requirements.txt" \
    'psycopg[binary]==3.2.9'
sudo useradd --system --no-create-home --shell /usr/sbin/nologin "$service"
uid=$(id -u "$service")
sudo install -d -m 700 -o "$service" "$scratch/home"
sudo install -m 600 -o "$service" "$stack/config/local.json" "$scratch/home/config.json"

# Allow only the two local Supabase ports and the pinned candidate API/fixture
# sockets. The conntrack exceptions mirror the existing MSP Docker isolation.
for fw in iptables ip6tables; do
    sudo "$fw" -N "$chain"
    sudo "$fw" -I OUTPUT 1 -m owner --uid-owner "$uid" -j "$chain"
done
for port in 54321 54322 55431 55432; do
    sudo iptables -A "$chain" -o lo -d 127.0.0.1/32 -p tcp --dport "$port" -j ACCEPT
    sudo iptables -A "$chain" -o lo -s 127.0.0.1/32 -p tcp --sport "$port" \
        -m conntrack --ctstate ESTABLISHED -j ACCEPT
done
for port in 54321 54322; do
    sudo iptables -A "$chain" -p tcp -m conntrack --ctorigdst 127.0.0.1 --ctorigdstport "$port" -j ACCEPT
done
for fw in iptables ip6tables; do sudo "$fw" -A "$chain" -j REJECT; done

# The disposable migration ledger initializes publishers, not the application
# catalog. Install only the canonical top-level SLA Rescue Play before sign-in.
# This does not create a tenant installation or approve/execute any workflow.
install -m 644 "$work/scripts/ci/m1-isolated-evidence.py" "$scratch/reducer.py"
if ! sudo -u "$service" env -i PATH=/usr/bin:/bin HOME="$scratch/home" \
    "$scratch/venv/bin/python" -I "$scratch/reducer.py" seed-sla \
    "$scratch/home/config.json" "$scratch/src/backend" >"$scratch/private-seed.log" 2>&1; then
    echo 'STOP: canonical SLA Rescue catalog seed failed on the disposable database'
    exit 2
fi

# Require the candidate driver to support the pinned socket contract before
# running it. Older drivers bind an unapproved random service port.
driver="$scratch/src/docs/delivery/integration-m1-objective-journey/journey_m1b.py"
grep -q 'os.environ.get("JOURNEY_API_PORT"' "$driver" || {
    echo 'STOP: candidate driver does not support the pinned M1 API port'; exit 2; }
case_env=()
if [[ "$scenario" == restart_reinstall ]]; then
    case_env+=(INTERRUPT_CASE=kill REINSTALL_CASE=1)
fi
status=0
(cd "$scratch/src/backend" && sudo -u "$service" env -i \
    PATH="$scratch/venv/bin:/usr/bin:/bin" HOME="$scratch/home" \
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$scratch/src/backend" \
    MSP_LOCAL_CONFIG="$scratch/home/config.json" JOURNEY_CONNECTORS=on \
    JOURNEY_API_PORT=55431 JOURNEY_NANGO_PORT=55432 \
    JOURNEY_LOG="$scratch/home/journey.json" JOURNEY_READBACK="$scratch/home/readback.json" \
    "${case_env[@]}" "$scratch/venv/bin/python" "$driver") >"$scratch/private-run.log" 2>&1 || status=$?

sudo chgrp "$service" "$scratch/private-run.log"
chmod 640 "$scratch/private-run.log"
denied=0
for fw in iptables ip6tables; do
    count=$(sudo "$fw" -L "$chain" -vxn | awk '$3=="REJECT" {n++; packets+=$1} END {if(n!=1)exit 2; print packets+0}')
    denied=$((denied + count))
done
mkdir -p "$work/m1-signed-in-evidence"
# Raw output and readback can contain disposable auth tokens or tenant data.
# Copy nothing except the explicit aggregate summary produced by this reducer.
sudo -u "$service" env -i PATH=/usr/bin:/bin "$scratch/venv/bin/python" -I "$scratch/reducer.py" summary \
    "$scratch/home" "$scenario" "$M1_CANDIDATE" "$M1_TREE" "$status" "$denied" "$scratch/private-run.log" \
    >"$work/m1-signed-in-evidence/result.json"
cat "$work/m1-signed-in-evidence/result.json"
python -c 'import json,sys; sys.exit(not json.load(open(sys.argv[1]))["scenario_pass"])' \
    "$work/m1-signed-in-evidence/result.json"
