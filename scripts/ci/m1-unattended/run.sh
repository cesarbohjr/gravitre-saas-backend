#!/usr/bin/env bash
# Dedicated GitHub-hosted S2 case P signed-in read-only checkpoint. No use of managed project credentials.
set -euo pipefail
out="$PWD/m1-s2-evidence"
test ! -e "$out"
mkdir "$out"
phase=runner_identity
record_early_failure() {
    local rc=$?
    if [[ ! -s "$out/result.json" ]]; then
        printf '{"phase":"%s","runner_exit":%d,"m1_certified":false}\n' "$phase" "$rc" >"$out/result.json"
    fi
}
trap record_early_failure EXIT
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/development
test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
arm="${UNATTENDED_ARM:?}"
[[ "$arm" == approve || "$arm" == crash || "$arm" == reject || "$arm" == update-approve || "$arm" == update-recover || "$arm" == update-dated ]]
case_id=P
p_arm="$arm"
n_control=0
n_dated=0
if [[ "$arm" == update-dated ]]; then n_dated=1; fi
if [[ "$arm" == update-approve || "$arm" == update-recover || "$arm" == update-dated ]]; then
    case_id=N
    p_arm=
    n_control=1
fi
work=$PWD
candidate="$work/candidate"
bootstrap="$work/bootstrap"
fixture="$work/fixture"
phase=product_identity
test "$(git -C "$candidate" rev-parse HEAD)" = "${M1_CANDIDATE:?}"
test "$(git -C "$candidate" rev-parse HEAD^{tree})" = "${M1_TREE:?}"
phase=carrier_static_preflight
python "$work/scripts/ci/m1-targeted-crm/check_s2_candidate.py" "$candidate" \
    --commit "$M1_CANDIDATE" --tree "$M1_TREE" --out "$out/preflight.json" || {
        cp "$out/preflight.json" "$out/result.json" 2>/dev/null || true
        exit 1
    }
phase=fixture_identity
test "$(git -C "$fixture" rev-parse HEAD)" = "${S2_FIXTURE:?}"
test "$(git -C "$fixture" rev-parse HEAD:docs/delivery/m1-scenario-s2/fixture)" = 0ab00e85a3abe596865c048dcb04236a0232cc90
phase=bootstrap_identity
boot_sha=$(git -C "$bootstrap" rev-parse HEAD)
test "$boot_sha" = "${S2_BOOTSTRAP:?}"
# The reviewed candidate bootstrap performs complete byte-identical replay, including
# historical prerequisite boundaries. It must use the same candidate and migration tree.
phase=migration_identity
test "$S2_BOOTSTRAP" = "$M1_CANDIDATE"
test "$(git -C "$bootstrap" rev-parse HEAD^{tree})" = "$M1_TREE"
migration_tree=$(git rev-parse HEAD:supabase/migrations)
test "$M1_CANDIDATE" = "$GITHUB_SHA"
test "$M1_TREE" = "$(git rev-parse HEAD^{tree})"
test "$(git -C "$candidate" rev-parse HEAD:supabase/migrations)" = "$migration_tree"
test "$(git -C "$bootstrap" rev-parse HEAD:supabase/migrations)" = "$migration_tree"

scratch=$(mktemp -d /tmp/m1-signed-in.XXXXXX)
state="$scratch/bootstrap-state"
service=m1fixture
chain=M1FIXTURE
stack=
proxy_pid=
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
# Registered source gate verifies exact candidate and tree without simulated refs.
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
if actual != expected:
    raise SystemExit("Disposable schema migration inventory or bytes differ from candidate")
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
    raise SystemExit("Exact S2 disposable migration ledger mismatch")
print(f"Disposable S2 migration ledger verified: {len(actual)}")
PY_LEDGER
# Only emit the candidate migration evidence after byte and journal checks succeeded.
git ls-tree HEAD -- supabase/migrations >"$out/migration-tree.txt"
git ls-tree HEAD -- supabase/migrations/ | grep -E '\.sql$' >"$out/migration-inventory.txt"
# Observe the actual migrated, local disposable DB before any journey runs.
python "$work/scripts/ci/m1-isolated-evidence.py" stack-identity "$stack/config/local.json" \
    "$M1_CANDIDATE" "$M1_TREE" "m1-unattended-$arm" >"$scratch/stack-identity-start.json"

