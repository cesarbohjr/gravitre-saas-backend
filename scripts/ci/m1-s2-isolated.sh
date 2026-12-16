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
test "$(git -C "$candidate" rev-parse HEAD:supabase/migrations)" = 833f84b98bd91875b8f58bef8f04c348c9236e27
test "$(git -C "$bootstrap" rev-parse HEAD:supabase/migrations)" = 833f84b98bd91875b8f58bef8f04c348c9236e27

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
python "$helper/prepare_m1_targeted_carrier.py" "$fixdir"
for file in fixture_nexus_attestor_transport.py m1_fixture_review_entry.py m1_fixture_staging_scope.py prepare_serial_driver.py verified_play_installation.py goal_submission_boundary.py fixture_history_scope.py observe_history.py admitted_readback.py rival_state.py goal_plan_anchor.py historical_goal_prompts.py cohort_inputs.py pending_history.py fifth_outcome.py; do
    install -m 644 "$helper/$file" "$fixdir/$file"
done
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
            S2_TARGET_RECOMMENDATION_CHAIN=1 S2_SERIAL_HISTORY=1 M1_TEST_REF="$GITHUB_REF" M1_TEST_RUNNER="$RUNNER_ENVIRONMENT" \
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
phase=reduce_joined_evidence
as_fixture "$scratch/venv/bin/python" -I - "$scratch/home" "$M1_CANDIDATE" "$M1_TREE" "$((end-start))" > "$out/result.json" <<'PY_JOIN'
from pathlib import Path
import json,sys
root,product,tree,egress=sys.argv[1:]
base=Path(root)
f=base/"serial-history.json"
try:
    x=json.loads(f.read_text()) if f.is_file() else {}
except (ValueError, OSError):
    x={}
if not isinstance(x,dict):
    x={}
checks=dict(five_distinct_outcomes=type(x.get("observed_slots")) is int and x["observed_slots"]==5,
            one_workspace=x.get("same_scope") is True, independent_read=x.get("exact_readback") is True)
stages={"submit","write_preview","approval_returned","write_evidence_checked",
        "measurement_returned","receipt_readback","verified","attested_before_approval"}
status_codes={"AssertionError","KeyError","ConnectError","ConnectTimeout","ReadTimeout",
              "RemoteProtocolError","HTTPStatusError","ImportError","ModuleNotFoundError",
              "APIRuntimeError","APIError","ValidationError","RuntimeError"}
slots=[]
for slot in (1,2,3,4,5):
    preapproval=(base/f"history-preapproval-{slot}.json").is_file()
    try:
        with (base/f"history-stage-{slot}").open() as marker:
            value=marker.read(64)
    except (OSError,UnicodeError):
        value=""
    try:
        with (base/f"history-measurement-proof-{slot}.json").open() as marker:
            measurement=json.loads(marker.read(4096))
    except (OSError,ValueError):
        measurement={}
    required=("product_ticks_completed","independent_provider_read","same_action_and_receipt",
              "original_recommendation_readback","no_duplicate_credit","no_provider_writes")
    measurement_checks={k:measurement.get(k) is True for k in required} if isinstance(measurement,dict) and measurement else {}
    slots.append({"slot":slot,"measurement_checks":measurement_checks,"preapproval_checkpoint_written":preapproval,
                  "last_stage_entered":value if value in stages else None,
                  "verified": value=="verified" and preapproval})
try:
    with (base/"diagnostic-approve.json").open() as marker:
        d=json.loads(marker.read(4096))
except (OSError,ValueError):
    d={}
exc=d.get("exception_class") if isinstance(d,dict) else None
first=next((s["slot"] for s in slots if not s["verified"]),None)
try:
    driver_exit=int((base/"exit-approve").read_text())
except (OSError, ValueError):
    driver_exit=None
try:
    with (base/"history-duplicate-policy.json").open() as marker:
        policy=json.loads(marker.read(256))
except (OSError,ValueError):
    policy={}
checks["exact_duplicate_refused_without_write"]=isinstance(policy,dict) and policy.get("exact_duplicate_refused_without_write") is True
try:
    with (base/"history-handoff-2.json").open() as marker:
        intake=json.loads(marker.read(4096))
except (OSError,ValueError):
    intake={}
if not isinstance(intake,dict):
    intake={}
known={"conflicting_active_objective","continuation_not_ready","metric_not_uniquely_resolved",
       "period_not_resolved","metric_source_not_readable","evidence_read_not_before_write","no_play_in_act_mode",
       "play_inputs_required","play_not_startable","continuation_workspace_changed",
       "continuation_member_not_eligible","continuation_member_or_workspace_unavailable"}
status=intake.get("http_status")
audit=intake.get("audit_verdict")
refusal=intake.get("refusal")
reasons=intake.get("reasons")
count=intake.get("audit_started_count")
handoff=dict(http_status=status if type(status) is int and 100<=status<=599 else None,
    refusal=refusal if isinstance(refusal,str) and refusal in known else None,
    reasons=sorted({v for v in reasons if isinstance(v,str) and v in known}) if isinstance(reasons,list) else [],
    goal_saved=intake.get("goal_saved") is True, target_period_matches=intake.get("target_period_matches") is True,
    metric_matches=intake.get("metric_matches") is True,
    audit_verdict=audit if isinstance(audit,str) and audit in {"disabled","member_no_longer_eligible","started","not_started","refused","failed"} else None,
    audit_started_count=count if type(count) is int and 0<=count<=50 else None)
