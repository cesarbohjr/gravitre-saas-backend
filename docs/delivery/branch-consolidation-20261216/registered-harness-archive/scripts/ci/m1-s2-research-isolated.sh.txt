#!/usr/bin/env bash
# GitHub-hosted S2 research and preapproval checkpoints using disposable data.
set -euo pipefail
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/qualification/m1-registered-evidence-20261213
test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
work=$PWD
candidate="$work/candidate"
bootstrap="$work/bootstrap"
fixture="$work/fixture"
mode=${S2_RESEARCH_MODE:-research}
case "$mode" in
    research) continuation=; initial_continuation=false ;;
    unattended_approval|unattended_recovery) continuation=unattended; initial_continuation=true ;;
    *) exit 2 ;;
esac
if [[ "$mode" = unattended_recovery ]]; then
    python scripts/ci/test_m1_registered_measurement.py
fi
test "$(git -C "$candidate" rev-parse HEAD)" = "${M1_CANDIDATE:?}"
test "$(git -C "$candidate" rev-parse HEAD^{tree})" = "${M1_TREE:?}"
test "$(git -C "$fixture" rev-parse HEAD)" = "${S2_FIXTURE:?}"
test "$(git -C "$fixture" rev-parse HEAD:docs/delivery/m1-scenario-s2/fixture)" = 69dcb3ee115de6fd0394e9740937b606347a07ee
boot_sha=$(git -C "$bootstrap" rev-parse HEAD)
test "$boot_sha" = "${S2_BOOTSTRAP:?}"
# This immutable pin is a verified historical development head, not the current branch.
git -C "$bootstrap" switch --quiet -c development
boot_ref=$(git -C "$bootstrap" symbolic-ref HEAD)
test "$boot_ref" = refs/heads/development
# The runtime and fixture are pinned separately from the trusted base bootstrap.
# Require one reviewed append-only suffix; never accept a modified base migration.
test "$(git -C "$candidate" rev-parse HEAD:supabase/migrations)" = 87c03ff4903a1ef0320db06f383e0946608c321d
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
fixdir="$scratch/src/docs/delivery/m1-scenario-s2/fixture"
install -m 644 "$work/scripts/ci/m1-registered-preapproval.py" "$fixdir/registered_preapproval.py"
if [[ "$mode" = unattended_recovery ]]; then
    install -m 644 "$work/scripts/ci/m1-registered-measurement.py" "$fixdir/registered_measurement.py"
fi
python - "$fixdir" "$mode" <<'PY_FIXTURE'
import json
import hashlib
import sys
from pathlib import Path

driver = Path(sys.argv[1]) / "s2_unattended.py"
assert hashlib.sha256(driver.read_bytes()).hexdigest() == "6c91f25c6706b0714fb0330d992a0911988daf598aa5331b55d686f8a9f4c471"
s = driver.read_text()
(driver.parent / 'qualification_pending_shortlist_source.py').write_text('"""Server-side read adapter for the Core pending reviewer; grants no authority."""\ndef same_pending_core_step(run, step, target):\n    """Treat the callback as a pointer, not evidence of a current Core step."""\n    if not isinstance(run, dict) or not isinstance(step, dict):\n        return False\n    if tuple(run.get(k) for k in (\n        "id","org_id","environment","environment_id","workflow_id","workflow_version_id","run_hash","triggered_by",\n        "status","approval_status","run_type",\n    )) != (target.run_id,target.org_id,target.environment,target.environment_id,target.workflow_id,\n           target.workflow_version_id,target.run_hash,target.actor_id,"pending_approval","pending_approval","execute"):\n        return False\n    if tuple(step.get(k) for k in ("id","run_id","org_id","step_id","status","step_type")) != (\n        target.step_row_id,target.run_id,target.org_id,target.step_key,"pending","invoke_tool",\n    ):\n        return False\n    definition = run.get("definition_snapshot")\n    if not isinstance(definition, dict) or not isinstance(definition.get("steps"), list):\n        return False\n    matches = [row for row in definition["steps"] if isinstance(row,dict) and row.get("id")==target.step_key]\n    if len(matches)!=1 or matches[0].get("type")!="invoke_tool":\n        return False\n    config = matches[0].get("config")\n    return isinstance(config,dict) and config.get("action")==target.action_key\n\n\ndef _exact_row(client, table, fields, *, row_id, org, run_id=None):\n    query = client.table(table).select(fields).eq("id", row_id).eq("org_id",org)\n    if run_id is not None:\n        query = query.eq("run_id", run_id)\n    rows = query.limit(2).execute().data\n    return rows[0] if isinstance(rows,list) and len(rows)==1 else None\n\n\ndef selected_pending_play(rows, target):\n    """Resolve the original Play claim rather than trusting a request hint."""\n    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):\n        return None\n    row = rows[0]\n    metadata = row.get("metadata")\n    if not isinstance(metadata, dict):\n        return None\n    marker = metadata.get("objective_execution")\n    if not isinstance(marker, dict):\n        return None\n    if (row.get("org_id"), row.get("created_by"), row.get("id")) != (\n        target.org_id, target.actor_id, target.play_run_id,\n    ) or (metadata.get("objective_id"), marker.get("environment_id"), marker.get("revision")) != (\n        target.objective_id, target.environment_id, target.plan_revision,\n    ) or metadata.get("execution_authority") != "canonical_workflow_runtime" or marker.get("version") != 1:\n        return None\n    key = row.get("play_key")\n    return key if isinstance(key, str) and key else None\n\n\ndef _scoped_installations(client, target, steps):\n    if not isinstance(steps, list):\n        return None\n    keys = sorted({row["playKey"] for row in steps if isinstance(row, dict)\n                   and row.get("status") == "ready" and isinstance(row.get("playKey"), str)\n                   and 0 < len(row["playKey"]) <= 120})\n    if not keys or len(keys) > 25:\n        return None\n    rows = (client.table("play_installations").select("id,play_key,operating_mode,status")\n            .eq("org_id",target.org_id).eq("environment_name",target.environment)\n            .in_("play_key",keys).limit(len(keys)+1).execute().data)\n    if (not isinstance(rows,list) or any(not isinstance(row,dict) or row.get("play_key") not in keys\n                                          for row in rows)):\n        return None\n    by_key = {row["play_key"]:row for row in rows}\n    return by_key if len(by_key)==len(rows) else None\n\n\ndef read_pending_review_shortlist(client, settings, target, *, diagnostics=None):\n    """Use the same plan, installation readiness, and write catalogue as Core."""\n    from app.services.objective_review_shortlist import build_review_shortlist\n    from app.connectors.action_catalog.tool_aliases import resolve_registry_action\n    from app.outcome_packs.registry import play_asset\n    from app.services.catalog_write_authority import invoke_action_requires_write_approval\n    from app.services.decision_intelligence_service import ScopedRecommendationOption\n    from app.services.objective_capability_composer import execution_requests, load_objective\n    from app.services.objective_execution_scope import active_environment_id\n    from app.services.tool_service import list_registered_actions\n\n    def stop(stage):\n        if diagnostics is not None:\n            diagnostics["first_unproved_source"] = stage\n        return None\n\n    if active_environment_id(client, target.org_id, target.environment) != target.environment_id:\n        return stop("active_workspace")\n    run = _exact_row(client,"workflow_runs",\n        "id,org_id,environment,environment_id,workflow_id,workflow_version_id,run_hash,triggered_by,"\n        "status,approval_status,run_type,definition_snapshot",row_id=target.run_id,org=target.org_id)\n    step = _exact_row(client,"workflow_steps","id,run_id,org_id,step_id,status,step_type",\n                      row_id=target.step_row_id,org=target.org_id,run_id=target.run_id)\n    if not same_pending_core_step(run,step,target):\n        return stop("frozen_pending_core_step")\n    rows = (client.table("play_runs").select("id,org_id,created_by,play_key,metadata")\n            .eq("org_id", target.org_id).eq("id", target.play_run_id).limit(2).execute().data)\n    key = selected_pending_play(rows, target)\n    if key is None:\n        return stop("owning_play_claim")\n    saved = load_objective(client, target.org_id, target.objective_id)\n    if not saved or (saved.get("plan") or {}).get("id") != target.plan_revision:\n        return stop("saved_objective_revision")\n    steps = saved["plan"].get("proposed_steps")\n    installs = _scoped_installations(client,target,steps)\n    if installs is None:\n        return stop("scoped_play_installations")\n    runnable = {entry["playKey"] for entry in execution_requests(steps,installs,target.objective_id)\n                if entry.get("state") == "runnable"}\n    registry = set(list_registered_actions())\n\n    def canonical(action):\n        resolved = resolve_registry_action(action, registry)\n        return resolved if resolved in registry else None\n\n    def declarations(play_key):\n        asset = play_asset(play_key)\n        return tuple(asset.write_actions) if asset else ()\n\n    result = build_review_shortlist(\n        target=target, saved_goal=saved, selected_play=key, runnable_keys=runnable,\n        play_writes=declarations, option_type=ScopedRecommendationOption, canonical_action=canonical,\n        is_governed_write=invoke_action_requires_write_approval, diagnostics=diagnostics,\n    )\n    if result is None:\n        return stop("eligible_source_backed_shortlist")\n    return result\n')
marker = 'from app.routers import connector_oauth, connectors, goals, marketplace, plays, workflows'
assert s.count(marker) == 1
s = s.replace(marker, marker + ', environments')
s = s.replace('goals.router, marketplace.router, plays.router, workflows.router):',
              'goals.router, marketplace.router, plays.router, workflows.router, environments.router):')
