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
from pathlib import Path
import hashlib
import sys

root = Path(sys.argv[1])
hook = root / "s2_case_p_scheduler.py"
driver = root / "s2_unattended.py"
assert hashlib.sha256(hook.read_bytes()).hexdigest() == "bfd6a8a152870dee42be80a943a370f5554294492b9bf54d3117be5cfcb72ed7"
assert hashlib.sha256(driver.read_bytes()).hexdigest() == "6c91f25c6706b0714fb0330d992a0911988daf598aa5331b55d686f8a9f4c471"
s = driver.read_text()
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
s = s[:s.index(old)]
entitlement = 'json={"client_org_id": requester_org, "plan_code": "node"}'
assert s.count(entitlement) == 1
s = s.replace(entitlement, 'json={"client_org_id": requester_org, "plan_code": "control"}')
s += '\n# Register the disposable staging scope before any Objectives, using real billing\n# and connection authorization. The legacy driver below owns human approval.\nfrom app.config import get_settings\nfrom app.services.objective_execution_scope import active_environment_id\nfrom app.services.objective_qualification_scope import allows_verified_reuse\nfrom supabase import create_client\nfrom uuid import UUID\n\nreport = {\n    "stage": "owner_creates_staging", "signed_in": True, "workspace_created": False,\n    "workspace_readback": False, "owner_scope_eligible": False, "outside_scope_denied": False,\n    "fixture_entitlement_granted": False, "node_staging_refused": False,\n    "connector_oauth_completed": False, "connector_persisted_staging_only": False,\n    "approved_write_attempted": False, "m1_certified": False,\n}\nout = Path(os.environ["S2_EVIDENCE"] + ".private-staging")\ndef save():\n    out.write_text(json.dumps(report, sort_keys=True))\nsave()\nc = create_client(base, config["SERVICE_ROLE_KEY"])\nreport["stage"] = "local_fixture_entitlement"\nsettings = get_settings()\nbilling = (c.table("org_billing").select("plan_code,billing_source,billed_by_org_id,billing_status")\n           .eq("org_id", requester_org).limit(2).execute().data or [])\nreport["fixture_entitlement_granted"] = (\n    not settings.stripe_secret_key and len(billing) == 1 and billing[0].get("plan_code") == "control"\n    and billing[0].get("billing_source") == "msp" and billing[0].get("billed_by_org_id") == approver_org\n    and billing[0].get("billing_status") == "trialing"\n)\nreport["node_staging_http"] = http.post(\n    "/api/environments", headers=other, json={"name":"staging"}).status_code\nreport["node_staging_refused"] = report["node_staging_http"] == 402\nsave()\nif not (report["fixture_entitlement_granted"] and report["node_staging_refused"]):\n    sys.exit(3)\nreport["stage"] = "owner_creates_staging"\nsave()\nresp = http.post("/api/environments", headers=requester, json={"name":"staging"})\nreport["workspace_http"] = resp.status_code\nsave()\nif resp.status_code != 201:\n    sys.exit(3)\nenv_id = str(UUID(str(resp.json()["id"])))\nreport["workspace_created"] = True\nreport["stage"] = "workspace_readback"\nc = create_client(base, config["SERVICE_ROLE_KEY"])\nreport["workspace_readback"] = active_environment_id(c, requester_org, "staging") == env_id\nsave()\nif not report["workspace_readback"]:\n    sys.exit(3)\nos.environ.update(\n    OBJECTIVE_VERIFIED_REUSE_QUALIFICATION_ENABLED="true",\n    OBJECTIVE_VERIFIED_REUSE_QUALIFICATION_ORG_ID=requester_org,\n    OBJECTIVE_VERIFIED_REUSE_QUALIFICATION_ENVIRONMENT_ID=env_id,\n)\nget_settings.cache_clear()\nsettings = get_settings()\nreport["stage"] = "shared_scope_predicate"\nreport["owner_scope_eligible"] = allows_verified_reuse(\n    c, requester_org, "staging", settings, active_environment=active_environment_id)\nreport["outside_scope_denied"] = not allows_verified_reuse(\n    c, other["x-org-id"], "staging", settings, active_environment=active_environment_id\n) and not allows_verified_reuse(c, requester_org, "production", settings, active_environment=active_environment_id)\nsave()\nif not (report["owner_scope_eligible"] and report["outside_scope_denied"]):\n    sys.exit(3)\nreport["stage"] = "connector_oauth"\nsave()\nrequester["x-environment"] = "staging"\nreport["connector_oauth_completed"] = connect_hubspot("requester staging", requester, "acme")[0]\nsave()\nif not report["connector_oauth_completed"]:\n    sys.exit(3)\nreport["stage"] = "connector_readback"\nrows = (c.table("connectors").select("id,environment,org_id").eq("org_id", requester_org).limit(20).execute().data or [])\nreport["connector_persisted_staging_only"] = (\n    len(rows) == 1 and bool(rows[0].get("id")) and rows[0].get("environment") == "staging"\n    and rows[0].get("org_id") == requester_org\n)\nsave()\nif not report["connector_persisted_staging_only"]:\n    sys.exit(3)\n# Inlined at the end of the pinned signed-in fixture setup, before the install/execute tail.\nassert STATEMENT == "Increase sales next month"\napi.state.objective_market_fixture_origin = fixture_base\nprior = state.snapshot()\nerror_class = None\nerror_position = None\ntry:\n    response = TestClient(api, raise_server_exceptions=True).post(\n        "/api/goals/objectives/plan", headers=requester, json={"statement": STATEMENT},\n    )\n    response_status = response.status_code\n    body = response.json() if response.is_success else {}\nexcept Exception as exc:\n    import traceback\n    labels = {"AttributeError","ImportError","KeyError","ModuleNotFoundError","NameError","TypeError",\n              "ValueError","APIError","PostgrestAPIError","RuntimeError","ValidationError","HTTPException"}\n    allowed_files = {"goals.py","dependencies.py","objective_execution_scope.py","objective_continuation.py",\n        "objective_qualification_scope.py","objective_capability_composer.py","objective_target_window.py",\n        "objective_source_evidence.py","tool_types.py","sealed_read_execution.py","business_metrics_service.py",\n        "execution_plan_service.py","tool_service.py","registry.py","read_preflight.py","capability_availability.py"}\n    error_class = type(exc).__name__ if type(exc).__name__ in labels else "other"\n    scope = [f for f in traceback.extract_tb(exc.__traceback__)\n             if "/backend/app/" in f.filename and Path(f.filename).name in allowed_files]\n    if scope:\n        trace = scope[-1]\n        error_position = {"module":Path(trace.filename).name,"line":trace.lineno}\n    response_status = 500\n    body = {}\nafter = state.snapshot()\nreads = [r for r in after["requests"][len(prior["requests"]):] if r.get("kind") == "read"]\nasked = [r for r in reads if r.get("tenant") == "acme"]\nreceives_other = any(r.get("tenant") != "acme" or r.get("cross_tenant") for r in reads)\nplan = body.get("plan") or {}\ngrounding = plan.get("sourceGrounding") or {}\ncontract = body.get("contract") or {}\nranked = grounding.get("rankedPlayKeys") or []\ntarget = contract.get("target") or {}\ncanary_host = EGRESS_CANARY.get("host")\ndeny = _deny_log_rows()\nexpected_denials = [d for d in deny if d.get("request") == [canary_host]]\nno_egress = EGRESS_CANARY.get("refused_by_proxy") is True and EGRESS_CANARY.get("in_deny_log") is True and len(deny) == len(expected_denials) == 1\nwrites = len(after["writes"]) - len(prior["writes"])\npassed = (response_status == 200 and contract.get("statement") == STATEMENT\n    and contract.get("metricKey") == "won_revenue" and grounding.get("status") == "ok"\n    and len(asked) > 0 and not receives_other and writes == 0 and no_egress)\n# Probe-only, deliberately separate from the unmodified registered corpus above.\nfrom copy import deepcopy\nfrom datetime import date, datetime, timedelta, timezone\nfrom decimal import Decimal\np = body.get("targetProposal") or {}\nrec = body.get("recommendationEvidence") or {}\nmarket = body.get("marketResearch") or {}\ncomplete = grounding.get("completeSurvey") is True\noriginal_conservative = (target.get("value") is None and\n    (complete or (p.get("status") == "unknown" and not rec.get("options") and not ranked)))\nmarket_ok = (market.get("sourceOfRecord") is False\n    and market.get("kind") == "synthetic_public_research_fixture"\n    and market.get("status") == "hypotheses_observed" and bool(market.get("hypotheses"))\n    and sum(x.get("kind") == "market" for x in after["requests"][len(prior["requests"]):]) == 1)\nchecks = {"original_conservative": original_conservative, "market_fixture_observed":market_ok,\n          "original_survey_complete":complete,"supplemental_http_ok":False,"supplemental_read_only":False,\n          "supplemental_survey_complete":False,"supplemental_advisory_target":False,\n          "recommendations_supported_no_duplicates":False}\nif passed:\n    before_small = after\n    (start, end) = (date.fromisoformat(target["window"][k][:10]) for k in ("start","end"))\n    today = datetime.now(timezone.utc).date()\n    width = (end - start).days + 1\n    with state.lock:\n        original_rows = state.data["acme"]["deals"]\n        available = [row for row in original_rows if row["properties"].get("dealstage") == "closedwon"]\n        small = deepcopy(available[:2])\n        if len(small) != 2:\n            raise RuntimeError("supplemental fixture requires two eligible source rows")\n        for row, days, value in zip(small, (width + 2, 2), ("120.50","100.25")):\n            dt = (today-timedelta(days=days)).isoformat()+"T12:00:00Z"\n            row["properties"].update(closedate=dt,createdate=dt,amount=value,deal_currency_code="CAD")\n        # Supplemental cases only: keep the original registered survey unchanged.\n        for stage in ("closedlost", "appointmentscheduled"):\n            cohort = [row for row in original_rows if row["properties"].get("dealstage") == stage]\n            if not cohort and stage == "appointmentscheduled":\n                cohort = [row for row in original_rows if row["properties"].get("hs_is_closed") == "false"]\n            if not cohort:\n                raise RuntimeError("missing supplemental case state")\n            small.append(deepcopy(cohort[0]))\n        state.data["acme"]["deals"] = small\n    try:\n        res = TestClient(api, raise_server_exceptions=False).post(\n            "/api/goals/objectives/plan", headers=requester,json={"statement":STATEMENT})\n        checks["supplemental_http_ok"] = res.status_code == 200\n        small_body = res.json() if res.is_success else {}\n    finally:\n        with state.lock:\n            state.data["acme"]["deals"] = original_rows\n    final = state.snapshot()\n    small_reads = [x for x in final["requests"][len(before_small["requests"]):] if x.get("kind")=="read"]\n    checks["supplemental_read_only"] = bool(small_reads and all(x.get("tenant")=="acme" and not x.get("cross_tenant") for x in small_reads)\n        and len(final["writes"]) == len(before_small["writes"]) and len(_deny_log_rows()) == 1)\n    small_plan = small_body.get("plan") or {}\n    small_ground = small_plan.get("sourceGrounding") or {}\n    checks["supplemental_survey_complete"] = small_ground.get("completeSurvey") is True\n    small_p = small_body.get("targetProposal") or {}\n    small_contract = small_body.get("contract") or {}\n    approved_target = small_contract.get("target") or {}\n    if small_p.get("status") == "proposal":\n        b, t = small_p.get("baseline") or {}, small_p.get("target") or {}\n        checks["supplemental_advisory_target"] = bool(\n            small_contract.get("statement") == STATEMENT and approved_target.get("value") is None\n            and small_p.get("metricKey") == "won_revenue" and small_p.get("currency") == "CAD"\n            and small_p.get("requiresConfirmation") is True and small_p.get("notAForecast") is True\n            and Decimal(b.get("value",0)) == Decimal("100.25") and Decimal(t.get("value",0)) == Decimal("120.50")\n            and t.get("start") == start.isoformat() and t.get("endExclusive") == (end+timedelta(days=1)).isoformat())\n    opt = (small_body.get("recommendationEvidence") or {}).get("options") or []\n    selected = [x.get("playKey") for x in opt]\n    ready = {x["playKey"]: x.get("capabilityActions") or {} for x in small_plan.get("steps") or [] if x.get("status")=="ready"}\n    actions = [tuple(sorted(set(ready.get(x,{}).values()))) for x in selected]\n    checks["recommendations_supported_no_duplicates"] = bool(selected and all(x in ready and x in (small_ground.get("rankedPlayKeys") or [])\n        for x in selected) and len(set(selected))==len(selected) and len(set(actions))==len(actions)\n        and all(actions) and all(x.get("observed")==4 for x in opt))\n    checks["supplemental_grounded_options"] = len(selected)\n    checks["supplemental_ready_options"] = len(ready)\n    checks["supplemental_ranked_options"] = len(set(small_ground.get("rankedPlayKeys") or []))\n    reason = small_p.get("reason")\n    checks["supplemental_target_reason"] = reason if reason in {\n        "source_census_incomplete","source_scope_unverified","dated_metric_source_not_registered",\n        "comparable_target_window_missing","record_or_connector_scope_unverified","record_measurement_unverified",\n        "record_date_unverified","currency_unverified","two_comparable_observed_windows_required",\n        "no_previously_observed_better_level","no_verified_comparable_baseline",\n    } else "none"\n    advice = small_body.get("findingRecommendations") or []\n    labels = [x.get("findingKey") for x in advice]\n    allowed = {"observed_metric_change", "verified_failed_records", "verified_unresolved_records"}\n    checks["distinct_advice_only"] = bool(len(labels) == 3 and set(labels) == allowed\n        and all(x.get("metricKey") == "won_revenue" and x.get("state") == "recommendation_only"\n                and x.get("sourceSystem") == "hubspot" and x.get("measurementRecipe") == "crm-deal-progress"\n                and x.get("evidence") and not ({"actionId","playKey","approval"} & x.keys()) for x in advice)\n        and not body.get("findingRecommendations"))\nchecks.setdefault("distinct_advice_only", False)\ncombined_pass = checks["distinct_advice_only"] and passed and all(checks[k] is True for k in (\n    "original_conservative","market_fixture_observed","supplemental_http_ok","supplemental_read_only",\n    "supplemental_survey_complete","supplemental_advisory_target","recommendations_supported_no_duplicates"))\nPath(os.environ["S2_EVIDENCE"]).write_text(json.dumps({\n    **checks, "combined_planning_pass":combined_pass,\n    "phase": "registered_sales_combined_read_only_planning_probe",\n    "checkout": backend_sha(), "statement": STATEMENT,\n    "http": response_status, "exceptionClass":error_class, "exceptionPosition":error_position,\n    "signed_in_fixture": True,\n    "workspace_verified": report["workspace_readback"],\n    "scoped_connector_verified": report["connector_persisted_staging_only"],\n    "goal_retained": contract.get("statement") == STATEMENT,\n    "won_revenue_primary": contract.get("metricKey") == "won_revenue",\n    "grounding_status": grounding.get("status") if grounding.get("status") in\n        ("ok", "unavailable", "not_connected", "read_failed", "empty", "error") else "absent",\n    "crm_reads_before_response": len(asked), "unexpected_tenant_read": receives_other,\n    "fixture_writes": writes,\n    "ranked_grounded_options": len(set(x for x in ranked if isinstance(x, str))),\n    "has_stated_calendar_window": bool((target.get("window") or {}).get("start")\n        and (target.get("window") or {}).get("end")\n        and (target.get("window") or {}).get("source") == "stated"),\n    "has_registered_measurement_recipe": (contract.get("measurement") or {}).get("method") == "registered_verification_recipe",\n    "has_dated_numeric_target": target.get("value") is not None and bool(target.get("window") or contract.get("window")),\n    "proxy_canary_verified": no_egress,\n    "read_path_pass": passed,\n    "market_research_proof": "NOT_RUN",\n    "decoy_and_trend_proof": "NOT_RUN",\n    "autonomous_execution_proof": "NOT_RUN",\n    "m1_certified": False}, sort_keys=True))\nsys.exit(0 if combined_pass else 2)\n'
compile(s, str(driver), 'exec')
driver.write_text(s)
PY_FIXTURE
# Supply immutable source identity to the driver without copying Git credentials/config.
git -C "$scratch/src" init -q
cp -a "$candidate/.git/objects/." "$scratch/src/.git/objects/"
git -C "$scratch/src" update-ref --no-deref HEAD "$M1_CANDIDATE"
test "$(git -C "$scratch/src" rev-parse HEAD^{tree})" = "$M1_TREE"
python -m venv --copies "$scratch/venv"
"$scratch/venv/bin/pip" install -q --no-cache-dir -r "$scratch/src/backend/requirements.txt" \
    'psycopg[binary]==3.2.9' 'pytest==8.4.2' 'pytest-asyncio==0.26.0'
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

