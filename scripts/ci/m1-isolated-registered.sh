#!/usr/bin/env bash
# Dedicated GitHub-hosted M1 runner. No use of managed project credentials.
set -euo pipefail
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/development
test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
work=$PWD
# Candidate, bootstrap and harness are one clean, immutable development checkout.
candidate="$work"
bootstrap="$work"
scenario="${M1_SCENARIO:?}"
case "$scenario" in clean|restart_reinstall) ;; *) exit 2 ;; esac
test "$(git -C "$candidate" rev-parse HEAD)" = "${M1_CANDIDATE:?}"
test "$(git -C "$candidate" rev-parse HEAD^{tree})" = "${M1_TREE:?}"
boot_sha=$(git -C "$bootstrap" rev-parse HEAD)
test "$boot_sha" = "$M1_CANDIDATE"
test "$(git -C "$bootstrap" rev-parse HEAD^{tree})" = "$M1_TREE"
test "$M1_CANDIDATE" = "$GITHUB_SHA"
test "$M1_TREE" = "$(git rev-parse HEAD^{tree})"
git diff --quiet HEAD --
migration_tree=$(git rev-parse HEAD:supabase/migrations)
out="$work/m1-signed-in-evidence"
mkdir "$out"
test "$(git -C "$bootstrap" rev-parse HEAD:supabase/migrations)" = "$migration_tree"
test "$(git -C "$candidate" rev-parse HEAD:supabase/migrations)" = "$migration_tree"

scratch=$(mktemp -d /tmp/m1-signed-in.XXXXXX)
state="$scratch/bootstrap-state"
service=m1fixture
chain=M1FIXTURE
stack=
phase=bootstrap
cleanup() {
    local rc=$?
    if [[ ! -s "$out/result.json" ]]; then
        printf '{"candidate":"%s","tree":"%s","scenario":"%s","phase":"%s","exit_code":%s,"scenario_pass":false,"m1_certified":false}\n' \
          "$M1_CANDIDATE" "$M1_TREE" "$scenario" "$phase" "$rc" >"$out/result.json"
    fi
    if id "$service" >/dev/null 2>&1; then sudo pkill -u "$service" >/dev/null 2>&1 || true; fi
    if [[ -n "$stack" && -x "$stack/bin/supabase" ]]; then
        "$stack/bin/supabase" stop --no-backup --workdir "$stack/stack" >/dev/null 2>&1 || true
    fi
    sudo rm -rf -- "$scratch"
}
trap cleanup EXIT
chmod 755 "$scratch"
# Registered source gate verifies the exact product and tree on the real runner ref.
(cd "$bootstrap" && MSP_QUALIFICATION_CANDIDATE="$M1_CANDIDATE" MSP_QUALIFICATION_TREE="$M1_TREE" MSP_BOOTSTRAP_ONLY=1 \
    MSP_BOOTSTRAP_STATE="$state" bash scripts/ci/qualify-msp-first-client.sh)
handoff_stack=$(cat "$state")
[[ "$handoff_stack" =~ ^/tmp/msp-qualification\.[[:alnum:]]+$ ]]
stack="$handoff_stack"
test -f "$stack/config/local.json"
python scripts/ci/m1-isolated-evidence.py check-local "$stack/config/local.json"

phase=verify_disposable_schema
install -d "$scratch/schema"
git -C "$candidate" archive HEAD supabase/migrations | tar xf - -C "$scratch/schema"
python - "$scratch/schema/supabase/migrations" "$stack/stack/supabase/migrations" <<'PY_SCHEMA'
from pathlib import Path
import sys
candidate, local = map(Path, sys.argv[1:])
expected = {p.name: p.read_bytes() for p in candidate.glob("*.sql")}
actual = {p.name: p.read_bytes() for p in local.glob("*.sql")}
if not expected or actual != expected:
    raise SystemExit("Exact S1 disposable migration inventory or bytes mismatch")
PY_SCHEMA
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
# A manifest is only published after the disposable database inventory is verified.
git ls-tree HEAD -- supabase/migrations >"$out/migration-tree.txt"
git ls-tree HEAD -- supabase/migrations/ | grep -E '\.sql$' >"$out/migration-inventory.txt"
# Observe the actual migrated, local disposable DB before any journey runs.
python "$work/scripts/ci/m1-isolated-evidence.py" stack-identity "$stack/config/local.json" \
    "$M1_CANDIDATE" "$M1_TREE" "m1-signed-in-$scenario" >"$scratch/stack-identity-start.json"
inventory_sha=$(sha256sum "$out/migration-inventory.txt" | cut -d" " -f1)

phase=install_requirements
echo 'Installing candidate backend requirements before isolation'
install -d "$scratch/src"
git -C "$candidate" archive HEAD backend docs/delivery/integration-m1-objective-journey |
    tar xf - -C "$scratch/src"
python -m venv --copies "$scratch/venv"
"$scratch/venv/bin/pip" install -q --no-cache-dir -r "$scratch/src/backend/requirements.txt" \
    'psycopg[binary]==3.2.9'
# Install test-only tooling separately so it cannot affect the registered driver.
if [[ "$scenario" == clean ]]; then
    python -m venv --copies "$scratch/sdk-venv"
    "$scratch/sdk-venv/bin/pip" install -q --no-cache-dir --no-compile -r "$scratch/src/backend/requirements-dev.txt"
    "$scratch/sdk-venv/bin/pip" check
fi
sudo useradd --system --no-create-home --shell /usr/sbin/nologin "$service"
uid=$(id -u "$service")
sudo install -d -m 700 -o "$service" "$scratch/home"
sudo install -m 600 -o "$service" "$stack/config/local.json" "$scratch/home/config.json"