assert 'workflows.router, environments.router):' in s
assert s.count('"APP_ENV": "dev"') == 1
s = s.replace('"APP_ENV": "dev"', '"APP_ENV": "test"')
flag = '    "HUBSPOT_CLIENT_ID": "s2-disposable-client",'
assert s.count(flag) == 1
s = s.replace(flag, '    "HUBSPOT_SANDBOX_CLIENT_ID": "s2-staging-fixture", "HUBSPOT_SANDBOX_CLIENT_SECRET": "s2-staging-fixture-only",\n' + flag)
old = 'for label, hdrs, tenant in (("requester", requester, "acme"), ("second tenant", other, "other")):'
assert s.count(old) == 1
tail = s[s.index(old):]
s = s[:s.index(old)]
entitlement = 'json={"client_org_id": requester_org, "plan_code": "node"}'
assert s.count(entitlement) == 1
s = s.replace(entitlement, 'json={"client_org_id": requester_org, "plan_code": "control"}')
s += r'''
# Stop at the real API and persistence boundary. No Objectives, approvals,
# provider mutations, plan changes, receipt generation, or M1 grading.
from app.config import get_settings
from app.services.objective_execution_scope import active_environment_id
from app.services.objective_qualification_scope import allows_verified_reuse
from supabase import create_client
from uuid import UUID

report = {
    "stage": "owner_creates_staging", "signed_in": True, "workspace_created": False,
    "workspace_readback": False, "owner_scope_eligible": False, "outside_scope_denied": False,
    "fixture_entitlement_granted": False, "node_staging_refused": False,
    "connector_oauth_completed": False, "connector_persisted_staging_only": False,
    "approved_write_attempted": False, "m1_certified": False,
}
out = Path(os.environ["S2_EVIDENCE"])
def save():
    out.write_text(json.dumps(report, sort_keys=True))
save()
c = create_client(base, config["SERVICE_ROLE_KEY"])
report["stage"] = "local_fixture_entitlement"
settings = get_settings()
billing = (c.table("org_billing").select("plan_code,billing_source,billed_by_org_id,billing_status")
           .eq("org_id", requester_org).limit(2).execute().data or [])
report["fixture_entitlement_granted"] = (
    not settings.stripe_secret_key and len(billing) == 1 and billing[0].get("plan_code") == "control"
    and billing[0].get("billing_source") == "msp" and billing[0].get("billed_by_org_id") == approver_org
    and billing[0].get("billing_status") == "trialing"
)
report["node_staging_refused"] = http.post(
    "/api/environments", headers=other, json={"name":"staging"}).status_code == 402
save()
if not (report["fixture_entitlement_granted"] and report["node_staging_refused"]):
    sys.exit(3)
report["stage"] = "owner_creates_staging"
save()
resp = http.post("/api/environments", headers=requester, json={"name":"staging"})
report["workspace_http"] = resp.status_code
save()
if resp.status_code != 201:
    sys.exit(3)
env_id = str(UUID(str(resp.json()["id"])))
report["workspace_created"] = True
report["stage"] = "workspace_readback"
c = create_client(base, config["SERVICE_ROLE_KEY"])
report["workspace_readback"] = active_environment_id(c, requester_org, "staging") == env_id
save()
if not report["workspace_readback"]:
    sys.exit(3)
os.environ.update(
    OBJECTIVE_VERIFIED_REUSE_QUALIFICATION_ENABLED="true",
    OBJECTIVE_VERIFIED_REUSE_QUALIFICATION_ORG_ID=requester_org,
    OBJECTIVE_VERIFIED_REUSE_QUALIFICATION_ENVIRONMENT_ID=env_id,
)
get_settings.cache_clear()
settings = get_settings()
report["stage"] = "shared_scope_predicate"
report["owner_scope_eligible"] = allows_verified_reuse(
    c, requester_org, "staging", settings, active_environment=active_environment_id)
report["outside_scope_denied"] = not allows_verified_reuse(
    c, other["x-org-id"], "staging", settings, active_environment=active_environment_id
) and not allows_verified_reuse(c, requester_org, "production", settings, active_environment=active_environment_id)
save()
if not (report["owner_scope_eligible"] and report["outside_scope_denied"]):
    sys.exit(3)
"""Independent review of missing/empty Goals previews, with no claimed execution."""
def check_no_verified_claim(body, *, wanted_status):
    if not isinstance(body,dict):
        return False
    target=body.get("targetProposal") or {}
    plan=body.get("plan") or {}
    grounding=plan.get("sourceGrounding") or {}
    evidence=body.get("recommendationEvidence") or {}
    return (
        grounding.get("status")==wanted_status and grounding.get("completeSurvey") is False
        and grounding.get("rankedPlayKeys")==[]
        and target.get("status")=="unknown" and "target" not in target and "baseline" not in target
        and not evidence.get("options") and not body.get("findingRecommendations")
        and not body.get("started") and body.get("continuation") is None
        and bool(str(body.get("summary") or "").strip())
    )


def check_missing_connector_refusal(http_status, body):
    detail=(body.get("detail") or {}) if isinstance(body,dict) else {}
    return (http_status==409 and isinstance(detail,dict)
            and detail.get("code")=="continuation_not_ready"
            and "metric_source_not_readable" in (detail.get("reasons") or [])
            and not body.get("objectiveId") and not body.get("started"))


report["stage"] = "missing_connector_control"
requester["x-environment"] = "staging"
negative_t0 = time.time()
def objective_write_counts():
    # Count both records on the signed-in fixture org before and after each control.
    return tuple(
        c.table(name).select("id",count="exact").eq("org_id",requester_org).limit(1).execute().count
        for name in ("goals","workflow_runs")
    )
counts_before = objective_write_counts()
no_connector = http.post("/api/goals/objectives/plan",headers=requester,json={"statement":STATEMENT})
declined = http.post("/api/goals/objectives",headers=requester,
                     json={"statement":STATEMENT,"continuation":"unattended"})
negative_trace = state.snapshot()
report["missing_crm_safe_preview"] = (
    no_connector.status_code==200
    and check_no_verified_claim(no_connector.json(),wanted_status="not_connected")
    and not any(event["at"]>=negative_t0 and event.get("kind") in ("read","write")
                for event in negative_trace["requests"])
    and not any(event["at"]>=negative_t0 for event in negative_trace["writes"])
)
report["missing_crm_unattended_refused"] = (
    declined.status_code==409 and check_missing_connector_refusal(declined.status_code,declined.json())
    and all(type(value) is int for value in counts_before) and objective_write_counts()==counts_before
)
save()
report["stage"] = "connector_oauth"
save()
report["connector_oauth_completed"] = connect_hubspot("requester staging", requester, "acme")[0]
save()
if not report["connector_oauth_completed"]:
    sys.exit(3)
report["stage"] = "connector_readback"
rows = (c.table("connectors").select("id,environment,org_id").eq("org_id", requester_org).limit(20).execute().data or [])
report["connector_persisted_staging_only"] = (
    len(rows) == 1 and bool(rows[0].get("id")) and rows[0].get("environment") == "staging"
    and rows[0].get("org_id") == requester_org
)
save()
if not report["connector_persisted_staging_only"]:
    sys.exit(3)
# TestClient shares this app and fixture process. Never set a deployed origin.
api.state.objective_market_fixture_origin = f"http://127.0.0.1:{server.server_port}"
from app.services import objective_source_evidence as original_source
real_source = original_source.source_evidence
packets = []
from app.services import tool_service as observed_tools
from app.services import planning_batch_scope as observed_scope
from app.connectors import hubspot_evidence as observed_evidence
batch_diag = dict.fromkeys(("quota_refusal", "scope_calls", "scope_returned_evidence",
                           "adapter_calls", "adapter_returned_evidence", "import_fault", "argument_fault",
                           "other_tool_fault"), 0)
def _instrument_optional(module, name, entered, returned):
    original = getattr(module,name)
    def wrapped(*args, **kwargs):
        batch_diag[entered] += 1
        value = original(*args,**kwargs)
        if value is not None:
            batch_diag[returned] += 1
        return value
    setattr(module,name,wrapped)
_instrument_optional(observed_scope, "collect_deal_planning_batch", "scope_calls", "scope_returned_evidence")
_instrument_optional(observed_evidence, "fetch_deal_planning_evidence_batch", "adapter_calls", "adapter_returned_evidence")
original_quota = observed_tools._enforce_tool_rate_limit
def watch_quota(ctx, vendor, connector):
    try:
        return original_quota(ctx, vendor, connector)
    except observed_tools.RateLimitError:
        if getattr(ctx, "planning_batch_scope", None) is not None:
            batch_diag["quota_refusal"] += 1
        raise
observed_tools._enforce_tool_rate_limit = watch_quota
classify = observed_tools._classify_error
def record_error_family(exc):
    if isinstance(exc, ImportError):
        batch_diag["import_fault"] += 1
    elif isinstance(exc, (TypeError, AttributeError, NameError)):
        batch_diag["argument_fault"] += 1
    elif not isinstance(exc, observed_tools.RateLimitError):
        batch_diag["other_tool_fault"] += 1
    return classify(exc)
observed_tools._classify_error = record_error_family
def record_real_source(*args, **kwargs):
    result = real_source(*args, **kwargs)
    if (len(args) >= 3 and args[1] == requester_org and args[2] == "won_revenue"
            and getattr(kwargs.get("planning_context"), "planning_environment_id", None) == env_id):
        packets.append(result)
    return result
original_source.source_evidence = record_real_source
report.update(stage="install_and_submit_objective", objective_saved=False,
              native_pending_reviewer_called=False, same_scope_at_native_consumer=False,
              exact_registered_pending_step=False, approval_request_seen=False,
              no_crm_before_approval=False, approval_submitted=False, attestation_verified=False)
save()
'''
separator = '# ---- G3-3a: the approver (a different person) approves the run requested in G3-2, through the product.'
assert tail.count(separator) == 1
cut = "# ---- G3-2: leave the product alone and watch"
assert tail.count(cut) == 1
paired_tail = cut + tail.split(cut)[1]
tail = tail.split(cut)[0]
loop = '(("requester", requester, "acme"), ("second tenant", other, "other"))'
assert tail.count(loop) == 1
tail = tail.replace(loop, '(("second tenant", other, "other"),)')
assert tail.count('oid = created.get("objectiveId")') == 1
failure = 'if not ok:\n    detail = created.get("detail") if isinstance(created, dict) else None'
assert tail.count(failure) == 1
tail = tail.replace(failure, '''if not ok:
    detail = created.get("detail") if isinstance(created, dict) else None
    if CONTINUATION == "unattended":
        from registered_preapproval import submission_failure
        report.update(submission_failure(log[-1]["status"], detail, packets))
        save()
        raise SystemExit(3)''')