phase=canonical_sales_read_only_probe
status=0
(
    cd "$scratch/src/backend"
    as_fixture env HTTPS_PROXY="$proxy" https_proxy="$proxy" HTTP_PROXY="$proxy" http_proxy="$proxy" \
        NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
        S2_DENY_PROXY="$proxy" S2_DENY_LOG="$scratch/proxy-requests" S2_CASE=N \
        S2_EVIDENCE="$scratch/home/canonical-sales.json" "$scratch/venv/bin/python" "$driver"
) >"$scratch/private-canonical.log" 2>&1 || status=$?
phase=core_objective_approval_projection
projection_exit=0
as_fixture "$scratch/venv/bin/python" - "$scratch/src/backend" "$M1_CANDIDATE" "$M1_TREE" \
    >"$scratch/private-core-projection.json" 2>"$scratch/private-core-projection.log" <<'PY_CORE' || projection_exit=$?
import io, json, sys, socket, unittest
from pathlib import Path
old_socket = socket.socket
class LocalSocketsOnly(old_socket):
    def __init__(self, family=-1, *args, **kwargs):
        if family != socket.AF_UNIX:
            raise RuntimeError("network socket forbidden in Core focused test")
        super().__init__(family, *args, **kwargs)
socket.socket = LocalSocketsOnly
suite = unittest.defaultTestLoader.discover(
    str(Path(sys.argv[1])/"tests"), pattern="test_objective_approval_projection.py"
)
result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
def label(case):
    method = case.id().split(".")[-1].split(" ", 1)[0]
    allowed = {
        "test_atomic_hold_is_not_success_and_has_no_dispatch",
        "test_ineligible_member_rejected_before_record_or_dispatch",
        "test_no_projection_when_reviewer_lost_eligibility_or_revision_changed",
        "test_non_objective_workflow_unchanged",
        "test_red_green_individual_result_does_not_misreport_quorum",
        "test_rejection_stays_terminal",
        "test_winning_claim_projects_and_dispatches_only_once",
    }
    return method if method in allowed else "collection_or_subtest"