# Allow only the two local Supabase ports and the pinned candidate API/fixture
# sockets. The conntrack exceptions mirror the existing MSP Docker isolation.
phase=egress_isolation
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

denied_count() {
    local fw count total=0
    for fw in iptables ip6tables; do
        count=$(sudo "$fw" -L "$chain" -vxn | awk '$3=="REJECT" {n++; packets+=$1} END {if(n!=1)exit 2; print packets+0}')
        total=$((total + count))
    done
    printf '%s\n' "$total"
}
# Same firewall canary as the S2 qualification. Verify the reserved TEST-NET
# connection is denied and counted before the scenario or seeds run.
before=$(denied_count)
sudo -u "$service" env -i PATH=/usr/bin:/bin HOME="$scratch/home" \
    "$scratch/venv/bin/python" -c 'import errno,socket,sys
try: socket.create_connection(("192.0.2.1",443),2)
except OSError as exc: sys.exit(0 if exc.errno in {errno.ECONNREFUSED, errno.EPERM, errno.EACCES, errno.EHOSTUNREACH} else 2)
sys.exit(2)'
baseline=$(denied_count)
test "$baseline" -gt "$before"

# The disposable migration ledger initializes publishers, not the application
# catalog. Install only the canonical top-level SLA Rescue Play before sign-in.
# This does not create a tenant installation or approve/execute any workflow.
phase=seed_sla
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
# Capture only the clean registered journey; restart/reinstall stays untouched.
# The observer is supplied on the test interpreter path, never product source.
if [[ "$scenario" == clean ]]; then
    install -d -m 755 "$scratch/spine-hook"
    install -m 644 "$work/scripts/ci/m1-unattended/spine_trace.py" "$scratch/spine-hook/sitecustomize.py"
    sudo install -d -m 700 -o "$service" "$scratch/home/spine"
    case_env+=(PYTHONPATH="$scratch/spine-hook:$scratch/src/backend"
        M1_SPINE_BACKEND="$scratch/src/backend" M1_SPINE_TRACE_DIR="$scratch/home/spine")
fi
if [[ "$scenario" == restart_reinstall ]]; then
    case_env+=(INTERRUPT_CASE=kill REINSTALL_CASE=1)
fi
phase=run_driver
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
end=$(denied_count)
test "$end" -ge "$baseline"
denied=$((end - baseline))
# Bind the completed journey to the same actual local DB container and cluster.
python "$work/scripts/ci/m1-isolated-evidence.py" stack-identity "$stack/config/local.json" \
    "$M1_CANDIDATE" "$M1_TREE" "m1-signed-in-$scenario" >"$scratch/stack-identity-end.json"
cmp -s "$scratch/stack-identity-start.json" "$scratch/stack-identity-end.json"
install -m 644 "$scratch/stack-identity-start.json" "$out/stack-proof-start.json"
install -m 644 "$scratch/stack-identity-end.json" "$out/stack-proof.json"
phase=reduce_evidence
# Raw output and readback can contain disposable auth tokens or tenant data.
# Copy nothing except the explicit aggregate summary produced by this reducer.
sudo -u "$service" env -i PATH=/usr/bin:/bin "$scratch/venv/bin/python" -I "$scratch/reducer.py" summary \
    "$scratch/home" "$scenario" "$M1_CANDIDATE" "$M1_TREE" "$status" "$denied" "$scratch/private-run.log" "$migration_tree" "$inventory_sha" \
    >"$out/result.json"
if [[ "$scenario" == clean ]]; then
    sudo -u "$service" env -i PATH=/usr/bin:/bin "$scratch/venv/bin/python" -I \
        "$scratch/spine-hook/sitecustomize.py" s1-clean "$scratch/home/readback.json" \
        "$scratch/home/spine" "$M1_CANDIDATE" "$M1_TREE" >"$out/spine-proof.json"
fi
cat "$work/m1-signed-in-evidence/result.json"
python -c 'import json,sys; sys.exit(not json.load(open(sys.argv[1]))["scenario_pass"])' \
    "$work/m1-signed-in-evidence/result.json"

# Independent disposable PostgreSQL fixtures, once per registered comparison.
# Keep the original scenario result, stack evidence and oracle unchanged.
if [[ "$scenario" == clean ]]; then
    phase=connector_definition_controls
    test "$(git rev-parse HEAD)" = "$M1_CANDIDATE"
    test "$(git rev-parse HEAD^{tree})" = "$M1_TREE"
    git diff --quiet HEAD -- backend supabase/migrations
    (
        cd "$candidate/backend"
        sudo unshare --net -- bash -c '
            set -euo pipefail
            ip link set lo up
            exec runuser -u "$1" -- env -i HOME="$2" PATH="$3" PYTHONPATH=. APP_ENV=test \
              SUPABASE_URL=http://127.0.0.1:54321 SUPABASE_ANON_KEY=fixture-anon \
              SUPABASE_SERVICE_ROLE_KEY=fixture-service SUPABASE_JWT_SECRET=fixture-jwt OPENAI_API_KEY=fixture-disabled \
              "$2/sdk-venv/bin/python" -m pytest -q --tb=no --junitxml="$2/sdk.xml" \
              tests/db/test_sdk_sla_rescue_pg.py tests/db/test_sdk_definition_plan_and_gate_pg.py \
              "tests/db/test_installed_sla_rescue_pg.py::test_installed_sla_rescue[signed_trigger]"
        ' -- "$USER" "$scratch" "$scratch/sdk-venv/bin:/usr/bin:/bin"
    )
    # Publish only the allowlisted case names, outcomes and source/run identity.
    python "$work/scripts/ci/m1-unattended/connector_evidence.py" "$scratch/sdk.xml" >"$out/connector-cases.json"
fi