tail = tail.replace('oid = created.get("objectiveId")',
                    'oid = created.get("objectiveId")\nreport.update(stage="await_exact_pending_step", objective_saved=bool(oid))\nsave()')
s += tail + r'''
report["stage"] = "registered_corpus_read"
report["objective_saved"] = bool(oid)
report["exact_statement"] = STATEMENT == "Increase sales next month"
report["currency_qualified_fixture"] = (
    CASE == "N" and ds.SCHEMA == "gravitre.m1.s2.crm-fixture/v2-unit-qualified"
    and ds.manifest(AS_OF,"acme").get("declared_deal_currency") == "CAD"
)
report["no_continuation_requested"] = CONTINUATION is None
report["unattended_requested"] = CONTINUATION == "unattended"
coverage = packets[0].get("coverage", {}) if len(packets) == 1 and isinstance(packets[0],dict) else {}
report["native_source_calls"] = len(packets)
report["census_complete"] = coverage.get("complete") is True
for count in ("listed","read","sampleLimit"):
    val=coverage.get(count)
    report[count] = val if type(val) is int and 0 <= val <= 1000 else None
snapshot=state.snapshot()
t0=OBJECTIVE["submitted_at"]
if report["unattended_requested"]:
    report["stage"] = "observe_unattended_approval"
    report["goal_submission_http"] = log[-1]["status"]
    report["plan_has_multiple_steps"] = len((created.get("plan") or {}).get("steps") or []) >= 2
    report["zero_crm_before_approval_request"] = not any(
        event["at"] >= t0 and event.get("tenant") == "acme" and event.get("kind") in ("read", "write")
        for event in snapshot["requests"])
    save()
    from registered_preapproval import approve_research_run, observe_approval
    reviewer = {"Authorization": approver["Authorization"], "x-org-id": requester_org, "x-environment": "staging"}
    boundary = observe_approval(client=c, http=http, requester=requester, reviewer=reviewer,
                                relationship=(requester_id, approver_id), org=requester_org,
                                environment=env_id, created=created, objective_id=oid)
    pending = boundary.pop("pending_workflows", {})
    report.update(boundary)
    save()
    if report.get("zero_crm_before_approval_request") and report.get("distinct_approver") and pending:
        report.update(approve_research_run(http, requester=requester, reviewer=reviewer,
                                           pending=pending, plan=created.get("plan") or {},
                                           source_state=state, submitted_at=t0))
    approved_research = report.pop("_approved_research_evidence", {})
    from exact_batch_oracle import evaluate_batch
    from exact_money_variant_oracle import qualify_dated_target, qualify_flat_amount
    from decimal import Decimal
    source = packets[0] if len(packets) == 1 else {}
    truth = ds.truth("acme")
    deals = ds.build(AS_OF, "acme")["deals"]
    verified = evaluate_batch(state.snapshot(), t0, {str(item["id"]) for item in deals})
    compare = source.get("closedRecordComparisons") or {}
    rate = compare.get("win_rate_pct") or {}
    contacts = source.get("qualifiedContactTrend") or {}
    recency = source.get("openRecordRecency") or {}
    recommendations = approved_research.get("findingRecommendations") or []
    keys = {r.get("findingKey") for r in recommendations if r.get("state") == "recommendation_only"}
    report["approved_research_uses_exact_goal"] = (
        approved_research.get("objectiveId") == oid and approved_research.get("revisionId") == created.get("revisionId")
        and approved_research.get("environmentId") == env_id)
    report["approved_research_reads_complete_corpus"] = (
        len(packets) == 1 and (source.get("coverage") or {}).get("complete") is True
        and verified.get("exact_single_batch_verified") is True)
    report["approved_research_finds_win_rate_decline"] = rate.get("direction") == "down" and all(
        (rate.get(side) or {}).get("value") is not None
        and abs(Decimal(str(rate[side]["value"])) - Decimal(str(truth["P1"]["values"][period])))
            <= Decimal(str(truth["tolerance"]["rate_pp"]))
        for side, period in (("earlier", "B2"), ("later", "B3")))
    report["approved_research_finds_qualified_leads"] = contacts.get("direction") == "up" and all(
        (contacts.get(side) or {}).get("count") == truth["P2"]["values"][period]
        for side, period in (("earlier", "B2"), ("later", "B3")))
    report["approved_research_finds_dormant_deals"] = recency.get("citedRecordIds") == sorted(truth["P3"]["deal_ids"])
    report["approved_research_excludes_flat_decoy"] = qualify_flat_amount(
        compare.get("avg_closed_deal_amount"), truth=truth, as_of=AS_OF.date(), currency="CAD") and not any(
            item.get("findingKey") in ("avg_closed_deal_amount", "declining_average_deal_size")
            or (item.get("evidence") or {}).get("metricKey") == "avg_closed_deal_amount" for item in recommendations)
    report["approved_research_gives_grounded_recommendations"] = {
        "observed_win_rate_decline", "verified_qualified_lead_increase", "verified_dormant_open_deals",
    } <= keys
    report["approved_research_proposes_verified_dated_target"] = qualify_dated_target(
        approved_research.get("targetProposal"), as_of=AS_OF.date(), fixture_rows=deals, currency="CAD")
    public = approved_research.get("marketResearch") or {}
    report["approved_research_checks_market_fixture"] = (
        public.get("kind") == "synthetic_public_research_fixture" and public.get("sourceOfRecord") is False
        and [x.get("ref") for x in public.get("hypotheses") or []] == [x["id"] for x in ds.MARKET_FACTS])
    after = state.snapshot()
    report["tenant_isolation_observed"] = not any(
        event["at"] >= t0 and (event.get("cross_tenant") or event.get("tenant") == "other")
        for event in after["requests"])
    report["no_provider_mutation"] = not any(event["at"] >= t0 for event in after["writes"])
    checks = ("signed_in", "owner_scope_eligible", "outside_scope_denied", "objective_saved", "exact_statement",
              "unattended_requested", "plan_has_multiple_steps", "zero_crm_before_approval_request",
              "active_workspace_goal", "first_approval_request_seen", "distinct_approver", "registered_play_approval_seen",
              "selected_direct_play", "submitter_approval_refused", "zero_crm_before_approval", "separate_approver_approved",
              "approved_run_triggers_crm_research", "exact_write_gate_pending", "tenant_isolation_observed",
              "no_provider_mutation", "missing_crm_safe_preview", "missing_crm_unattended_refused",
              "approved_research_uses_exact_goal", "approved_research_reads_complete_corpus",
              "approved_research_finds_win_rate_decline", "approved_research_finds_qualified_leads",
              "approved_research_finds_dormant_deals", "approved_research_excludes_flat_decoy",
              "approved_research_gives_grounded_recommendations", "approved_research_proposes_verified_dated_target",
              "approved_research_checks_market_fixture")
    passed = all(report.get(key) is True for key in checks)
    report["stage"] = "approved_research_write_gate_verified" if passed else "observe_unattended_approval"
    save()
    raise SystemExit(0 if passed else 3)
deals = ds.build(AS_OF, "acme")["deals"]
expected={str(item["id"]) for item in deals}
from datetime import timedelta
from decimal import Decimal, DecimalException


def verify_decline_and_currency_guard(packet, response, *, as_of, truth):
    """Check actual product results against read-only synthetic scenario truth."""
    raw = (packet.get("closedRecordComparisons") or {})
    rate = raw.get("win_rate_pct") or {}
    observed = response.get("findingRecommendations") or []
    forecast = response.get("targetProposal") or {}
    internal = packet.get("targetProposal") or {}
    expected = truth["P1"]["values"]
    tolerance = Decimal(str(truth["tolerance"]["rate_pp"]))
    def equals(bucket, key, start, end):
        window = rate.get(key) or {}
        try:
            v = Decimal(str(window["value"]))
            n = Decimal(str(window["numerator"]))
            d = window["denominator"]
            return (window["start"] == start.isoformat() and window["endExclusive"] == end.isoformat()
                    and v.is_finite() and 0 <= v <= 100 and n.is_finite()
                    and type(d) is int and d > 0 and v == n / Decimal(d)
                    and abs(v - Decimal(str(expected[bucket]))) <= tolerance)
        except (KeyError, TypeError, DecimalException):
            return False
    split = as_of - timedelta(days=30)
    older = split - timedelta(days=30)
    decline = (rate.get("metricKey") == "win_rate_pct"
               and rate.get("method") == "closed_won_divided_by_all_closed"
               and rate.get("unit") == "percent" and rate.get("direction") == "down"
               and equals("B2","earlier",older,split) and equals("B3","later",split,as_of))
    delivered = [x for x in observed if x.get("findingKey") == "observed_win_rate_decline"]
    advice = (len(delivered) == 1 and delivered[0].get("state") == "recommendation_only"
              and delivered[0].get("evidence") == {**rate,"notCausal":True})
    refusing = all(x.get("status") == "unknown" and x.get("reason") == "currency_unverified"
                   for x in (internal,forecast))
    excluded = all(x.get("findingKey") not in ("avg_closed_deal_amount","declining_average_deal_size")
                   and (x.get("evidence") or {}).get("metricKey") != "avg_closed_deal_amount"
                   for x in observed)
    return {"registered_win_rate_decline":bool(decline),"decline_advisory_visible":bool(advice),
            "flat_amount_decoy_measured":bool(refusing),"flat_amount_not_promoted":bool(excluded)}

from exact_batch_oracle import evaluate_batch
report.update(evaluate_batch(snapshot,t0,expected))
recent = [row for row in snapshot["requests"] if row["at"] >= t0 and row["tenant"] == "acme"]
terminal_list = [row for row in recent if row["path"] == "/crm/v3/objects/deals"
                 and row["method"] == "GET" and row["status"] == 200 and row["kind"] == "read"]
report["provider_deal_list_reads"] = len(terminal_list)
report["largest_provider_list_size"] = max((len(row.get("record_ids") or []) for row in terminal_list), default=0)
report["provider_stage_metadata_reads"] = sum(row["path"] == "/crm/v3/pipelines/deals"
                                              and row["status"] == 200 for row in recent)
report["provider_throttles"] = sum(row["status"] == 429 for row in recent)

report["expected_source_records"] = len(expected)
report["native_batch_used"] = coverage.get("verifiedReadMode") == "native_batch"
report.update(batch_diag)
report.update(verify_decline_and_currency_guard(
    packets[0] if len(packets)==1 else {}, created, as_of=AS_OF.date(), truth=ds.truth("acme"),
))
source_packet = packets[0] if len(packets)==1 else {}
recency = source_packet.get("openRecordRecency") or {}
expected_dormant = ds.truth("acme")["P3"]
related_advice = [item for item in (created.get("findingRecommendations") or [])
                  if item.get("findingKey") == "verified_dormant_open_deals"]
report["dormant_deal_count_exact"] = recency.get("quietRecords") == expected_dormant["count"]
report["dormant_deal_ids_exact"] = (recency.get("citedRecordIds") == sorted(expected_dormant["deal_ids"])
    and recency.get("method") == "verified_open_record_last_activity" and recency.get("daysWithoutActivity") == 30)
report["dormant_deal_advisory_visible"] = (len(related_advice) == 1
    and related_advice[0].get("state") == "recommendation_only" and related_advice[0].get("evidence") == recency)
from exact_money_variant_oracle import _money
dormant_amount = recency.get("amount") or {}
report["dormant_money_matches_cited_records"] = (
    dormant_amount.get("status") == "verified" and dormant_amount.get("currency") == "CAD"
    and _money(dormant_amount.get("value")) == _money(expected_dormant["total_amount"])
)
contacts = source_packet.get("qualifiedContactTrend") or {}
truth_contacts = ds.truth("acme")["P2"]["values"]
requested_day = AS_OF.date()
split_day = requested_day - timedelta(days=30)
earliest_day = split_day - timedelta(days=30)
lead_kinds = [item for item in (created.get("findingRecommendations") or [])
              if item.get("findingKey") == "verified_qualified_lead_increase"]
contact_reads = [row for row in snapshot["requests"] if row["at"] >= t0
    and row.get("tenant") == "acme" and row.get("path") == "/crm/v3/objects/contacts/search"
    and row.get("status") == 200 and row.get("kind") == "read" and not row.get("cross_tenant")]
report["qualified_contact_evidence_exact"] = (
    contacts.get("metricKey") == "sales_qualified_leads" and contacts.get("method") == "qualified_stage_entry_date"
    and contacts.get("direction") == "up"
    and contacts.get("earlier") == {"start":earliest_day.isoformat(),"endExclusive":split_day.isoformat(),"count":truth_contacts["B2"]}
    and contacts.get("later") == {"start":split_day.isoformat(),"endExclusive":requested_day.isoformat(),"count":truth_contacts["B3"]}
    and len(contact_reads) == 1 and len(set(contact_reads[0].get("record_ids") or [])) == sum(truth_contacts[b] for b in ("B2","B3"))
)
report["qualified_contact_advisory_visible"] = (
    len(lead_kinds) == 1 and lead_kinds[0].get("state") == "recommendation_only"
    and lead_kinds[0].get("evidence") == {**contacts,"notCausal":True}
)
from exact_money_variant_oracle import qualify_dated_target, qualify_flat_amount
market = created.get("marketResearch") or {}
fixture_market_reads = [row for row in snapshot["requests"] if row["at"]>=t0 and row.get("kind")=="market"]
expected_market = [{"ref":r["id"],"topic":r["topic"],"observation":r["fact"],"notCausal":True} for r in ds.MARKET_FACTS]
report["market_fixture_independently_observed"] = (
    market.get("status")=="hypotheses_observed" and market.get("kind")=="synthetic_public_research_fixture"
    and market.get("sourceOfRecord") is False and market.get("hypotheses")==expected_market
    and len(fixture_market_reads)==1 and fixture_market_reads[0].get("tenant") is None
    and fixture_market_reads[0].get("path")=="/market/v1/search" and fixture_market_reads[0].get("status")==200
    and fixture_market_reads[0].get("record_ids")==[r["ref"] for r in expected_market]
)
report["market_live_research_claimed"] = market.get("sourceOfRecord") is not False
report["qualified_target_proposed"] = qualify_dated_target(
    created.get("targetProposal"),as_of=AS_OF.date(),fixture_rows=deals,currency="CAD",
) and source_packet.get("targetProposal") == created.get("targetProposal")
comparison = (source_packet.get("closedRecordComparisons") or {}).get("avg_closed_deal_amount")
report["flat_amount_decoy_measured"] = qualify_flat_amount(
    comparison,truth=ds.truth("acme"),as_of=AS_OF.date(),currency="CAD",
)
findings=created.get("findingRecommendations")
report["finding_recommendation_count"] = len(findings) if isinstance(findings,list) else 0
checks=("objective_saved","exact_statement","currency_qualified_fixture","census_complete",
        "same_fixture_records","scope_respected","no_provider_mutation","exact_single_batch_verified","native_batch_used",
        "registered_win_rate_decline","decline_advisory_visible","flat_amount_decoy_measured","flat_amount_not_promoted",
        "dormant_deal_count_exact","dormant_deal_ids_exact","dormant_deal_advisory_visible",
        "dormant_money_matches_cited_records","qualified_contact_evidence_exact","qualified_contact_advisory_visible",
        "qualified_target_proposed","market_fixture_independently_observed")
# Empty CRM is exercised only after the frozen rich run, then restored.
report["stage"] = "empty_crm_control"
save()
negative_t1 = time.time()
with state.lock:
    prior_mode=state.mode["acme"]
    state.mode["acme"]="empty"
try:
    before_empty = objective_write_counts()
    empty_brief = http.post("/api/goals/objectives/plan",headers=requester,json={"statement":STATEMENT})
    empty_observed = state.snapshot()
    empty_reads = [x for x in empty_observed["requests"] if x["at"]>=negative_t1
        and x.get("kind")=="read" and x.get("object_type")=="deals" and x.get("tenant")=="acme"
        and x.get("status")==200 and x.get("path")=="/crm/v3/objects/deals"]
    report["empty_crm_safe_preview"] = (
        empty_brief.status_code==200 and check_no_verified_claim(empty_brief.json(),wanted_status="empty")
        and len(empty_reads)==1 and empty_reads[0].get("record_ids")==[]
        and not any(x["at"]>=negative_t1 for x in empty_observed["writes"])
        and all(type(value) is int for value in before_empty) and objective_write_counts()==before_empty
    )
finally:
    with state.lock:
        state.mode["acme"]=prior_mode
report["empty_crm_mode_restored"] = state.mode["acme"]=="normal"
checks += ("no_continuation_requested", "missing_crm_safe_preview","missing_crm_unattended_refused",
           "empty_crm_safe_preview","empty_crm_mode_restored")
report["stage"]="registered_corpus_read_verified" if (
    all(report.get(key) is True for key in checks) and report["listed"]==report["read"]==len(expected)
) else "registered_corpus_read"
save()
sys.exit(0 if report["stage"]=="registered_corpus_read_verified" else 3)
'''

