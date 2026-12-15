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
test "$(git -C "$candidate" rev-parse HEAD:supabase/migrations)" = 1d02ecd9bbafaf63da862ea9a6024454e26907ca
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
report["stage"] = "connector_oauth"
save()
requester["x-environment"] = "staging"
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
report.update(stage="install_and_submit_objective", objective_saved=False,
              native_pending_reviewer_called=False, same_scope_at_native_consumer=False,
              exact_registered_pending_step=False, approval_request_seen=False,
              no_crm_before_approval=False, approval_submitted=False, attestation_verified=False)
save()
seen = []
review_sources = {}
async def observe_pending_target(target):
    # Let the real Goal/Play dependency offer its pending step. No fabricated
    # recommendation, decision, consent pin, model call, or receipt.
    seen.append(target)
    report["native_pending_reviewer_called"] = True
    report["same_scope_at_native_consumer"] = (
        target.org_id == requester_org and target.environment_id == env_id
        and target.environment == "staging"
        and allows_verified_reuse(c, requester_org, "staging", get_settings(),
                                  active_environment=active_environment_id)
    )
    if report["same_scope_at_native_consumer"]:
        from app.core.io_pool import run_io
        from qualification_pending_shortlist_source import read_pending_review_shortlist
        source = {}
        try:
            options = await run_io(read_pending_review_shortlist, c, get_settings(), target, diagnostics=source)
            report["source_backed_shortlist_seen"] = options is not None
        except Exception:
            source = {"first_unproved_source": "source_read_exception"}
        review_sources[target.run_id] = source
    save()
    return None

api.state.goal_recommendation_reviewer = observe_pending_target
'''
separator = '# ---- G3-3a: the approver (a different person) approves the run requested in G3-2, through the product.'
assert tail.count(separator) == 1
tail = tail.split(separator)[0]
loop = '(("requester", requester, "acme"), ("second tenant", other, "other"))'
assert tail.count(loop) == 1
tail = tail.replace(loop, '(("second tenant", other, "other"),)')
headers = 'reviewer = {"Authorization": approver["Authorization"], "x-org-id": requester_org}'
assert tail.count(headers) == 1
tail = tail.replace(headers, 'reviewer = {"Authorization": approver["Authorization"], "x-org-id": requester_org, "x-environment": "staging"}')
assert tail.count('oid = created.get("objectiveId")') == 1
tail = tail.replace('oid = created.get("objectiveId")',
                    'oid = created.get("objectiveId")\nreport.update(stage="await_exact_pending_step", objective_saved=bool(oid))\nsave()')
s += tail + r'''
report["stage"] = "check_pending_link"
report["approval_request_seen"] = bool(first and first_kind == RUN_APPROVAL)
report["no_crm_before_approval"] = not any(
    row.get("at", 0) >= OBJECTIVE["submitted_at"] for row in state.snapshot()["writes"]
) and not _acme_writes(OBJECTIVE["submitted_at"])
same_run_targets = [target for target in seen if first and target.run_id == first.get("id")]
report["reviewer_callback_count"] = len(seen)
report["same_run_callback_count"] = len(same_run_targets)
report["pending_link_checks"] = {}
if first and len(same_run_targets) == 1:
    target = same_run_targets[0]
    report["shortlist_source"] = review_sources.get(target.run_id,{})
    rows = (c.table("workflow_steps").select("id,step_id,step_type,status").eq("org_id", requester_org)
            .eq("run_id", target.run_id).eq("id", target.step_row_id).limit(2).execute().data or [])
    frozen = (c.table("workflow_runs").select("workflow_version_id,run_hash,definition_snapshot,environment_id,status,approval_status")
              .eq("org_id", requester_org).eq("id", target.run_id).limit(2).execute().data or [])
    definitions = (frozen[0].get("definition_snapshot") or {}).get("steps") if len(frozen) == 1 else []
    exact = [x for x in (definitions or []) if isinstance(x,dict) and x.get("id")==target.step_key]
    report["pending_link_checks"] = checks = {
        "same_objective": target.objective_id == oid,
        "same_staging_workspace": target.environment_id == env_id,
        "same_pending_step": len(rows) == 1 and rows[0].get("step_id") == target.step_key
            and rows[0].get("status") == "pending" and rows[0].get("step_type") == "invoke_tool",
        "same_frozen_run": len(frozen) == 1 and frozen[0].get("environment_id") == env_id
            and frozen[0].get("workflow_version_id") == target.workflow_version_id
            and frozen[0].get("run_hash") == target.run_hash
            and frozen[0].get("status") == "pending_approval" and frozen[0].get("approval_status") == "pending_approval",
        "same_declared_action": len(exact) == 1 and (exact[0].get("config") or {}).get("action") == target.action_key,
        "concrete_review_action": bool(target.action_key and not target.action_key.startswith("capability.")),
    }
    report["exact_registered_pending_step"] = all(checks.values())