phase=prepare_fixture
echo 'Installing candidate backend requirements before isolation'
install -d "$scratch/src"
git -C "$candidate" archive HEAD backend | tar xf - -C "$scratch/src"
git -C "$fixture" archive HEAD docs/delivery/m1-scenario-s2/fixture | tar xf - -C "$scratch/src"
# The legacy fixture optionally disables scheduler hooks outside the scoped
# measurement test. This runtime does not have a due-continuation hook.
# Verify fixture bytes before adapting only its optional mock and failure export.
helper="$work/scripts/ci/m1-targeted-crm"
fixdir="$scratch/src/docs/delivery/m1-scenario-s2/fixture"
PYTHONPATH="$helper" python "$work/scripts/ci/m1-unattended/prepare.py" "$fixdir"
for file in fixture_nexus_attestor_transport.py m1_fixture_review_entry.py m1_fixture_staging_scope.py verified_play_installation.py pending_history.py; do
    install -m 644 "$helper/$file" "$fixdir/$file"
done
install -m 644 "$work/scripts/ci/m1-unattended/safe_order.py" "$fixdir/safe_order.py"
install -m 644 "$work/scripts/ci/m1-unattended/observe.py" "$fixdir/m1_unattended_observe.py"
install -m 644 "$work/scripts/ci/m1-unattended/scheduler_tick.py" "$fixdir/m1_scheduler_tick.py"
install -m 644 "$work/scripts/ci/m1-unattended/safety.py" "$fixdir/m1_unattended_safety.py"
install -m 644 "$work/scripts/ci/m1-unattended/diagnostic.py" "$fixdir/m1_settlement_diagnostic.py"
# Supply immutable source identity to the driver without copying Git credentials/config.
git -C "$scratch/src" init -q
cp -a "$candidate/.git/objects/." "$scratch/src/.git/objects/"
git -C "$scratch/src" update-ref --no-deref HEAD "$M1_CANDIDATE"
test "$(git -C "$scratch/src" rev-parse HEAD^{tree})" = "$M1_TREE"
python -m venv --copies "$scratch/venv"
"$scratch/venv/bin/pip" install -q --no-cache-dir -r "$scratch/src/backend/requirements.txt" \
    'psycopg[binary]==3.2.9'
sudo useradd --system --no-create-home --shell /usr/sbin/nologin "$service"
uid=$(id -u "$service")
sudo install -d -m 700 -o "$service" "$scratch/home"
sudo install -m 600 -o "$service" "$stack/config/local.json" "$scratch/home/config.json"
# The disposable service user cannot traverse the GitHub runner home.
# Copy only the approved scripts (no credentials or source config), with runner-owned read-only bits.
install -m 644 "$work/scripts/ci/m1-s2-evidence.py" "$scratch/m1-s2-evidence.py"
install -m 644 "$work/scripts/ci/m1-isolated-evidence.py" "$scratch/m1-isolated-evidence.py"
phase=preflight_local_attestor
bash "$helper/setup_m1_local_attestor.sh" "$stack" "$scratch"
phase=egress_preflight

# Allow only the two local Supabase ports and the pinned candidate API/fixture
# sockets. The conntrack exceptions mirror the existing MSP Docker isolation.
for fw in iptables ip6tables; do
    sudo "$fw" -N "$chain"
    sudo "$fw" -I OUTPUT 1 -m owner --uid-owner "$uid" -j "$chain"
done
read -r ephemeral_low ephemeral_high </proc/sys/net/ipv4/ip_local_port_range
[[ "$ephemeral_low" =~ ^[0-9]+$ && "$ephemeral_high" =~ ^[0-9]+$ ]]
(( ephemeral_low >= 1024 && ephemeral_high <= 65535 && ephemeral_low < ephemeral_high ))
for port in 54321 54322 "$ephemeral_low:$ephemeral_high"; do
    sudo iptables -A "$chain" -o lo -d 127.0.0.1/32 -p tcp --dport "$port" -j ACCEPT
    sudo iptables -A "$chain" -o lo -s 127.0.0.1/32 -p tcp --sport "$port" \
        -m conntrack --ctstate ESTABLISHED -j ACCEPT
done
for port in 54321 54322; do
    sudo iptables -A "$chain" -p tcp -m conntrack --ctorigdst 127.0.0.1 --ctorigdstport "$port" -j ACCEPT
done
for fw in iptables ip6tables; do
    # Targetless rules classify packets that would hit REJECT; verdicts remain unchanged.
    for protocol in udp tcp; do sudo "$fw" -A "$chain" -p "$protocol" --dport 53; done
    sudo "$fw" -A "$chain" -j REJECT
done

dns_count() {
    local fw count total=0
    for fw in iptables ip6tables; do
        count=$(sudo "$fw" -L "$chain" -vxn | awk '/dpt:53([[:space:]]|$)/ {n++; packets+=$1} END {if(n!=2)exit 2; print packets+0}')
        total=$((total + count))
    done
    printf '%s\n' "$total"
}