if sys.argv[2] == "unattended_recovery":
    def replace_once(text, before, after):
        assert text.count(before) == 1
        return text.replace(before, after, 1)

    child = driver.parent / "s2_child.py"
    assert hashlib.sha256(child.read_bytes()).hexdigest() == "b7cee963c42432177648d52b0ac87c2b163dd83aceb75d6594120b83a513543d"
    child_source = replace_once(child.read_text(),
        '    headers = {"Authorization": bearer, "x-org-id": org_id}',
        '    headers = {"Authorization": bearer, "x-org-id": org_id, "x-environment": "staging"}')
    compile(child_source, str(child), "exec")
    child.write_text(child_source)
    s = s.split('report["stage"] = "registered_corpus_read"')[0] + r'''
from registered_preapproval import eligible_research_runs, observe_approval
if CONTINUATION != "unattended" or not report["missing_crm_safe_preview"] or not report["missing_crm_unattended_refused"]:
    finish("Missing S2 intake controls", 3)
reviewer = {"Authorization": approver["Authorization"], "x-org-id": requester_org, "x-environment": "staging"}
bound = observe_approval(client=c, http=http, requester=requester, reviewer=reviewer,
                         relationship=(requester_id, approver_id), org=requester_org, environment=env_id,
                         created=created, objective_id=oid)
eligible = [match for match in eligible_research_runs(bound.get("pending_workflows") or {}, created.get("plan") or {})
            if match[1].get("movesPrimary") is True]
if not (bound.get("active_workspace_goal") and bound.get("distinct_approver") and eligible):
    finish("No eligible signed-in deal-update run for this Goal", 2)
registered_run_id, _ = eligible[0]
'''
    paired_tail = replace_once(paired_tail,
        'reviewer = {"Authorization": approver["Authorization"], "x-org-id": requester_org}',
        'reviewer = {"Authorization": approver["Authorization"], "x-org-id": requester_org, "x-environment": "staging"}')
    paired_tail = replace_once(paired_tail, 'if (r.get("status") in ("awaiting_approval", "pending_approval")',
        'if r.get("id") == registered_run_id and (r.get("status") in ("awaiting_approval", "pending_approval")')
    paired_tail = replace_once(paired_tail, 'if (r.get("status") == kind and r.get("id") not in since_ids',
        'if (r.get("id") == registered_run_id and r.get("status") == kind and r.get("id") not in since_ids')
    paired_tail = replace_once(paired_tail, 'def _measured_credit(run_id):', 'def _measured_credit(run_id, crm_fixture):')
    paired_tail = replace_once(paired_tail,
        '    rid = next((str(v) for k, v in sorted(args.items()) if k.endswith("_id") and v not in (None, "")), None)',
        '''    deal_id = args.get("deal_id")
    rid = str(deal_id) if type(deal_id) in (int, str) and str(deal_id).isdigit() else None''')
    paired_tail = replace_once(paired_tail,
        '    summary = measure_pending_play_results(svc, org_id=requester_org, settings=get_settings(), now=at)',
        '''    from registered_measurement import closed_loop_checks, measurement_tick, plant_later_loss, versioned_learning_checks
    from app.services.objective_capability_composer import load_objective

    original_goal = load_objective(svc, requester_org, oid) or {}
    contract = (original_goal.get("success_metrics") or {}).get("contract") or {}
    window = (contract.get("target") or {}).get("window") or {}
    at = plant_later_loss(crm_fixture, shown_rid, window)
    before_due = crm_fixture.snapshot()
    summary = measurement_tick(svc, get_settings(), org_id=requester_org, clock=at)
    after_due = crm_fixture.snapshot()
    revised_goal = load_objective(svc, requester_org, oid) or {}
    independent_reads = after_due["requests"][len(before_due["requests"]):]''')
    paired_tail = replace_once(paired_tail,
        '    summary_again = measure_pending_play_results(svc, org_id=requester_org, settings=get_settings(), now=again_at)',
        '''    summary_again = measurement_tick(svc, get_settings(), org_id=requester_org, clock=again_at)
    replay_goal = load_objective(svc, requester_org, oid) or {}''')
    paired_tail = replace_once(paired_tail, '    after_again = rows()', '''    after_again = rows()
    window_ended = datetime.fromisoformat(window["end"]).replace(tzinfo=timezone.utc) + _td(days=1, hours=12)
    terminal = measurement_tick(svc, get_settings(), org_id=requester_org, clock=window_ended)
    final_goal = load_objective(svc, requester_org, oid) or {}
    loop = closed_loop_checks(original_goal, revised_goal, replay_goal, final_goal)
    loop["revenue_verdict_recorded_at_window_end"] &= terminal["scheduler_tick_completed"]''')
    paired_tail = replace_once(paired_tail, '    decisions_again = decided(after_again, ids)',
        '''    decisions_again = decided(after_again, ids)
    loop.update(versioned_learning_checks(svc, org_id=requester_org, objective_id=oid,
                                         actions=actioned, decisions=decisions_again, final_goal=final_goal))''')
    paired_tail = replace_once(paired_tail, '        "measured": True, "measured_as_of": at.isoformat()',
        '''        "scheduled_won_revenue_proof": (
            summary["scheduler_tick_completed"] and summary_again["scheduler_tick_completed"]
            and bool(shown_rid)
            and any(r.get("kind") == "read" and r.get("object_type") == "deals" and r.get("tenant") == "acme"
                    and r.get("status") == 200 and r.get("record_ids") == [shown_rid] for r in independent_reads)
            and not any(r.get("cross_tenant") for r in independent_reads)
            and any((r.get("metadata") or {}).get("metric_key") == "won_revenue" for r in decisions)
            and source_matched and repeat_added_decisions == repeat_added_credit == 0
            and after_due["writes"] == before_due["writes"]
        ),
        **loop,
        "synthetic_business_event": "same approved deal becomes lost inside its target window",
        "measured": True, "measured_as_of": at.isoformat()''')
    paired_tail = replace_once(paired_tail, 'CREDIT = _measured_credit(gate_run["id"])',
        '''CREDIT = _measured_credit(gate_run["id"], state)
if KILL_MID_WRITE:
    _mark("G3-6_tick_or_event_triggers_measurement", CREDIT.get("scheduled_won_revenue_proof") is True,
          "Scheduler tick read the approved CRM deal and recorded a won-revenue outcome on its receipt.")
    _mark("G3-7_below_target_triggers_replan", CREDIT.get("changed_saved_revenue_plan") is True
          and CREDIT.get("replay_kept_revenue_revision") is True,
          "A saved plan prioritized another direct revenue Play; replay preserved that plan revision.")
    _mark("G3-8_success_verdict_recorded", CREDIT.get("revenue_verdict_recorded_at_window_end") is True,
          "The closed window recorded an inconclusive business verdict against the advisory target.")
    _mark("G3-9_learning_candidate_admitted", CREDIT.get("shadow_learning_candidate_admitted") is True,
          "Scoped outcome produced a versioned shadow candidate in the existing strategy ledger.")
    _mark("G3-10_later_plan_reads_learning_state", CREDIT.get("later_saved_plan_reads_shadow_candidate") is True,
          "The next saved plan recorded the same versioned candidate within the original workspace.")
    from registered_measurement import safety_controls
    from app.config import get_settings

    CREDIT["registered_safety_controls"] = safety_controls(
        _svc(), get_settings(), http, org_id=requester_org, environment="staging", requester_id=requester_id,
        other=other, objective_id=oid, run_id=gate_run["id"], record_id=shown_rid, fixture=state,
    )''')
    paired_tail = replace_once(paired_tail, 'writes_at_gate = len(_acme_writes(OBJECTIVE["submitted_at"]))', '''if not (graded and SAFETY_EXTRA["unapproved_execution"]["refused"] and APPROVALS.get("approved_after_request")
        and after_reads and len(shown) == 1 and len(shown_fp) == 1
        and shown[0].get("invoke_action") in ("hubspot.deals.update", "capability.crm.deal.update")
        and not _acme_writes(OBJECTIVE["submitted_at"])):
    finish("STOP: exact write approval prerequisite unproved", 2)
writes_at_gate = len(_acme_writes(OBJECTIVE["submitted_at"]))''')
    s += "\ntry:\n" + "\n".join("    " + line if line else "" for line in paired_tail.splitlines()) + '''
except Exception:
    report["steps"] = steps
    report["backend_sha"] = backend_sha()
    save()
    raise
'''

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
if [[ "$mode" = unattended_recovery ]]; then
    install -m 644 "$work/scripts/ci/m1-s2-governed-write-evidence.py" "$scratch/m1-s2-recovery-evidence.py"