checks["historical_metric_and_period_bound"]=handoff["goal_saved"] and handoff["metric_matches"] and handoff["target_period_matches"]
for slot in (3,4):
    try:
        with (base/f"history-handoff-{slot}.json").open() as marker:
            proof=json.loads(marker.read(4096))
    except (OSError,ValueError):
        proof={}
    checks[f"historical_case_{slot}_metric_and_period_bound"]=isinstance(proof,dict) and all(
        proof.get(k) is True for k in ("goal_saved","metric_matches","target_period_matches"))
try:
    with (base/"history-preflight-2.json").open() as marker:
        observed=json.loads(marker.read(2048))
except (OSError,ValueError):
    observed=[]
keys={"meeting-to-opportunity","pipeline-progression","deal-risk-review","forecast-hygiene",
      "meeting-next-step-coach","stalled-deal-recovery"}
codes={"missing_active_definition","not_ready","no_bound_workflow","approval_required",
       "not_authorized_mode","objective_inputs_required","objective_evidence_read_required","other_refusal"}
handoff["start_refusals"]=[{"play":v["play"],"reason":v["reason"]}
    for v in observed[:8] if isinstance(v,dict) and isinstance(v.get("play"),str)
    and v["play"] in keys and isinstance(v.get("reason"),str) and v["reason"] in codes] if isinstance(observed,list) else []
try:
    with (base/"history-execution-2.json").open() as marker:
        execution=json.loads(marker.read(4096))
except (OSError,ValueError):
    execution=[]
states={"started","existing_execution","not_started","needs_action_mode","needs_setup",
        "needs_member_input","clarification_required","not_replayed","runnable"}
handoff["execution_steps"]=[{"play":v["play"],"state":v["state"],
    "reason":v.get("reason") if isinstance(v.get("reason"),str) and v["reason"] in codes else None}
    for v in execution[:12] if isinstance(v,dict) and isinstance(v.get("play"),str)
    and v["play"] in keys and isinstance(v.get("state"),str) and v["state"] in states] if isinstance(execution,list) else []
checks["only_intended_action_started"]=any(v["play"]=="meeting-to-opportunity" and v["state"]=="started" for v in handoff["execution_steps"]) and all(v["state"] not in {"started","existing_execution"} or v["play"]=="meeting-to-opportunity" for v in handoff["execution_steps"])
try:
    with (base/"history-planner-ledger.json").open() as marker:
        ledger=json.loads(marker.read(2048))
except (OSError,ValueError):
    ledger={}
if not isinstance(ledger,dict): ledger={}
count=ledger.get("runtime_decided_samples")
rival=ledger.get("comparable_rival")
allowed_rivals={"missing_or_ambiguous_selection","selected_not_ready_primary","no_equal_ready_primary_rival",
                "already_first","first_not_equal_tier","equal_tier_rival_ranked_ahead"}
allowed_coexistence={"unexpected ranking rows","ineligible ranking row","out-of-window ranking row",
                     "missing verified lineage","ranking readback does not match the verified cohort",
                     "aware verification clock required","exact ranking scope required","other_value_error"}
failure=ledger.get("coexistence_failure")
planner=dict(exact_scope=ledger.get("exact_scope") is True,exact_coexistence=ledger.get("exact_coexistence") is True,
             coexistence_failure=failure if isinstance(failure,str) and failure in allowed_coexistence else None,
             runtime_decided_samples=count if type(count) is int and 0<=count<=5000 else None,
             comparable_rival=rival if isinstance(rival,str) and rival in allowed_rivals else None,
    **{k:ledger.get(k) is True for k in ("goal_scope_matches","original_revision_found",
        "original_revision_scope","latest_is_original")})
checks["five_verified_results_reach_same_planner_ledger"]=planner["exact_scope"] and planner["exact_coexistence"] and planner["runtime_decided_samples"]==5
checks["usable_ranking_control_exists"]=planner["comparable_rival"]=="equal_tier_rival_ranked_ahead"
try:
    with (base/"fifth-history-transition.json").open() as marker:
        historical_transition=json.loads(marker.read(1024))
except (OSError,ValueError):
    historical_transition={}
for key in ("goal_found", "goal_scope", "period_slot_released"):
    checks[f"fifth_history_{key}"]=isinstance(historical_transition,dict) and historical_transition.get(key) is True
try:
    with (base/"fifth-outcome-proof.json").open() as marker:
        causal=json.loads(marker.read(4096))
except (OSError,ValueError):
    causal={}
for key in ("later_revision_saved_in_exact_scope", "measurement_does_not_revise_early",
            "later_saved_order_uses_measured_play", "replay_leaves_revision_unchanged",
            "only_fifth_verified_vote_changes_rank", "replan_scope_and_bindings_stable",
            "same_record_and_connector", "expected_opportunity_credit"):
    checks[key]=isinstance(causal,dict) and causal.get(key) is True
ok=all(checks.values()) and first is None and int(egress)==0 and driver_exit==0
print(json.dumps(dict(checkout=product,tree=tree,scoped_crm_ranking=True,checks=checks,
    slots=slots,handoff=handoff,planner=planner,approval_probe_only=False,first_unproved_slot=first,diagnostic_class=exc if isinstance(exc,str) and exc in status_codes else None,
    denied_during_test=int(egress),passed=ok,ranking_not_run=not bool(causal),m1_certified=False),sort_keys=True))
sys.exit(0 if ok else 1)
PY_JOIN