denied_count() {
    local fw count total=0
    for fw in iptables ip6tables; do
        count=$(sudo "$fw" -L "$chain" -vxn | awk '$3=="REJECT" {n++; packets+=$1} END {if(n!=1)exit 2; print packets+0}')
        total=$((total + count))
    done
    printf '%s\n' "$total"
}
as_fixture() {
    sudo -u "$service" env -i PATH="$scratch/venv/bin:/usr/bin:/bin" HOME="$scratch/home" \
        PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$scratch/src/backend" \
        MSP_LOCAL_CONFIG="$scratch/home/config.json" \
        GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0="$scratch/src" "$@"
}
before=$(denied_count)
# Reserved TEST-NET destination: the firewall must reject before packets leave.
as_fixture "$scratch/venv/bin/python" -c 'import errno,socket,sys
try: socket.create_connection(("192.0.2.1",443),2)
except OSError as exc: sys.exit(0 if exc.errno in {errno.ECONNREFUSED, errno.EPERM, errno.EACCES, errno.EHOSTUNREACH} else 2)
sys.exit(2)'
start=$(denied_count)
test "$start" -gt "$before"
phase=trace_journey_canary
# Reproduce the two driver probes without a proxy under the same firewall.
# The reserved .invalid names cannot be live providers. Export counts only.
start_probe_total=$start
preprobe_dns=$(dns_count)
as_fixture "$scratch/venv/bin/python" -c '
import httpx
from uuid import uuid4
for _ in range(2):
    try:
        with httpx.Client(trust_env=True, timeout=10) as c:
            c.get(f"https://s2-egress-canary-{uuid4().hex[:12]}.invalid/")
    except httpx.HTTPError:
        continue
    raise SystemExit("Unproxied canary unexpectedly reached a service")
'
postprobe_dns=$(dns_count)
postprobe_total=$(denied_count)
test "$postprobe_total" -ge "$start"
test "$postprobe_dns" -ge "$preprobe_dns"
phase=worker_preflight
test "$(as_fixture git -C "$scratch/src" rev-parse HEAD)" = "$M1_CANDIDATE"
as_fixture test -r "$scratch/m1-s2-evidence.py"
as_fixture test -r "$scratch/m1-isolated-evidence.py"


driver="$scratch/src/docs/delivery/m1-scenario-s2/fixture/s2_unattended.py"
if [[ "$arm" == update-recover || "$arm" == update-dated ]]; then
    # The fixture tree is pinned above. Reuse its original paired restart wrapper,
    # not a new worker-kill implementation.
    driver="$scratch/src/docs/delivery/m1-scenario-s2/fixture/s2_restart_graded.py"
fi
test -f "$driver"
phase=prepare_proxy
install -m 644 /dev/null "$scratch/proxy-requests"
env -i PATH=/usr/bin:/bin "$scratch/venv/bin/python" -I "$scratch/m1-s2-evidence.py" \
    deny-proxy "$scratch/proxy-requests" "$scratch/proxy-port" >"$scratch/private-proxy.log" 2>&1 &
proxy_pid=$!
for _ in {1..50}; do
    [[ ! -s "$scratch/proxy-port" ]] || break
    kill -0 "$proxy_pid"
    sleep 0.1
done
proxy_port=$(cat "$scratch/proxy-port")
[[ "$proxy_port" =~ ^[0-9]+$ ]]
(( proxy_port >= ephemeral_low && proxy_port <= ephemeral_high ))
proxy="http://127.0.0.1:$proxy_port"
phase=seed
before_seed_dns=$(dns_count)
start=$(denied_count)
(cd "$scratch/src/backend" &&
    as_fixture "$scratch/venv/bin/python" -I "$scratch/m1-s2-evidence.py" seed "$scratch/home/config.json" "$scratch/src/backend"
) >"$scratch/private-seed.log" 2>&1
after_seed_dns=$(dns_count)
phase=run_driver
spine_env=()
# The dated recovered arm is the one complete original UPDATE lifecycle.
# Profile both child processes but reduce only the exact recovered objective/run.
if [[ "$arm" == update-dated ]]; then
    install -d -m 755 "$scratch/spine-hook"
    install -m 644 "$work/scripts/ci/m1-unattended/spine_trace.py" "$scratch/spine-hook/sitecustomize.py"
    # The pinned child prepends its own CRM redirect startup. Compose, do not
    # replace it; both hooks must load in the actual killed/restarted worker.
    python "$work/scripts/ci/m1-unattended/spine_trace.py" attach-child "$fixdir" "$scratch/spine-hook"
    sudo install -d -m 700 -o "$service" "$scratch/home/spine"
    spine_env+=(PYTHONPATH="$scratch/spine-hook:$scratch/src/backend"
        M1_SPINE_BACKEND="$scratch/src/backend" M1_SPINE_TRACE_DIR="$scratch/home/spine")