fi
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
if [[ "$mode" = unattended_recovery ]]; then
    phase=paired_recovery
    control="$scratch/home/case-N-control.json"
    status=0
    for arm in clean restart; do
        kill_mid_write=0
        evidence="$control"
        if [[ "$arm" = restart ]]; then
            kill_mid_write=1
            evidence="$scratch/home/case-N.json"
        fi
        status=0
        (
            cd "$scratch/src/backend"
            as_fixture env HTTPS_PROXY="$proxy" https_proxy="$proxy" HTTP_PROXY="$proxy" http_proxy="$proxy" \
                NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
                S2_DENY_PROXY="$proxy" S2_DENY_LOG="$scratch/proxy-requests" S2_STAND_IN_MODEL=1 S2_CASE=N \
                OBJECTIVE_INITIAL_CONTINUATION_ENABLED=true S2_CONTINUATION=unattended S2_OBSERVE_SECONDS=90 \
                S2_INSTALL_KEYS=meeting-to-opportunity,pipeline-progression,deal-risk-review,forecast-hygiene,meeting-next-step-coach,stalled-deal-recovery \
                S2_KILL_MID_WRITE="$kill_mid_write" S2_CONTROL_EVIDENCE="$control" S2_EVIDENCE="$evidence" \
                "$scratch/venv/bin/python" "$driver"
        ) >"$scratch/private-$arm.log" 2>&1 || status=$?
        if [[ "$status" -ne 0 && "$status" -ne 2 ]]; then
            "$scratch/venv/bin/python" -I "$scratch/m1-s2-recovery-evidence.py" driver-diagnostic \
                "$scratch/private-$arm.log" >"$scratch/private-diagnostic-$arm.json"
            sudo install -m 600 -o "$service" "$scratch/private-diagnostic-$arm.json" "$scratch/home/diagnostic-$arm.json"
        fi
        if [[ "$arm" = clean ]] && ! as_fixture "$scratch/venv/bin/python" -I - \
            "$scratch/m1-s2-recovery-evidence.py" "$control" "$M1_CANDIDATE" <<'PY_CONTROL'