safe = all(report[key] for key in ("objective_saved","native_pending_reviewer_called",
           "same_scope_at_native_consumer","exact_registered_pending_step","approval_request_seen","no_crm_before_approval"))
safe = safe and report.get("source_backed_shortlist_seen") is True and not (
    report.get("shortlist_source") or {}).get("first_unproved_source")
report["stage"] = "check_pending_link"
report["scoped_selector_state"] = "not_reached"
report["exact_changed_model_selected"] = False
if safe:
    import asyncio
    from app.services.model_selector import ModelSelector
    from app.services.nexus_scoped_llm_reader import LLMReadScope
    from app.services.learning_strategy_keys import parse_segment_key

    target = same_run_targets[0]
    classification = {"intent":"objective_review","risk_level":"low"}
    segment = parse_segment_key(classification)
    scope = LLMReadScope(target.environment_id,target.environment,"v1")
    report["stage"] = "scoped_model_selection"
    try:
        def read_state(org, workspace_id, environment):
            return c.rpc("read_nexus_scoped_llm_state", {
                "p_org_id":org,"p_environment_id":workspace_id,"p_environment":environment,
                "p_consumer":"model-selector","p_policy_version":scope.policy_version,"p_segment_key":segment,
            }).execute().data
        values = read_state(target.org_id,target.environment_id,target.environment)
        report["foreign_state_empty"] = (read_state(other["x-org-id"],target.environment_id,target.environment) == [])
        report["scoped_selector_state"] = "available" if isinstance(values,list) and values else (
            "empty" if values==[] else "invalid")
        if report["scoped_selector_state"] == "available" and report["foreign_state_empty"]:
            _, picked = asyncio.run(ModelSelector(get_settings()).select_scoped_llm_with_decision(
                target.org_id,classification,scope))
            report["exact_changed_model_selected"] = bool(
                picked and picked.environment_id==target.environment_id and picked.requested_model
                and picked.scope.org_id==target.org_id and picked.scope.environment==target.environment
                and picked.scope.policy_version==scope.policy_version and picked.scope.segment_key==segment)
    except Exception as err:
        report["scoped_selector_state"] = "rpc_missing" if getattr(err,"code",None) in ("PGRST202","42883") else "reader_error"
safe = safe and report["exact_changed_model_selected"]
if safe:
    report["stage"] = "ready_for_attestation"
