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
test "${GITHUB_REF:?}" = refs/heads/qualification/m1-registered-evidence-20261213
test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
work=$PWD
candidate="$work/candidate"
bootstrap="$work/bootstrap"
fixture="$work/fixture"
phase=product_identity
test "$(git -C "$candidate" rev-parse HEAD)" = "${M1_CANDIDATE:?}"
test "$(git -C "$candidate" rev-parse HEAD^{tree})" = "${M1_TREE:?}"
phase=fixture_identity
test "$(git -C "$fixture" rev-parse HEAD)" = "${S2_FIXTURE:?}"
test "$(git -C "$fixture" rev-parse HEAD:docs/delivery/m1-scenario-s2/fixture)" = 0ab00e85a3abe596865c048dcb04236a0232cc90
phase=bootstrap_identity
boot_sha=$(git -C "$bootstrap" rev-parse HEAD)
test "$boot_sha" = "${S2_BOOTSTRAP:?}"
# This immutable pin is a verified historical development head, not the current branch.
git -C "$bootstrap" switch --quiet -c development
boot_ref=$(git -C "$bootstrap" symbolic-ref HEAD)
test "$boot_ref" = refs/heads/development
# The runtime and fixture are pinned separately from the trusted base bootstrap.
# Require one reviewed append-only suffix; never accept a modified base migration.
phase=migration_identity
test "$(git -C "$candidate" rev-parse HEAD:supabase/migrations)" = 1d02ecd9bbafaf63da862ea9a6024454e26907ca
test "$(git -C "$bootstrap" rev-parse HEAD:supabase/migrations)" = ee0861906ef72bcb18fc48554295400c91f7511d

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
    "20261215031000_nexus_exact_scope_state_reader.sql",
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
needle = "    return {\"result\": \"measured\", **checks, \"passed\": all(checks.values())}\n"
assert s.count(needle) == 1
s = s.replace(needle, "    # Evaluate the real ledger after the product's early/due/replay promotion loop.\n    from app.services.learning_strategy_keys import objective_segment_key, play_strategy_key\n    from app.services.strategy_performance_ledger import StrategyPerformanceLedger\n    ledger = StrategyPerformanceLedger(settings)\n    segment = objective_segment_key(METRIC)\n    result_ids = {str(r[\"id\"]) for r in successes}\n    table = client.table(ledger.TABLE)\n    records = (table.select(\"strategy_key,segment_key,metadata\").eq(\"org_id\", org_id)\n               .eq(\"segment_key\", segment).limit(200).execute().data or [])\n    selected = [r for r in records if str(_meta(r).get(\"verified_result_id\")) in result_ids]\n    if rejected:\n        checks[\"exact_workspace_ledger\"] = not selected and not records\n        checks[\"other_workspace_gets_no_vote\"] = not records\n        checks[\"wrong_metric_gets_no_vote\"] = not records\n    else:\n        verified_workspace = (client.table(\"workflow_runs\").select(\"environment_id,environment\")\n            .eq(\"org_id\", org_id).eq(\"id\", run_id).limit(2).execute().data or [])\n        env_id = verified_workspace[0].get(\"environment_id\") if len(verified_workspace) == 1 else None\n        env = verified_workspace[0].get(\"environment\") if len(verified_workspace) == 1 else None\n        play = _meta(successes[0]).get(\"play_key\") if len(successes) == 1 else None\n        key = play_strategy_key(play)\n        checks[\"exact_workspace_ledger\"] = bool(env_id and env and key and len(selected) == 1\n            and selected[0].get(\"strategy_key\") == key\n            and _meta(selected[0]).get(\"measurement_environment_id\") == env_id\n            and _meta(selected[0]).get(\"measurement_environment\") == env\n            and _meta(selected[0]).get(\"governed_receipt_id\") == receipts[0][\"id\"])\n        checks[\"other_workspace_gets_no_vote\"] = False\n        checks[\"wrong_metric_gets_no_vote\"] = False\n        if env_id and env and key:\n            from uuid import UUID\n            other_id = str(UUID(int=UUID(str(env_id)).int ^ 1))\n            async def stats(seg, workspace):\n                return await ledger.get_strategy_stats(org_id, key, segment_key=seg,\n                      provenance=\"source_of_record_verified_play_result\", environment=env, environment_id=workspace)\n            with patch.object(ledger, \"_client\", return_value=client):\n                correct = asyncio.run(stats(segment, env_id))\n                wrong_scope = asyncio.run(stats(segment, other_id))\n                wrong_metric = asyncio.run(stats(objective_segment_key(\"won_revenue\"), env_id))\n            checks[\"exact_workspace_ledger\"] = checks[\"exact_workspace_ledger\"] and correct[\"decided_samples\"] == 1\n            checks[\"other_workspace_gets_no_vote\"] = wrong_scope[\"decided_samples\"] == 0\n            checks[\"wrong_metric_gets_no_vote\"] = wrong_metric[\"decided_samples\"] == 0\n" + needle)
s = s.replace(needle, "    if arm == \"approve\":\n        from datetime import datetime as probe_datetime, timezone as probe_timezone\n        from uuid import uuid4\n        probe_key = \"qualification:nexus-scope:\" + uuid4().hex\n        scope_name = env\n        scope_id = str(env_id) if env_id else \"\"\n        other_scope = str(uuid4())\n        checks[\"postgrest_capped_scope_keeps_verified_vote\"] = False\n        if scope_name and scope_id and len(selected) == 1:\n            sample = {\n                \"org_id\": org_id, \"strategy_key\": probe_key, \"strategy_family\": \"play\",\n                \"segment_key\": segment, \"outcome_polarity\": \"win\",\n                \"created_at\": probe_datetime.now(probe_timezone.utc).isoformat(),\n            }\n            noise = dict(sample, metadata={\n                \"learning_source\": \"source_of_record_verified_play_result\",\n                \"measurement_environment\": scope_name, \"measurement_environment_id\": other_scope,\n            })\n            valid = dict(sample, metadata=dict(_meta(selected[0])))\n            try:\n                for _ in range(5):\n                    client.table(ledger.TABLE).insert([noise.copy() for _ in range(210)]).execute()\n                client.table(ledger.TABLE).insert(valid).execute()\n                all_rows = client.table(ledger.TABLE).select(\"id\", count=\"exact\").eq(\n                    \"org_id\", org_id).eq(\"strategy_key\", probe_key).limit(5000).execute()\n                async def scoped_probe():\n                    return await ledger.get_strategy_stats(\n                        org_id, probe_key, segment_key=segment,\n                        provenance=\"source_of_record_verified_play_result\",\n                        environment=scope_name, environment_id=scope_id,\n                    )\n                with patch.object(ledger, \"_client\", return_value=client):\n                    result = asyncio.run(scoped_probe())\n                checks[\"postgrest_capped_scope_keeps_verified_vote\"] = (\n                    all_rows.count == 1051 and len(all_rows.data or []) < 1051\n                    and result[\"decided_samples\"] == 1 and result[\"win_rate\"] == 1.0\n                )\n            finally:\n                client.table(ledger.TABLE).delete().eq(\"org_id\", org_id).eq(\n                    \"strategy_key\", probe_key).execute()\n" + needle)
s = s.replace('select("id,metadata,created_at,workflow_run_id")',
              'select("id,metadata,created_at,workflow_run_id,recommendation_id")')