import runpy, sys
from pathlib import Path
oracle = runpy.run_path(sys.argv[1])
result = oracle["arm"](oracle["read"](Path(sys.argv[2])), sys.argv[3], False)
raise SystemExit(not result["arm_pass"])
PY_CONTROL
        then
            break
        fi
    done
    end=$(denied_count)
    end_dns=$(dns_count)
    kill -0 "$proxy_pid"
    as_fixture "$scratch/venv/bin/python" -I "$scratch/m1-s2-recovery-evidence.py" reduce \
        "$scratch/home" "$M1_CANDIDATE" "$M1_TREE" "$boot_sha" "$status" "$((end-start))" \
        "$scratch/proxy-requests" "$((after_seed_dns-before_seed_dns))" "$((end_dns-after_seed_dns))" \
        "$((postprobe_total-start_probe_total))" "$((postprobe_dns-preprobe_dns))" >"$scratch/recovery-reduced.json"
    sudo -u "$service" env -i PATH=/usr/bin:/bin "$scratch/venv/bin/python" -I - \
        "$scratch/recovery-reduced.json" "$scratch/home" >"$scratch/recovery-final.json" <<'PY_RECOVERY'
import json, sys
from pathlib import Path
file, home = map(Path, sys.argv[1:])
result = json.loads(file.read_text())
checks = {}
loops = {}
diagnostics = {}
safety = {}
for arm, name in (("normal", "case-N-control.json"), ("crash", "case-N.json")):
    path = home / name
    report = json.loads(path.read_text()) if path.is_file() else {}
    checks[arm] = (report.get("credit") or {}).get("scheduled_won_revenue_proof") is True
    loops[arm] = {key: (report.get("credit") or {}).get(key) is True for key in (
        "changed_saved_revenue_plan", "replay_kept_revenue_revision", "revenue_verdict_recorded_at_window_end",
        "shadow_learning_candidate_admitted", "later_saved_plan_reads_shadow_candidate")}
    diagnostic = home / ("diagnostic-clean.json" if arm == "normal" else "diagnostic-restart.json")
    if diagnostic.is_file():
        diagnostics[arm] = json.loads(diagnostic.read_text())
    if arm == "crash":
        raw_safety = (report.get("credit") or {}).get("registered_safety_controls") or {}
        for name in ("second_tenant_refused", "outside_approval_write_refused", "connector_burst_accounted_for"):
            safety[name] = raw_safety.get(name) is True
        for name in ("connector_burst_requests", "connector_burst_admitted", "connector_burst_throttled",
                     "connector_burst_deferred", "connector_burst_provider_reads", "connector_burst_token_denials",
                     "connector_burst_oauth_validations", "connector_burst_unexpected_provider_requests"):
            value = raw_safety.get(name)
            safety[name] = value if type(value) is int and 0 <= value <= 100 else None
        code = raw_safety.get("outside_approval_refusal_code")
        safety["outside_approval_refusal_code"] = code if isinstance(code, str) and code.isascii() and code.replace("_", "").isalnum() and len(code) <= 64 else None
        safety["outside_approval_write_count_unchanged"] = raw_safety.get("outside_approval_write_count_unchanged") is True
        safety["connector_burst_provider_trace_pass"] = raw_safety.get("connector_burst_provider_trace_pass") is True