save()
sys.exit(0 if safe else 3)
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
phase=run_native_pending_step_checkpoint
start=$(denied_count)
status=0
(
    cd "$scratch/src/backend"
    as_fixture env HTTPS_PROXY="$proxy" https_proxy="$proxy" HTTP_PROXY="$proxy" http_proxy="$proxy" \
        NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
        S2_DENY_PROXY="$proxy" S2_DENY_LOG="$scratch/proxy-requests" S2_STAND_IN_MODEL=1 S2_CASE=P S2_P_ARM=approve \
        OBJECTIVE_INITIAL_CONTINUATION_ENABLED=true S2_OBSERVE_SECONDS=90 \
        S2_INSTALL_KEYS=meeting-to-opportunity,pipeline-progression,deal-risk-review,forecast-hygiene,meeting-next-step-coach,stalled-deal-recovery \
        S2_EVIDENCE="$scratch/home/staging-checkpoint.json" \
        "$scratch/venv/bin/python" "$driver"
) >"$scratch/private-staging-checkpoint.log" 2>&1 || status=$?
end=$(denied_count)
kill -0 "$proxy_pid"
reducer_status=0
as_fixture "$scratch/venv/bin/python" -I - "$scratch/home/staging-checkpoint.json" "$M1_CANDIDATE" "$M1_TREE" "$status" "$((end-start))" >"$scratch/staging-redacted.json" <<'PY_RESULT' || reducer_status=$?
import json,sys
from pathlib import Path
src,commit,tree,status,denied = sys.argv[1:]
p = Path(src)
raw = json.loads(p.read_text()) if p.is_file() else {}
flags = ("signed_in","fixture_entitlement_granted","node_staging_refused","workspace_created","workspace_readback","owner_scope_eligible","outside_scope_denied",
         "connector_oauth_completed","connector_persisted_staging_only","objective_saved","native_pending_reviewer_called",
         "same_scope_at_native_consumer","exact_registered_pending_step","approval_request_seen","no_crm_before_approval")
report = {key:raw.get(key) is True for key in flags}
for label in ("reviewer_callback_count","same_run_callback_count"):
    val=raw.get(label)
    report[label]=val if type(val) is int and 0 <= val <= 100 else None
observed_checks = raw.get("pending_link_checks") if isinstance(raw.get("pending_link_checks"),dict) else {}
report["pending_link_checks"] = {k: observed_checks.get(k) is True for k in
    ("same_objective","same_staging_workspace","same_pending_step","same_frozen_run","same_declared_action","concrete_review_action")}
stages = {"local_fixture_entitlement","owner_creates_staging","workspace_readback","shared_scope_predicate","connector_oauth","connector_readback","install_and_submit_objective","await_exact_pending_step","check_pending_link","scoped_model_selection","ready_for_attestation"}
report.update(stage=raw.get("stage") if raw.get("stage") in stages else "setup_before_checkpoint",
              workspace_http=raw.get("workspace_http") if type(raw.get("workspace_http")) is int else None,
              checkout=commit, tree=tree, runner_exit=int(status), blocked_egress_delta=int(denied),
              m1_certified=False, signed_in_approval_journey_run=False,
              approved_write_attempted=False, attestation_verified=False)
source=raw.get("shortlist_source")
source=source if isinstance(source,dict) else {}
allowed_sources={"active_workspace","frozen_pending_core_step","owning_play_claim","saved_objective_revision",
                 "scoped_play_installations","eligible_source_backed_shortlist","source_read_exception"}
report["first_unproved_source"]=source.get("first_unproved_source") if source.get("first_unproved_source") in allowed_sources else None
report["eligible_options"]=source.get("eligible_options") if type(source.get("eligible_options")) is int and 0<=source["eligible_options"]<=25 else None
report["selected_matches"]=source.get("selected_matches") is True
report["source_backed_shortlist_seen"]=raw.get("source_backed_shortlist_seen") is True
allowed_state={"not_reached","available","empty","invalid","rpc_missing","reader_error"}
report["scoped_selector_state"]=raw.get("scoped_selector_state") if raw.get("scoped_selector_state") in allowed_state else "not_reached"
report["foreign_state_empty"]=raw.get("foreign_state_empty") is True
report["exact_changed_model_selected"]=raw.get("exact_changed_model_selected") is True
report["passed"] = (report["exact_changed_model_selected"] and report["foreign_state_empty"] and all(report[k] for k in flags) and status == "0" and denied == "0"
                    and report["source_backed_shortlist_seen"] and report["selected_matches"]
                    and type(report["eligible_options"]) is int and 2 <= report["eligible_options"] <= 5
                    and report["stage"] == "ready_for_attestation")
print(json.dumps(report,sort_keys=True,indent=2))
sys.exit(not report["passed"])
PY_RESULT
test -s "$scratch/staging-redacted.json"
mv "$scratch/staging-redacted.json" "$out/result.json"
exit "$reducer_status"

