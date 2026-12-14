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


phase=prepare_fixture
echo 'Installing candidate backend requirements before isolation'
install -d "$scratch/src"
git -C "$candidate" archive HEAD backend | tar xf - -C "$scratch/src"
git -C "$fixture" archive HEAD docs/delivery/m1-scenario-s2/fixture | tar xf - -C "$scratch/src"
# The legacy fixture optionally disables scheduler hooks outside the scoped
# measurement test. This runtime does not have a due-continuation hook.
# Verify fixture bytes before adapting only its optional mock and failure export.
python - "$scratch/src/docs/delivery/m1-scenario-s2/fixture" <<'PY_FIXTURE'
from pathlib import Path
import hashlib
import sys

root = Path(sys.argv[1])
hook = root / "s2_case_p_scheduler.py"
driver = root / "s2_unattended.py"
assert hashlib.sha256(hook.read_bytes()).hexdigest() == "bfd6a8a152870dee42be80a943a370f5554294492b9bf54d3117be5cfcb72ed7"
assert hashlib.sha256(driver.read_bytes()).hexdigest() == "6c91f25c6706b0714fb0330d992a0911988daf598aa5331b55d686f8a9f4c471"
s = hook.read_text()
old = '            patch.object(objective_continuation, "continue_due_objectives", no_continue),'
assert s.count(old) == 1
s = s.replace("import asyncio\n", "import asyncio\nfrom contextlib import nullcontext\n", 1)
s = s.replace(old, '            (patch.object(objective_continuation, "continue_due_objectives", no_continue)\n'
                   '             if hasattr(objective_continuation, "continue_due_objectives") else nullcontext()),')
compile(s, str(hook), "exec")
hook.write_text(s)
s = driver.read_text()
old = '        P_RESULT["measurement"] = measure(client=_svc(), org_id=requester_org, objective_id=oid,\n' \
      '                                          run_id=gate_run["id"], record_id=rid, fixture_state=state, arm=P_ARM)'
assert s.count(old) == 1
s = s.replace(old, '        try:\n' + "\n".join("    " + line for line in old.splitlines()) +
              '\n        except Exception:\n'
              '            P_RESULT["measurement"] = {"result": "scheduler_exception"}\n'
              '            finish("Measurement fixture stopped; retaining execution evidence", 2)')
# The canonical control must approve the gate on the same previously approved run.
# Keep deliberate sibling-only negative controls and the Case P workflow binding unchanged.
edits = (
    ('def _wait_pending(kind, since_ids=(), seconds=WAIT_S):',
     'def _wait_pending(kind, since_ids=(), seconds=WAIT_S, *, required_run_id=None):'),
    ('if (r.get("status") == kind and r.get("id") not in since_ids\n',
     'if (r.get("status") == kind and r.get("id") not in since_ids\n'
     '                    and (required_run_id is None or r.get("id") == required_run_id)\n'),
    ('                return r\n        time.sleep(3)\n    return None',
     '                return r\n        if required_run_id is not None and any(\n'
     '            r.get("id") == required_run_id and r.get("status") in {"failed", "completed", "cancelled", "partial_success", "flagged_for_review"}\n'
     '            for r in (body or {}).get("runs") or [] if isinstance(r, dict)\n'
     '        ):\n            return None\n        time.sleep(3)\n    return None'),
    ('gate_run = first if first_kind == IN_RUN_GATE else _wait_pending(IN_RUN_GATE)',
     'gate_run = first if first_kind == IN_RUN_GATE else _wait_pending(IN_RUN_GATE, required_run_id=run_id)\n'
     'GATE["same_as_run_approved"] = bool(gate_run and gate_run.get("id") == run_id)'),
)
# Read only structured fields already returned on the disposable run detail.
edits += (
    ('"error": str(st.get("errorMessage") or "")[:200]}',
     '"error": str(st.get("errorMessage") or "")[:200], '
     '"step_type": st.get("stepType"), '
     '"log_error_code": _safe_step_log_code(st.get("logs")), '
     '"action": (((st.get("inputSnapshot") or {}).get("config") or {}).get("action"))}'),
    ('_approved = _run_detail(run_id)',
     'def _safe_step_log_code(value):\n'
     '    if not isinstance(value, str) or len(value) > 8000:\n'
     '        return None\n'
     '    try:\n'
     '        obj = json.loads(value)\n'
     '    except (ValueError, TypeError):\n'
     '        return None\n'
     '    return obj.get("error_code") if isinstance(obj, dict) else None\n\n'
     '_approved = _run_detail(run_id)\n'
     'RESEARCH["approved_workflow_name"] = first.get("workflow_name")'),
)
# Pin which canonical qualification run the reviewer observes, not the Objective's planner.
edits += (
    ('P_WORKFLOW_IDS = set()\nif P_JOURNEY:\n    bound = http.get("/api/plays/meeting-to-opportunity/workflow-bindings", headers=requester)',
     'P_WORKFLOW_IDS = set()\nif P_JOURNEY or CASE == "N":\n    play_key = "meeting-to-opportunity" if P_JOURNEY else "forecast-hygiene"\n'
     '    bound = http.get(f"/api/plays/{play_key}/workflow-bindings", headers=requester)'),
    ('finish("Case P cannot identify the intended installed workflow; nothing was written", 2)',
     'finish("Cannot identify the intended installed workflow; nothing was written", 2)'),
    ('and (not P_JOURNEY or str(r.get("workflow_id")) in P_WORKFLOW_IDS)]',
     'and (not (P_JOURNEY or CASE == "N") or str(r.get("workflow_id")) in P_WORKFLOW_IDS)]'),
)
edits += (('final = _run_detail(gate_run["id"])\nshown_actions = ', 'final = _run_detail(gate_run["id"])\nGATE["after_decision"] = {\n    "run_status": _run_status(final),\n    "decision_status": _run_status(decided) if isinstance(decided, dict) else None,\n    "failed_steps": [\n        {"step_type": st.get("stepType"), "error": st.get("errorMessage"),\n         "log_error_code": _safe_step_log_code(st.get("logs")),\n         "action": (((st.get("inputSnapshot") or {}).get("config") or {}).get("action"))}\n        for st in (final.get("steps") or []) if isinstance(st, dict) and st.get("status") == "failed"\n    ],\n    "run_reason": (final.get("run") or final).get("errorMessage"),\n    "receipt_results": [\n        (r.get("result") or {}).get("error_code")\n        for r in (_svc().table("write_invoke_idempotency").select("result")\n                  .eq("authority_run_id", gate_run["id"]).limit(8).execute().data or [])\n        if isinstance(r.get("result"), dict)\n    ],\n    "mutating_requests_seen": sum(\n        isinstance(req, dict) and req.get("method") in ("POST", "PATCH", "PUT", "DELETE")\n        and req.get("kind") in ("write", "unknown", "auth", "rate_limited")\n        for req in _approval_capture["requests"][fixture_cursor_at_gate:]\n    ),\n}\nshown_actions = '),)
for before, after in edits:
    assert s.count(before) == 1
    s = s.replace(before, after)