def kind(trace):
    options = ("AssertionError", "AttributeError", "FileNotFoundError", "ImportError",
               "ModuleNotFoundError", "NameError", "PermissionError", "RuntimeError", "TypeError")
    return next((key for key in options if any(line.startswith(key + ":") for line in trace.splitlines())), "other")
passed = result.wasSuccessful() and result.testsRun == 7 and not result.skipped
summary = {"checkout": sys.argv[2], "tree": sys.argv[3],
           "tests_run":result.testsRun, "core_projection_focused_pass":passed,
           "failures":[[label(test),kind(trace)] for test, trace in result.failures + result.errors],
           "skips":len(result.skipped), "registered_approval_journey_pass":False}
print(json.dumps(summary,sort_keys=True))
raise SystemExit(0 if passed else 2)
PY_CORE
# Transfer only the bounded result, not the focused test output or traceback.
if [[ -s "$scratch/private-core-projection.json" ]]; then
    sudo install -m 600 -o "$service" "$scratch/private-core-projection.json" "$scratch/home/core-projection.json"
fi
phase=reduce_canonical_sales
denied=$(denied_count)
kill -0 "$proxy_pid"
# Evidence is owned by the isolated fixture UID under a 0700 home.
# Reduce as that same UID; write only typed evidence via runner-owned stdout.
as_fixture "$scratch/venv/bin/python" -I - "$scratch/home/canonical-sales.json" "$M1_CANDIDATE" "$M1_TREE" "$status" "$((denied-start))" "$projection_exit" >"$out/result.json" <<'PY_RESULT'
from pathlib import Path
import json
import sys
source, sha, tree, status, denied, projection_exit = sys.argv[1:]
source = Path(source)
def load(p):
    try:
        v = json.loads(p.read_text())
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}
r = load(source)
setup = load(source.with_name(source.name + ".private-staging"))
stage = setup.get("stage")
if stage not in ("local_fixture_entitlement","owner_creates_staging","workspace_readback",
                 "shared_scope_predicate","connector_oauth","connector_readback"):
    stage = "setup_or_probe_before_verified_report"