s = s.replace(needle, "    checks[\"crm_attestation_observed\"] = False\n    checks[\"crm_outcome_carries_original_recommendation\"] = False\n    if arm == \"approve\" and len(receipts) == len(actions) == len(successes) == 1:\n        receipt_id = receipts[0][\"id\"]\n        original = client.rpc(\"observed_recommendation_for_receipt\", {\n            \"p_org_id\":org_id,\"p_run_id\":run_id,\"p_receipt_id\":receipt_id,\n        }).execute().data\n        checks[\"crm_attestation_observed\"] = isinstance(original, str) and bool(original.strip())\n        checks[\"crm_outcome_carries_original_recommendation\"] = (\n            checks[\"crm_attestation_observed\"]\n            and actions[0].get(\"recommendation_id\") == successes[0].get(\"recommendation_id\") == original\n        )\n" + needle)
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
phase=run_driver
for arm in approve; do
    status=0
    (
        cd "$scratch/src/backend"
        as_fixture env HTTPS_PROXY="$proxy" https_proxy="$proxy" HTTP_PROXY="$proxy" http_proxy="$proxy" \
            NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
            S2_DENY_PROXY="$proxy" S2_DENY_LOG="$scratch/proxy-requests" S2_STAND_IN_MODEL=1 S2_CASE=P \
            S2_P_ARM="$arm" S2_P_SCHEDULER=1 OBJECTIVE_INITIAL_CONTINUATION_ENABLED=true S2_OBSERVE_SECONDS=90 \
            S2_INSTALL_KEYS=meeting-to-opportunity,pipeline-progression,deal-risk-review,forecast-hygiene,meeting-next-step-coach,stalled-deal-recovery \
            S2_EVIDENCE="$scratch/home/case-P-$arm.json" \
            "$scratch/venv/bin/python" "$driver"
    ) >"$scratch/private-run-$arm.log" 2>&1 || status=$?
    as_fixture bash -c 'printf "%d\n" "$1" >"$2"' _ "$status" "$scratch/home/exit-$arm"
    if [[ ! -s "$scratch/home/case-P-$arm.json" ]]; then
        "$scratch/venv/bin/python" -I "$scratch/m1-s2-evidence.py" driver-diagnostic \
            "$scratch/private-run-$arm.log" >"$scratch/private-diagnostic-$arm.json"
        sudo install -m 600 -o "$service" "$scratch/private-diagnostic-$arm.json" "$scratch/home/diagnostic-$arm.json"
    fi
done
end=$(denied_count)
end_dns=$(dns_count)
test "$end" -ge "$start"
test "$end_dns" -ge "$after_seed_dns"
test "$after_seed_dns" -ge "$before_seed_dns"
kill -0 "$proxy_pid"
phase=reduce_evidence
as_fixture "$scratch/venv/bin/python" -I - "$scratch/home" "$M1_CANDIDATE" "$M1_TREE" "$((end-start))" > "$out/result.json" <<'PY_JOIN'
from pathlib import Path
import json,sys
root,product,tree,egress=sys.argv[1:]
base=Path(root)
f=base/"case-P-approve.json"
report=json.loads(f.read_text()) if f.is_file() else {}
arm=report.get("positive_arm") or {}
if not isinstance(arm, dict):
    arm={}
m=arm.get("measurement") or {}
checks={key:m.get(key) is True for key in ("product_ticks_completed","same_action_and_receipt",
    "independent_provider_read","crm_attestation_observed","crm_outcome_carries_original_recommendation")}
passed=bool(arm.get("pass") is True and arm.get("provider_mutations")==1 and arm.get("receipt_count")==1 and all(checks.values()) and int(egress)==0)
print(json.dumps(dict(checkout=product,tree=tree,joined_attestation_probe=checks,
    first_unproved=next((k for k,v in checks.items() if not v),None),passed=passed,
    later_saved_rank="NOT_RUN",m1_certified=False,denied_during_test=int(egress)),sort_keys=True))
sys.exit(0 if passed else 1)
PY_JOIN