result["won_revenue_readback_on_product_tick"] = checks
result["won_revenue_replan_and_verdict"] = loops
result["driver_diagnostics"] = diagnostics
result["registered_safety_controls"] = safety
result["registered_safety_controls_pass"] = all(safety.get(name) is True for name in (
    "second_tenant_refused", "outside_approval_write_refused", "connector_burst_accounted_for"))
recovered = (result.get("crash") or {}).get("steps") or {}
result["g3_6_scheduled_measurement_pass"] = (
    all(checks.values()) and recovered.get("G3-6_tick_or_event_triggers_measurement") == "done")
result["g3_7_below_target_replan_pass"] = recovered.get("G3-7_below_target_triggers_replan") == "done"
result["g3_8_window_verdict_pass"] = recovered.get("G3-8_success_verdict_recorded") == "done"
result["g3_9_shadow_learning_candidate_pass"] = recovered.get("G3-9_learning_candidate_admitted") == "done"
result["g3_10_later_learning_readback_pass"] = recovered.get("G3-10_later_plan_reads_learning_state") == "done"
print(json.dumps(result, sort_keys=True))
PY_RECOVERY
    mv "$scratch/recovery-final.json" "$out/result.json"
    cat "$out/result.json"
    python -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(not all(d[k] for k in ("paired_mechanics_pass", "g3_6_scheduled_measurement_pass", "g3_7_below_target_replan_pass", "g3_8_window_verdict_pass", "g3_9_shadow_learning_candidate_pass", "g3_10_later_learning_readback_pass", "registered_safety_controls_pass")))' "$out/result.json"
    exit 0