out = {"phase": "registered_sales_combined_read_only_planning_probe", "checkout": sha, "tree": tree,
       "driver_exit": int(status), "denied_during_test": int(denied), "stage": stage,
       "probe_report_present": bool(r), "probe_product_identity_matches": r.get("checkout") == sha,
       "statement_exact": r.get("statement") == "Increase sales next month",
       "read_path_pass": False, "m1_certified": False, "market_research_proof": "NOT_RUN",
       "decoy_and_trend_proof": "NOT_RUN", "autonomous_execution_proof": "NOT_RUN"}
out["fixture_entitlement_granted"] = setup.get("fixture_entitlement_granted") if type(setup.get("fixture_entitlement_granted")) is bool else None
node_http = setup.get("node_staging_http")
out["node_staging_http"] = node_http if type(node_http) is int and 100 <= node_http <= 599 else None
for k in ("signed_in_fixture","workspace_verified","scoped_connector_verified","goal_retained",
          "won_revenue_primary","unexpected_tenant_read","has_dated_numeric_target","proxy_canary_verified",
          "has_stated_calendar_window","has_registered_measurement_recipe","original_conservative","market_fixture_observed","original_survey_complete","supplemental_http_ok","supplemental_read_only","supplemental_survey_complete","supplemental_advisory_target","recommendations_supported_no_duplicates","distinct_advice_only","combined_planning_pass"):
    out[k] = r.get(k) if type(r.get(k)) is bool else None