fi
status=0
(
    cd "$scratch/src/backend"
    as_fixture env "${spine_env[@]}" HTTPS_PROXY="$proxy" https_proxy="$proxy" HTTP_PROXY="$proxy" http_proxy="$proxy" \
        NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
        S2_DENY_PROXY="$proxy" S2_DENY_LOG="$scratch/proxy-requests" S2_STAND_IN_MODEL=1 S2_CASE="$case_id" S2_N_CONTROL="$n_control" S2_N_DATED="$n_dated" \
        S2_TARGET_RECOMMENDATION_CHAIN=1 M1_TEST_REF="$GITHUB_REF" M1_TEST_RUNNER="$RUNNER_ENVIRONMENT" \
        S2_P_ARM="$p_arm" S2_P_SCHEDULER=1 OBJECTIVE_INITIAL_CONTINUATION_ENABLED=true S2_OBSERVE_SECONDS=90 \
        S2_INSTALL_KEYS=meeting-to-opportunity,pipeline-progression,deal-risk-review,forecast-hygiene,meeting-next-step-coach,stalled-deal-recovery \
        S2_EVIDENCE="$scratch/home/case-$case_id-$arm.json" \
        "$scratch/venv/bin/python" "$driver"
) >"$scratch/private-run-$arm.log" 2>&1 || status=$?
end=$(denied_count)
end_dns=$(dns_count)
test "$end" -ge "$start"
test "$end_dns" -ge "$after_seed_dns"
kill -0 "$proxy_pid"
# Bind the completed journey to the same actual local DB container and cluster.
python "$work/scripts/ci/m1-isolated-evidence.py" stack-identity "$stack/config/local.json" \
    "$M1_CANDIDATE" "$M1_TREE" "m1-unattended-$arm" >"$scratch/stack-identity-end.json"
cmp -s "$scratch/stack-identity-start.json" "$scratch/stack-identity-end.json"
install -m 644 "$scratch/stack-identity-start.json" "$out/stack-proof-start.json"
install -m 644 "$scratch/stack-identity-end.json" "$out/stack-proof.json"
phase=reduce_unattended
# The restart wrapper can lose the first exception when its second arm
# finishes. Keep the original statuses, never stream the private log.
if [[ "$n_control" == 1 && "$status" != 0 ]]; then
    "$scratch/venv/bin/python" -I "$work/scripts/ci/m1-unattended/diagnostic.py" "$scratch/private-run-$arm.log"
fi
if [[ ! -s "$scratch/home/case-$case_id-$arm.json" ]]; then
    "$scratch/venv/bin/python" -I "$scratch/m1-s2-evidence.py" driver-diagnostic \
        "$scratch/private-run-$arm.log" >"$scratch/private-diagnostic.json"
    sudo install -m 600 -o "$service" "$scratch/private-diagnostic.json" "$scratch/home/diagnostic.json"
fi
install -m 644 "$work/scripts/ci/m1-unattended/reduce.py" "$scratch/reduce.py"
install -m 644 "$work/scripts/ci/m1-unattended/diagnostic.py" "$scratch/diagnostic.py"
install -m 644 "$work/scripts/ci/m1-unattended/registered_oracle.py" "$scratch/registered_oracle.py"
control_status=()
if [[ "$arm" == update-recover || "$arm" == update-dated ]]; then
    # The immutable wrapper prints the actual subprocess status exactly once.
    mapfile -t control_status < <(grep -E '^== control exit [0-9]+$' "$scratch/private-run-$arm.log" | cut -d' ' -f4)
fi
if [[ "$arm" == update-dated ]]; then
    as_fixture "$scratch/venv/bin/python" -I "$scratch/spine-hook/sitecustomize.py" s2-dated \
        "$scratch/home/case-$case_id-$arm.json" "$scratch/home/spine" \
        "$M1_CANDIDATE" "$M1_TREE" >"$out/spine-proof.json"
fi
as_fixture "$scratch/venv/bin/python" -I "$scratch/reduce.py" "$scratch/home" "$arm" "$M1_CANDIDATE" "$M1_TREE" "$status" "$((end-start))" "${control_status[@]}" > "$out/result.json"