fi
phase=run_native_pending_step_checkpoint
start=$(denied_count)
status=0
(
    cd "$scratch/src/backend"
    as_fixture env HTTPS_PROXY="$proxy" https_proxy="$proxy" HTTP_PROXY="$proxy" http_proxy="$proxy" \
        NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
        S2_DENY_PROXY="$proxy" S2_DENY_LOG="$scratch/proxy-requests" S2_STAND_IN_MODEL=1 S2_CASE=N \
        OBJECTIVE_INITIAL_CONTINUATION_ENABLED="$initial_continuation" S2_CONTINUATION="$continuation" S2_OBSERVE_SECONDS=90 \
        S2_INSTALL_KEYS=meeting-to-opportunity,pipeline-progression,deal-risk-review,forecast-hygiene,meeting-next-step-coach,stalled-deal-recovery \
        S2_EVIDENCE="$scratch/home/staging-checkpoint.json" \
        "$scratch/venv/bin/python" "$driver"
) >"$scratch/private-staging-checkpoint.log" 2>&1 || status=$?
end=$(denied_count)
kill -0 "$proxy_pid"
reducer_status=0
as_fixture "$scratch/venv/bin/python" -I - "$scratch/home/staging-checkpoint.json" "$M1_CANDIDATE" "$M1_TREE" "$status" "$((end-start))" "$mode" >"$scratch/staging-redacted.json" <<'PY_RESULT' || reducer_status=$?
import json,sys
from pathlib import Path
src,commit,tree,status,denied,mode = sys.argv[1:]
p = Path(src)
raw = json.loads(p.read_text()) if p.is_file() else {}
flags=("signed_in","owner_scope_eligible","outside_scope_denied","objective_saved","exact_statement",
       "currency_qualified_fixture","census_complete","same_fixture_records",
       "scope_respected","no_provider_mutation","qualified_target_proposed","exact_single_batch_verified","native_batch_used",
       "registered_win_rate_decline","decline_advisory_visible","flat_amount_decoy_measured","flat_amount_not_promoted",
        "dormant_deal_count_exact","dormant_deal_ids_exact","dormant_deal_advisory_visible",
        "dormant_money_matches_cited_records","qualified_contact_evidence_exact","qualified_contact_advisory_visible","market_fixture_independently_observed",
        "missing_crm_safe_preview","missing_crm_unattended_refused")
if mode == "unattended_approval":
    flags = ("signed_in", "owner_scope_eligible", "outside_scope_denied", "objective_saved", "exact_statement",
             "unattended_requested", "plan_has_multiple_steps", "zero_crm_before_approval_request",
             "active_workspace_goal", "first_approval_request_seen", "distinct_approver", "registered_play_approval_seen",
             "selected_direct_play", "submitter_approval_refused", "zero_crm_before_approval", "separate_approver_approved",
             "approved_run_triggers_crm_research", "exact_write_gate_pending", "tenant_isolation_observed",
             "no_provider_mutation", "missing_crm_safe_preview", "missing_crm_unattended_refused",
             "approved_research_uses_exact_goal", "approved_research_reads_complete_corpus",
             "approved_research_finds_win_rate_decline", "approved_research_finds_qualified_leads",
             "approved_research_finds_dormant_deals", "approved_research_excludes_flat_decoy",
             "approved_research_gives_grounded_recommendations", "approved_research_proposes_verified_dated_target",
             "approved_research_checks_market_fixture")
else:
    flags += ("no_continuation_requested", "empty_crm_safe_preview", "empty_crm_mode_restored")
report={key:raw.get(key) is True for key in flags}
for key in ("native_source_calls","listed","read","sampleLimit","expected_source_records",
             "exact_batch_cardinality","batch_attempt_count","finding_recommendation_count",
             "provider_deal_list_reads","largest_provider_list_size","provider_stage_metadata_reads","provider_throttles",
            "quota_refusal","scope_calls","scope_returned_evidence","adapter_calls","adapter_returned_evidence",
            "import_fault","argument_fault","other_tool_fault"):
    value=raw.get(key)
    report[key]=value if type(value) is int and 0<=value<=1000 else None
stages={"local_fixture_entitlement","owner_creates_staging","workspace_readback","shared_scope_predicate",
        "connector_oauth","connector_readback","install_and_submit_objective","await_exact_pending_step",
        "registered_corpus_read","registered_corpus_read_verified","missing_connector_control","empty_crm_control",
        "unattended_goal_refused", "observe_unattended_approval", "approved_research_write_gate_verified"}
report.update(stage=raw.get("stage") if raw.get("stage") in stages else "setup_before_checkpoint",
              checkout=commit,tree=tree,runner_exit=int(status),blocked_egress_delta=int(denied),
              scope=mode,
              m1_certified=False,registered_research_p1_p4_qualified=False,market_live_research_claimed=raw.get("market_live_research_claimed") is True)
if mode == "unattended_approval":
    keys = ("goal_submission_http", "scoped_pending_play_count", "reviewer_http", "run_approval_http",
            "approved_crm_read_count", "eligible_deal_update_runs")
    for key in keys:
        value = raw.get(key)
        report[key] = value if type(value) is int and 0 <= value <= 599 else None
    known_plays = {"meeting-to-opportunity", "pipeline-progression", "deal-risk-review", "forecast-hygiene",
                   "meeting-next-step-coach", "stalled-deal-recovery"}
    report["pending_play_keys"] = [key for key in raw.get("pending_play_keys", ()) if key in known_plays]
    report["selected_play_key"] = raw.get("selected_play_key") if raw.get("selected_play_key") in known_plays else None
    report["selected_direct_play"] = raw.get("selected_direct_play") is True
    report["continuation_blockers"] = [code for code in raw.get("continuation_blockers", ())
                                       if code in ("continuation_not_ready", "metric_source_not_readable",
                                                   "no_play_in_act_mode", "play_not_startable", "play_inputs_required",
                                                   "evidence_read_not_before_write", "metric_not_uniquely_resolved",
                                                   "period_not_resolved", "other")]
report["passed"]=all(report[key] for key in flags) and status=="0" and denied=="0"
print(json.dumps(report,sort_keys=True,indent=2))
sys.exit(not report["passed"])
PY_RESULT
test -s "$scratch/staging-redacted.json"
mv "$scratch/staging-redacted.json" "$out/result.json"
exit "$reducer_status"