for k in ("http","crm_reads_before_response","fixture_writes","ranked_grounded_options","supplemental_grounded_options","supplemental_ready_options","supplemental_ranked_options"):
    out[k] = r.get(k) if type(r.get(k)) is int and 0 <= r[k] < 10000 else None
allowed_classes = {"AttributeError","ImportError","KeyError","ModuleNotFoundError","NameError","TypeError",
                   "ValueError","APIError","PostgrestAPIError","RuntimeError","ValidationError","HTTPException","other"}
modules = {"goals.py","dependencies.py","objective_execution_scope.py","objective_continuation.py",
           "objective_qualification_scope.py","objective_capability_composer.py","objective_target_window.py",
           "objective_source_evidence.py","tool_types.py","sealed_read_execution.py","business_metrics_service.py",
           "execution_plan_service.py","tool_service.py","registry.py","read_preflight.py","capability_availability.py"}
cls = r.get("exceptionClass")
out["exception_class"] = cls if isinstance(cls,str) and cls in allowed_classes else None
pos = r.get("exceptionPosition")
out["exception_position"] = (
    {"module":pos["module"],"line":pos["line"]}
    if isinstance(pos,dict) and isinstance(pos.get("module"),str) and pos["module"] in modules
        and type(pos.get("line")) is int and 1 <= pos["line"] <= 20000 else None)