compile(s, str(driver), "exec")
driver.write_text(s)
PY_FIXTURE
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
phase=redis_preflight
# This socket is private to the fixture user. No TCP listener or egress-rule changes.
redis_socket="$scratch/home/recovery.redis.sock"
as_fixture redis-server --port 0 --unixsocket "$redis_socket" --unixsocketperm 700 \
    --dir "$scratch/home" --pidfile "$scratch/home/redis.pid" \
    --logfile "$scratch/home/redis.log" --save '' --appendonly no --daemonize yes
ready=false
for ((i=0; i<20; i++)); do
    if [[ "$(as_fixture redis-cli -s "$redis_socket" ping 2>/dev/null)" == PONG ]]; then
        ready=true; break
    fi
    sleep 1
done
test "$ready" == true
phase=run_canonical_pair
run_n() {
    local arm="$1" status=0
    shift
    (
        cd "$scratch/src/backend"
        as_fixture env HTTPS_PROXY="$proxy" https_proxy="$proxy" HTTP_PROXY="$proxy" http_proxy="$proxy" \
            NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
            S2_DENY_PROXY="$proxy" S2_DENY_LOG="$scratch/proxy-requests" S2_STAND_IN_MODEL=1 S2_CASE=N \
            OBJECTIVE_INITIAL_CONTINUATION_ENABLED=true S2_OBSERVE_SECONDS=90 \
            S2_INSTALL_KEYS=meeting-to-opportunity,pipeline-progression,deal-risk-review,forecast-hygiene,meeting-next-step-coach,stalled-deal-recovery \
            S2_EVIDENCE="$scratch/home/$arm.json" "$@" "$scratch/venv/bin/python" "$driver"
    ) >"$scratch/private-$arm.log" 2>&1 || status=$?
    as_fixture bash -c 'printf "%d\n" "$1" >"$2"' _ "$status" "$scratch/home/$arm.exit"
}
run_n control
# Follow the grader's paired control contract. A missing/failed control is no recovery verdict.
# The private evidence directory is mode 0700; only the fixture UID can inspect it.
if as_fixture "$scratch/venv/bin/python" -I \
    "$scratch/m1-s2-evidence.py" control-ready "$scratch/home/control.json" "$M1_CANDIDATE"; then
    run_n recovered S2_KILL_MID_WRITE=1 S2_CONTROL_EVIDENCE="$scratch/home/control.json" \
        S2_RESTART_CONTINUATION=queue S2_QUEUE_REDIS_URL="unix://$redis_socket?db=15"
fi
end=$(denied_count)
end_dns=$(dns_count)
test "$end" -ge "$start"
test "$end_dns" -ge "$after_seed_dns"
test "$after_seed_dns" -ge "$before_seed_dns"
kill -0 "$proxy_pid"
phase=reduce_evidence
# Raw files are never uploaded. Reducer emits IDs/counts/booleans/fixed labels only.
sudo -u "$service" env -i PATH=/usr/bin:/bin "$scratch/venv/bin/python" -I \
    "$scratch/m1-s2-evidence.py" reduce-forecast-pair "$scratch/home" "$M1_CANDIDATE" "$M1_TREE" "$boot_sha" \
    "$((end-start))" "$scratch/proxy-requests" "$((after_seed_dns-before_seed_dns))" \
    "$((end_dns-after_seed_dns))" "$((postprobe_total-start_probe_total))" "$((postprobe_dns-preprobe_dns))" >"$scratch/result.json"
test -s "$scratch/result.json"
mv "$scratch/result.json" "$out/result.json"
phase=check_result
cat "$out/result.json"
python -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(not d["paired_recovery_proven"])' "$out/result.json"