g = r.get("grounding_status")
out["grounding_status"] = g if isinstance(g,str) and g in {
    "ok","unavailable","not_connected","read_failed","empty","error","absent"} else "absent"
out["read_path_pass"] = bool(
    out["probe_product_identity_matches"] and out["statement_exact"] and out["workspace_verified"]
    and out["scoped_connector_verified"] and out["signed_in_fixture"] and out["goal_retained"]
    and out["won_revenue_primary"] and out["http"] == 200 and out["grounding_status"] == "ok"
    and out["unexpected_tenant_read"] is False and out["fixture_writes"] == 0
    and (out["crm_reads_before_response"] or 0) > 0 and out["proxy_canary_verified"]
    and out["denied_during_test"] == 0 and r.get("read_path_pass") is True
)
out["combined_planning_pass"] = bool(out["combined_planning_pass"] and out["read_path_pass"] and out["driver_exit"] == 0)
if out["market_fixture_observed"]:
    out["market_research_proof"] = "SYNTHETIC_ONLY"
reason = r.get("supplemental_target_reason")
out["supplemental_target_reason"] = reason if isinstance(reason,str) and reason in {
    "source_census_incomplete","source_scope_unverified","dated_metric_source_not_registered",
    "comparable_target_window_missing","record_or_connector_scope_unverified","record_measurement_unverified",
    "record_date_unverified","currency_unverified","two_comparable_observed_windows_required",
    "no_previously_observed_better_level","no_verified_comparable_baseline","none",
} else "absent"
out["core_projection_focused_pass"] = int(projection_exit) == 0
out["core_projection_exit"] = int(projection_exit) if int(projection_exit) in (0,1,2,3,4,5,126,127) else -1
core = load(source.with_name("core-projection.json"))
out["core_projection_attempted"] = bool(core)
out["core_projection_count"] = core.get("tests_run") if type(core.get("tests_run")) is int else None
out["core_projection_focused_pass"] = bool(out["core_projection_focused_pass"] and core.get("checkout") == sha
    and core.get("tree") == tree and core.get("core_projection_focused_pass") is True and out["core_projection_count"] == 7)
out["core_projection_failure_classes"] = sorted({
    x[1] for x in (core.get("failures") or []) if isinstance(x,list) and len(x) == 2 and x[1] in {
        "AssertionError","AttributeError","FileNotFoundError","ImportError","ModuleNotFoundError","NameError",
        "PermissionError","RuntimeError","TypeError","other"}
})
out["registered_approval_journey_pass"] = False
print(json.dumps(out, sort_keys=True))
sys.exit(0 if out["combined_planning_pass"] and out["core_projection_focused_pass"] else 2)
PY_RESULT

