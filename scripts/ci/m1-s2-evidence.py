"""Case N paired diagnostic. Never copy raw fixture evidence to CI artifacts."""
import http.server
import json
import re
import time
import sys
from pathlib import Path

from runpy import run_path

ROOT = Path(__file__).resolve().parent
STEPS = (
    "G3-1_submit_objective", "G3-2_plan_request_approval", "G3-3a_approver_approves_run",
    "G3-3b_approved_run_researches_before_acting", "G3-3c_in_run_gate_approves_exact_action",
    "G3-4_execute_with_forced_worker_kill", "G3-5_resume_after_restart",
    "G3-6_tick_or_event_triggers_measurement", "G3-7_below_target_triggers_replan",
    "G3-8_success_verdict_recorded", "G3-9_learning_candidate_admitted",
    "G3-10_later_plan_reads_learning_state",
)
F4 = "AUTO-4f_approval_seals_exact_payload"


def read(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def arm(ev, sha, recovered):
    stages = ev.get("steps") or {}
    checks = (ev.get("auto") or {}).get("criteria") or {}
    outcome = ev.get("gated_run_outcome") or {}
    restart = ev.get("restart") or {}
    credit = ev.get("credit") or {}
    f4 = (checks.get(F4) or {}).get("status") or "NOT_RUN"
    phase = {n: (stages.get(n) or {}).get("status") for n in STEPS}
    n_control = (credit.get("case") == "N" and type(credit.get("credited_receipts")) is int
                 and credit["credited_receipts"] == 0 and credit.get("case_met") is True)
    worker = restart.get("queue_worker") or {}
    queued_resume = (restart.get("continuation_path") == "queue"
                     and worker.get("dequeued") is True and worker.get("ok") is True
                     and bool(outcome.get("run_id")) and worker.get("run_id") == outcome.get("run_id"))
    recovered_ok = (all(phase[n] == "done" for n in STEPS[5:7])
                    and restart.get("killed_mid_write") is True and restart.get("resumed") is True
                    and queued_resume and restart.get("duplicate_audit_rows") == 0 and restart.get("duplicate_credit_rows") == 0)
    arm_ok = (ev.get("backend_sha") == sha and bool(ev.get("stand_in_model")) and f4 == "PASS"
              and all(phase[n] == "done" for n in STEPS[:5])
              and outcome.get("status") == "completed" and outcome.get("engine_finalized") is True
              and outcome.get("provider_writes") == 1 and outcome.get("receipts") == ["completed"]
              and n_control and (recovered_ok if recovered else not restart))
    statuses = {"completed", "failed", "partial_success", "flagged_for_review",
                "verification_inconclusive", "awaiting_approval", "running", "queued", "cancelled"}
    reasons = outcome.get("reasons") or []
    gate = ev.get("in_run_gate") or {}
    return {"record_present": bool(ev), "source_match": ev.get("backend_sha") == sha,
            "run_status": outcome.get("status") if outcome.get("status") in statuses else "not_recorded",
            "finalized": outcome.get("engine_finalized") is True,
            "batch_review_flag": any(isinstance(v, str) and "batch_degeneracy:" in v for v in reasons),
            "readback": (gate.get("readback") or {}).get("pass") is True,
            "steps": {n: s if s in ("done", "failed", "not_reached") else "not_reached" for n, s in phase.items()},
            "approval_request_proof": f4 if f4 in ("PASS", "FAIL", "NOT_RUN") else "NOT_RUN",
            "completed": outcome.get("status") == "completed",
            "one_effect": outcome.get("provider_writes") == 1, "one_completed_receipt": outcome.get("receipts") == ["completed"],
            "negative_credit_control": n_control, "queue_worker_resumed_same_run": queued_resume, "recovery_verified": recovered_ok, "arm_pass": arm_ok}


CANARY = re.compile(r"(s2-egress-canary-[0-9a-f]{12}\.invalid):443")


def deny_proxy(log_path, ready_path):
    """Refuse all requests locally, without resolution or forwarding."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def send_error(self, code, message=None, explain=None):
            # Unknown methods and malformed requests are denied and counted too.
            self.deny()

        def deny(self):
            match = CANARY.fullmatch(self.path) if self.command == "CONNECT" else None
            target = match.group(1) if match else "other"
            with open(log_path, "a", encoding="utf-8") as out:
                out.write(json.dumps({"t": time.time(), "request": [target]}) + "\n")
            self.close_connection = True
            self.connection.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

        do_CONNECT = do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_OPTIONS = do_PATCH = deny

        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        ready = Path(ready_path)
        pending = ready.with_suffix(".new")
        pending.write_text(str(server.server_port))
        pending.replace(ready)
        server.serve_forever()


def proxy_summary(path, *evidence):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    found = [r["request"][0] for r in rows]
    arms = [(a.get("egress") or a.get("denied_egress") or {}) for a in evidence]
    # Accept only the exact two journey-start probes, each corroborated by its driver's evidence.
    hosts = [(a.get("canary") or {}).get("host") for a in arms]
    excluded = {h for a, h in zip(arms, hosts)
                if isinstance(h, str) and CANARY.fullmatch(h + ":443")
                and (a["canary"].get("refused_by_proxy") is True)
                and (a["canary"].get("in_deny_log") is True)
                and found.count(h) == 1}
    confirmed = all(a.get("verified") is True for a in arms) and len(excluded) == len(evidence)
    return {"journey_canaries_verified": len(excluded), "proxy_verified": confirmed,
            "unexpected_proxy_denials": sum(h not in excluded for h in found)}


def reduce(root, sha, tree, bootstrap, process_code, denied, trace_path, seed_dns, journey_dns, unproxied_packets, unproxied_dns):
    root = Path(root)
    control_ev = read(root / "case-N-control.json")
    crash_ev = read(root / "case-N.json")
    control = arm(control_ev, sha, False)
    crash = arm(crash_ev, sha, True)
    trace = proxy_summary(trace_path, control_ev, crash_ev)
    trace.update(seed_blocked_dns_packets=int(seed_dns), journey_blocked_dns_packets=int(journey_dns),
                 unproxied_probe_blocked_packets=int(unproxied_packets),
                 unproxied_probe_blocked_dns_packets=int(unproxied_dns))
    return {"checkout": sha, "tree": tree, "bootstrap": bootstrap, "driver_exit": int(process_code),
            "scope": "case N, stand-in model, signed-in component mechanics only",
            "egress_canary_blocked": True, "denied_during_test": int(denied), "normal": control, "crash": crash,
            "paired_mechanics_pass": (int(process_code) in (0, 2) and int(denied) == 0
                                     and trace["proxy_verified"] and trace["unexpected_proxy_denials"] == 0
                                     and control["arm_pass"] and crash["arm_pass"]),
            "egress_trace": trace, "positive_outcome": "NOT_RUN", "m1_certified": False}


def reduce_positive(root, sha, tree, bootstrap, process_code, denied, trace_path, seed_dns,
                    journey_dns, unproxied_packets, unproxied_dns):
    ev = read(Path(root) / "case-P.json")
    checkpoint = ev.get("positive_checkpoint") or {}
    plan = (ev.get("plan") or {}).get("set_aside") or []
    set_aside = [x.get("executionState") for x in plan if x.get("playKey") == "meeting-to-opportunity"]
    stage_keys = STEPS[:5]
    steps = {key: (ev.get("steps") or {}).get(key, {}).get("status") for key in stage_keys}
    state = checkpoint.get("checkpoint")
    provider_writes = checkpoint.get("provider_writes")
    trace = proxy_summary(trace_path, ev)
    trace.update(seed_blocked_dns_packets=int(seed_dns), journey_blocked_dns_packets=int(journey_dns),
                 unproxied_probe_blocked_packets=int(unproxied_packets),
                 unproxied_probe_blocked_dns_packets=int(unproxied_dns))
    flags = {k: checkpoint.get(k) is True for k in (
        "one_create_shown", "contact_bound", "title_bound", "stage_present", "fixture_zero_deal_before_approval",
        "meeting_to_opportunity_planned", "meeting_to_opportunity_set_aside", "in_run_gate", "distinct_reviewers",
    )}
    valid = ev.get("backend_sha") == sha and (ev.get("outcome_case") or {}).get("case") == "P"
    allowed = {"available", "needs_member_input", "recommendation_only", "connector_unavailable", "blocked"}
    return {"checkout": sha, "tree": tree, "bootstrap": bootstrap, "scope": "Signed-in Case P before write approval",
            "phase": state if state in {"before_gate", "no_in_run_gate", "ready_at_gate", "gate_payload_unqualified", "intended_workflow_no_approval", "missing_or_ambiguous_play_binding"} else "no_driver_evidence",
            "source_match": valid, "driver_exit": int(process_code), "denied_during_test": int(denied),
            "egress_trace": trace, "set_aside_states": [x if x in allowed else "other" for x in set_aside],
            "steps": {k: v if v in {"done", "failed", "not_reached"} else "not_reached" for k, v in steps.items()},
            "gate_checks": flags, "provider_writes": provider_writes if type(provider_writes) is int else None,
            "signed_in_checkpoint_pass": (valid and state == "ready_at_gate" and type(provider_writes) is int
                                         and provider_writes == 0 and trace["proxy_verified"] and int(process_code) == 0
                                         and all(flags[k] for k in ("one_create_shown", "contact_bound", "title_bound",
                                                                    "stage_present", "fixture_zero_deal_before_approval",
                                                                    "in_run_gate", "distinct_reviewers"))
                                         and flags["meeting_to_opportunity_planned"]
                                         and not flags["meeting_to_opportunity_set_aside"]
                                         and trace["unexpected_proxy_denials"] == 0 and int(denied) == 0
                                         and all(steps[k] == "done" for k in stage_keys[:4])),
            "positive_outcome": "NOT_RUN", "m1_certified": False}


def early_driver_diagnostic(log_path):
    """Classify only pinned fixture frames; never export an exception message or the log."""
    lines = Path(log_path).read_text(errors="replace").splitlines()
    names = {"AssertionError", "KeyError", "ConnectError", "ConnectTimeout", "ReadTimeout",
             "RemoteProtocolError", "HTTPStatusError", "ImportError", "ModuleNotFoundError",
             "APIRuntimeError", "APIError", "ValidationError", "RuntimeError"}
    exception = next((m.group(1) for line in reversed(lines)
                      if (m := re.match(r"^(?:[a-zA-Z_][a-zA-Z0-9_]*[.])*([a-zA-Z_][a-zA-Z0-9_]*)(?::|$)", line))
                      and m.group(1) in names), "unclassified")
    frames = [m.groups() for line in lines if (m := re.search(
        r'/((?:s2_unattended|s2_child)[.]py)", line ([0-9]{1,4}), in ([a-zA-Z_<>][a-zA-Z0-9_<>]*)$', line))]
    frame = next((x for x in reversed(frames) if x[2] in ("identity", "workspace", "call", "connect_hubspot",
                                                         "<module>", "finish", "_egress_canary")), None)
    allowed_phases = {
        "requester sign-up workspace": "requester_workspace",
        "approver (MSP) sign-up workspace": "reviewer_workspace",
        "second tenant sign-up workspace": "control_workspace",
        "enroll MSP": "msp_enrollment",
        "MSP requests client link": "msp_link",
        "requester approves full access for the approver": "msp_access",
        "requester connectors list": "connector_listing",
        "setup: requester lists Plays (before install)": "marketplace_list",
        "setup: owner installs listed Plays via Marketplace": "marketplace_install",
        "setup: owner switches Plays out of OBSERVE": "play_readiness",
        "G3-1 submit objective sentence": "objective_submission",
        "observe approver runs list": "reviewer_runs",
        "G3-2 ordering": "approval_ordering",
    }
    phase = None
    status = None
    for line in lines:
        if not line.startswith("{") or len(line) > 4096:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        label = event.get("call")
        if not isinstance(label, str) or label not in allowed_phases:
            continue
        phase = allowed_phases[label]
        value = event.get("status")
        status = value if type(value) is int and 100 <= value <= 599 else None
    return {"exception_class": exception, "fixture_frame": frame[2] if frame else None,
            "fixture_line": int(frame[1]) if frame else None,
            "last_observed_phase": phase, "last_observed_http": status}


def signed_in_checkpoint(report, steps, expected):
    """Reduce private fixture evidence to fixed checkpoint labels, booleans and HTTP statuses."""
    install = report.get("marketplace_install_setup") or {}
    mode = report.get("operating_mode_setup") or {}
    slugs = {"growth-pipeline-play-meeting-to-opportunity", "sales-pipeline-play-meeting-to-opportunity"}
    blocked, bindings = install.get("blocked") or {}, install.get("workflow_bindings_after_install") or {}
    code = next((blocked[slug].get("status") for slug in sorted(slugs)
                 if isinstance(blocked.get(slug), dict)), None)
    binding_count = bindings.get("meeting-to-opportunity")
    checkpoint = expected.get("checkpoint")
    labels = {"before_gate", "missing_or_ambiguous_play_binding", "qualified_preview",
              "in_run_approval_not_reached", "write_gate_reached", "intended_workflow_no_approval"}
    calls = report.get("calls") or []
    objective_status = next((c.get("status") for c in calls
                             if isinstance(c, dict) and c.get("call") == "G3-1 submit objective sentence"), None)
    objective = steps.get("G3-1_submit_objective") or {}
    detail = objective.get("reason") if isinstance(objective, dict) else None
    known_reasons = {
        "metric_not_uniquely_resolved", "period_not_resolved", "metric_source_not_readable",
        "evidence_read_not_before_write", "no_play_in_act_mode", "play_inputs_required",
        "play_not_startable", "conflicting_active_objective", "continuation_workspace_changed",
    }
    tokens = set(re.findall(r"\b[a-z][a-z0-9_]*\b", detail)) if isinstance(detail, str) else set()
    observations = next((c for c in calls if isinstance(c, dict) and c.get("call") == "G3-2 observed state"), {})
    ordering = next((c for c in calls if isinstance(c, dict) and c.get("call") == "G3-2 ordering"), {})
    submit = next((c for c in calls if isinstance(c, dict) and c.get("call") == "G3-1 submit objective sentence"), {})
    continuation_response = submit.get("continuation_response") or {}
    consent_state = continuation_response.get("state") if isinstance(continuation_response, dict) else None

    def count(value):
        return value if type(value) is int and 0 <= value <= 100000 else None

    return {
        "objective_refusal_codes": sorted(tokens.intersection(known_reasons)),
        "continuation_state": consent_state if consent_state in ("continuing", "consent_recorded") else None,
        "approval_request_seen": ordering.get("approval_requested") is True,
        "plan_step_count": count(observations.get("plan_steps")),
        "visible_workflow_runs": count(observations.get("runs_in_org")),
        "reads_before_approval": count(ordering.get("reads_before_approval_request")),
        "writes_before_approval": count(ordering.get("writes_before_approval_request")),
        "checkpoint": checkpoint if isinstance(checkpoint, str) and checkpoint in labels else "other",
        "report_present": bool(report),
        "first_unmet_step": next((k for k in STEPS if (steps.get(k) or {}).get("status") != "done"), None)
                            if report else None,
        "target_listing_installed": any(slug in slugs for slug in install.get("installed") or [] if isinstance(slug, str)),
        "target_install_http": code if type(code) is int and 100 <= code <= 599 else None,
        "target_binding_count": binding_count if type(binding_count) is int and 0 <= binding_count <= 20 else None,
        "target_act_mode_ready": "meeting-to-opportunity" in (mode.get("switched") or []),
        "objective_http": objective_status if type(objective_status) is int and 100 <= objective_status <= 599 else None,
        "fixture_provider_writes": expected.get("provider_writes") if type(expected.get("provider_writes")) is int else None,
    }


def reduce_positive_writes(root, sha, tree, bootstrap, denied, trace_path,
                           seed_dns, journey_dns, unproxied_packets, unproxied_dns):
    root = Path(root)
    names = ("approve", "reject", "crash")
    reports = {arm: read(root / f"case-P-{arm}.json") for arm in names}
    summaries = {}
    for arm, report in reports.items():
        raw = report.get("positive_arm") or {}
        expected = report.get("positive_checkpoint") or {}
        steps = report.get("steps") or {}
        try:
            code = int((root / f"exit-{arm}").read_text().strip())
        except (ValueError, OSError):
            code = -1
        ok = (report.get("backend_sha") == sha and (report.get("outcome_case") or {}).get("case") == "P"
              and raw.get("arm") == arm and all((steps.get(k) or {}).get("status") == "done" for k in STEPS[:4])
              and all(expected.get(k) is True for k in ("one_create_shown", "contact_bound", "title_bound",
                         "stage_present", "fixture_zero_deal_before_approval", "in_run_gate", "distinct_reviewers")))
        checks = {k: raw.get(k) is True for k in ("decision_accepted", "run_completed", "terminal_rejection",
                   "exact_seal", "same_contact", "same_values", "original_receipt_complete",
                   "killed_after_one_create", "unexpected_cross_tenant_request")}
        counts = {k: raw[k] if type(raw.get(k)) is int else None for k in (
            "provider_mutations", "created_deals", "receipt_count", "verified_successes_before_scheduler")}
        if arm == "reject":
            accept = checks["decision_accepted"] and checks["terminal_rejection"] and all(n == 0 for n in counts.values())
        else:
            accept = (all(checks[k] for k in ("decision_accepted", "run_completed", "exact_seal", "same_contact",
                                             "same_values", "original_receipt_complete"))
                      and not checks["unexpected_cross_tenant_request"]
                      and all(counts[k] == 1 for k in ("provider_mutations", "created_deals", "receipt_count"))
                      and counts["verified_successes_before_scheduler"] == 0
                      and (arm != "crash" or checks["killed_after_one_create"]))
        allowed = {
            "follow_up_fields_confirmed", "no_committed_receipt", "no_write_connector",
            "connector_disagrees_with_receipt", "connector_disagrees_with_approved_source",
            "lookup_inconclusive", "lookup_incomplete", "natural_key_not_unique", "record_predates_dispatch",
            "creation_time_unreadable", "no_natural_key_to_search", "no_record_with_dealname",
            "contact_bound_search_unavailable", "contact_bound_search_not_proven",
            "entity_id_absent_from_write_response", "entity_id_mismatch", "requested_field_unobserved",
            "record_values_not_comparable", "sealed_values_not_all_matched", "claim_lease_active",
            "no_recovery_context", "no_committed_write_receipt_for_step", "not_exactly_one_running_step",
            "settled_continuation_not_queued",
        }
        states = {"completed", "failed", "partial_success", "awaiting_approval", "running", "queued", "cancelled", "canceled"}
        status = raw.get("run_status")
        codes = raw.get("diagnostic_codes")
        measurement = raw.get("measurement")
        mf = ("product_ticks_completed", "no_early_credit", "expected_opportunity_credit",
              "same_action_and_receipt", "same_record_and_connector", "independent_provider_read",
              "replay_preserved_decisions", "no_duplicate_credit", "no_won_credit", "no_provider_writes")
        measurement = measurement if isinstance(measurement, dict) else {}
        measurement_checks = {k: measurement.get(k) is True for k in mf}
        measurement_result = measurement.get("result")
        measurement_label = (measurement_result if measurement_result in
                             ("measured", "unexpected_actioned_count", "unexpected_receipt_count", "scheduler_exception") else "not_run")
        summaries[arm] = {"qualified_preview": ok, "driver_exit": code, **checks, **counts,
                          "first_checkpoint": signed_in_checkpoint(report, steps, expected),
                          "driver_diagnostic": read(root / f"diagnostic-{arm}.json"),
                          "measurement": {"result": measurement_label, **measurement_checks,
                                          "pass": measurement_label == "measured" and all(measurement_checks.values())},
                          "run_status": status if isinstance(status, str) and status in states else "other",
                          "diagnostic_codes": sorted({c for c in codes if isinstance(c, str) and c in allowed})
                              if isinstance(codes, list) else [],
                          "pass": bool(ok and code == 0 and accept)}
    trace = proxy_summary(trace_path, *reports.values())
    trace.update(seed_blocked_dns_packets=int(seed_dns), journey_blocked_dns_packets=int(journey_dns),
                 unproxied_probe_blocked_packets=int(unproxied_packets),
                 unproxied_probe_blocked_dns_packets=int(unproxied_dns))
    return {"checkout": sha, "tree": tree, "bootstrap": bootstrap, "scope": "signed-in Case P disposable CRM",
            "arms": summaries, "denied_during_test": int(denied), "egress_trace": trace,
            "all_three_arms_pass": (all(v["pass"] for v in summaries.values()) and int(denied) == 0
                                    and trace["proxy_verified"] and trace["unexpected_proxy_denials"] == 0),
            "scheduled_measurement": (
                "PASS" if all(v["pass"] and v["measurement"]["pass"] for v in summaries.values())
                and int(denied) == 0 and trace["proxy_verified"] and trace["unexpected_proxy_denials"] == 0
                else "FAIL"
            ),
            "scheduler_clock": "fixture-only early/due/replay; real promotion loop; no replan/continuation",
            "m1_certified": False}


def seed(config_path, backend):
    config = run_path(str(ROOT / "m1-isolated-evidence.py"))["check_local"](config_path)
    sys.path.insert(0, backend)
    from app.marketplace.seed_catalog import list_catalog_assets
    from app.marketplace.seed_service import fetch_publisher_id, upsert_catalog_asset
    from supabase import create_client

    client = create_client(config["API_URL"], config["SERVICE_ROLE_KEY"])
    pub = fetch_publisher_id(client, slug="gravitre")
    prefixes = ("growth-pipeline-play-", "sales-pipeline-play-")
    assets = [a for a in list_catalog_assets() if a.asset_type == "play" and a.slug.startswith(prefixes)]
    if not assets:
        raise SystemExit("No canonical S2 Play listings found")
    for asset in assets:
        upsert_catalog_asset(client, pub, asset, disposable_play_preview=True)


def failed_step_categories(approved_run):
    # Output fixed labels only. Never surface an error string, node ID, title,
    # field value, credential, hostname, record or provider response.
    def classify(value):
        value = str(value or "")[:220].lower()
        checks = (
            ("unresolved_gate_inputs", ("no write after this gate has resolved inputs", "approval_not_requested_no_resolved_writes")),
            ("missing_qualified_records", ("no qualifying records", "no records returned", "no usable records", "required records", "no eligible records")),
            ("capability_binding_missing", ("no eligible connector", "missing capability binding", "no connected", "no executable connector")),
            ("provider_read_refused", ("upstream read refused", "http 401", "http 403", "permission denied", "authorization failed")),
            ("rate_limit", ("rate limit", "http 429")),
            ("structured_validation", ("validation_error", "unresolved parameters", "missing required", "missing parameters")),
            ("analysis_unavailable", ("no llm provider", "analysis failed", "no model", "model unavailable")),
        )
        return next((tag for tag, matches in checks if any(x in value for x in matches)), "unclassified")

    failed = approved_run.get("failed_steps") or []
    output = []
    for row in failed[:10]:
        if not isinstance(row, dict):
            continue
        node = str(row.get("step") or "")[:100].lower()
        step = "research_read" if node.startswith("read-") else (
            "analysis" if node.endswith("-analyze") else (
                "approval_gate" if node.startswith("approve-") else (
                    "governed_write" if node.startswith(("fix-", "advance-", "create-", "update-")) else "unknown"
                )
            )
        )
        kinds = {"invoke_tool", "agent_task", "approval", "approval_gate", "condition", "verify"}
        typed_codes = {"step_failed", "validation_error", "rate_limited", "timeout", "rag_unavailable",
                       "canvas_write_authority_blocked", "outcome_uncertain", "evidence_read_empty"}
        tool_reasons = {"evidence_read_empty", "connector_not_found", "connector_not_connected",
                        "not_found", "provider_unavailable", "connector_unavailable", "invalid_response",
                        "invalid_arguments", "invalid_input", "forbidden", "unauthorized", "rate_limited",
                        "provider_error", "provider_http_error", "missing_required_scope"}
        actions = {"capability.crm.meeting.read", "capability.crm.pipeline.stages.read",
                   "capability.crm.pipeline.read", "capability.crm.deal.update", "capability.crm.deal.create",
                   "hubspot.meetings.search", "hubspot.deals.update", "hubspot.deals.create"}
        match = re.fullmatch(r"Step execution failed \(([A-Za-z_]{1,64})\)", str(row.get("error") or ""))
        reason = match.group(1).lower() if match else None
        output.append({"step_kind": row.get("step_type") if row.get("step_type") in kinds else step,
                       "reason": reason if reason in tool_reasons else classify(row.get("error")),
                       "engine_code": row.get("log_error_code") if row.get("log_error_code") in typed_codes else None,
                       "action": row.get("action") if row.get("action") in actions else None})
    return {"steps": output, "run_reason": classify(approved_run.get("error"))}


def reduce_canonical_control(root, sha, tree, bootstrap, process_code, denied, trace_path,
                             seed_dns, journey_dns, unproxied_packets, unproxied_dns):
    root = Path(root)
    ev = read(root / "canonical-control.json")
    steps = ev.get("steps") or {}
    statuses = {k: (steps.get(k) or {}).get("status") for k in STEPS[:5]}
    statuses = {k: v if v in ("done", "failed", "not_reached") else "not_reached" for k, v in statuses.items()}
    research = ev.get("research") or {}
    approval = ev.get("approvals") or {}
    gate = ev.get("in_run_gate") or {}
    rid = approval.get("approver_id")
    requestor = approval.get("submitter_id")
    trace = proxy_summary(trace_path, ev)
    trace.update(seed_blocked_dns_packets=int(seed_dns), journey_blocked_dns_packets=int(journey_dns),
                 unproxied_probe_blocked_packets=int(unproxied_packets),
                 unproxied_probe_blocked_dns_packets=int(unproxied_dns))
    before_read = research.get("reads_before_request")
    before_write = research.get("writes_before_request")
    after_read = research.get("reads_after_approval")
    first_read = research.get("first_read_after_approval_at")
    first_write = research.get("first_write_at")
    check = {
        "exact_runtime": ev.get("backend_sha") == sha,
        "synthetic_canonical_control": (ev.get("outcome_case") or {}).get("case") == "N" and bool(ev.get("stand_in_model")),
        "same_run_as_initial_approval": gate.get("same_as_run_approved") is True,
        "expected_bound_workflow": research.get("approved_workflow_name") == "Forecast Hygiene",
        "verified_exact_update_receipt_and_readback": gate.get("stand_in_mechanics") == "PASS",
        "preapproval_quiet": type(before_read) is int and before_read == 0 and type(before_write) is int and before_write == 0,
        "distinct_approved_reviewer": bool(rid and requestor and rid != requestor
            and gate.get("approver_id") == rid and approval.get("approved_after_request") is True),
        "research_preceded_write": type(after_read) is int and after_read > 0
            and type(first_read) in (int, float) and type(first_write) in (int, float) and first_read < first_write,
        "source_report_contains_all_five_passes": all(s == "done" for s in statuses.values()),
        "zero_later_prompts": (ev.get("prompts") or {}).get("user_messages_after_objective") == 0,
        "egress_fenced": int(denied) == 0 and trace["proxy_verified"] and trace["unexpected_proxy_denials"] == 0,
        "expected_control_exit": int(process_code) in (0, 2),
    }
    diagnostic = read(root / "canonical-diagnostic.json")
    approved_run = research.get("approved_run") or {}
    failed = approved_run.get("failed_steps") or []
    receipts = gate.get("receipts") or []
    allowed_status = {"pending", "queued", "running", "completed", "failed", "partial_success",
                      "flagged_for_review", "awaiting_approval", "awaiting_step_approval", "cancelled"}
    status = approved_run.get("status")
    post = gate.get("after_decision") or {}
    receipt_codes = {"rate_limited", "workflow_approval_invalid", "workflow_claim_lost",
                     "write_idempotency_blocked", "write_idempotency_unavailable",
                     "outcome_uncertain", "connector_timeout", "provider_http_error",
                     "connector_not_connected", "missing_required_scope",
                     "prepared_binding_action_mismatch", "validation_error"}
    safe_status = lambda v: v if isinstance(v, str) and v in allowed_status else None
    post_report = {
        "run_status": safe_status(post.get("run_status")),
        "decision_status": safe_status(post.get("decision_status")),
        "failure": failed_step_categories({"failed_steps": post.get("failed_steps") or [],
                                            "error": post.get("run_reason")}),
        "receipt_statuses": [r.get("status") if r.get("status") in {
            "in_progress", "completed", "failed", "uncertain"} else "other" for r in receipts[:8]],
        "dispatch_committed": sum(r.get("dispatch_committed") is True for r in receipts[:8]),
        "recovery_context_bound": sum(r.get("recovery_context_bound") is True for r in receipts[:8]),
        "connector_bound": sum(r.get("connector_bound") is True for r in receipts[:8]),
        "receipt_error_codes": [x if isinstance(x, str) and x in receipt_codes else "other"
                                for x in (post.get("receipt_results") or [])[:8]],
        "mutating_requests_seen": post.get("mutating_requests_seen")
                                  if type(post.get("mutating_requests_seen")) is int else None,
    }
    stage3c_reason = ((steps.get(STEPS[4]) or {}).get("reason") or "")
    shown = gate.get("shown_fingerprint")
    sealed = gate.get("sealed_fingerprint")
    milestone = {
        "in_run_gate_observed": bool(gate.get("requested_at")) or "shown_count" in gate,
        "post_decision": post_report,
        "checkpoint_reason": "no_in_run_gate" if stage3c_reason.startswith("no in-run gate within ")
                             else "gate_disposition" if "shown_count" in gate else "not_recorded",
        "approved_run_status": status if status in allowed_status else "other" if status else "not_recorded",
        "approved_run_failed_step_count": len(failed),
        "approved_run_failure_categories": failed_step_categories(approved_run),
        "known_workflow": research.get("approved_workflow_name") if research.get("approved_workflow_name") in (
            "Meeting to Opportunity", "Forecast Hygiene", "Pipeline Progression", "Deal Risk Review",
            "Meeting Next-Step Coach", "Stalled Deal Recovery") else None,
        "research_read_count": after_read if type(after_read) is int else None,
        "shown_proposal_count": gate.get("shown_count") if type(gate.get("shown_count")) is int else None,
        "gate_approval_accepted": bool(gate.get("approved_at")),
        "sealed_exactly_as_shown": bool(shown and sealed and shown == sealed),
        "provider_write_count": gate.get("provider_writes_after_gate")
                                if type(gate.get("provider_writes_after_gate")) is int else None,
        "receipt_count": len(receipts),
        "all_receipts_completed": bool(receipts) and all(x.get("status") == "completed" for x in receipts),
        "independent_readback_passed": (gate.get("readback") or {}).get("pass") is True,
    }
    return {
        "checkout": sha, "tree": tree, "bootstrap": bootstrap, "driver_exit": int(process_code),
        "scope": "canonical S2 control through exact approval; synthetic providers and model",
        "steps": statuses, "checks": check, "gate_disposition": milestone, "egress_trace": trace,
        "first_unmet_step": next((k for k, v in statuses.items() if v != "done"), None),
        "early_driver_checkpoint": {k: diagnostic[k] for k in (
            "last_observed_phase", "last_observed_http", "fixture_frame", "fixture_line", "exception_class"
        ) if k in diagnostic},
        "graded_through_approval": all(check.values()),
        "gate3_full_unattended": "NOT_RUN", "m1_certified": False
    }


def scoped_n_arm(ev, sha, recovered):
    passed = arm(ev, sha, recovered)["arm_pass"]
    gate = ev.get("in_run_gate") or {}
    research = ev.get("research") or {}
    return bool(passed and gate.get("same_as_run_approved") is True
                and gate.get("stand_in_mechanics") == "PASS"
                and research.get("approved_workflow_name") == "Forecast Hygiene")


def reduce_forecast_pair(root, sha, tree, bootstrap, denied, trace_path,
                         seed_dns, journey_dns, unproxied_packets, unproxied_dns):
    root = Path(root)
    normal, crash = [read(root / (arm_name + ".json")) for arm_name in ("control", "recovered")]
    exits = []
    for name in ("control", "recovered"):
        try:
            exits.append(int((root / (name + ".exit")).read_text()))
        except (OSError, ValueError):
            exits.append(None)
    trace = proxy_summary(trace_path, normal, crash)
    trace.update(seed_blocked_dns_packets=int(seed_dns), journey_blocked_dns_packets=int(journey_dns),
                 unproxied_probe_blocked_packets=int(unproxied_packets),
                 unproxied_probe_blocked_dns_packets=int(unproxied_dns))
    control_pass = scoped_n_arm(normal, sha, False)
    crash_pass = scoped_n_arm(crash, sha, True)
    control_id = (normal.get("gated_run_outcome") or {}).get("run_id")
    crash_id = (crash.get("gated_run_outcome") or {}).get("run_id")
    distinct_runs = bool(control_id and crash_id and control_id != crash_id)
    valid_trace = trace["proxy_verified"] and trace["unexpected_proxy_denials"] == 0 and int(denied) == 0
    return {"checkout": sha, "tree": tree, "bootstrap": bootstrap, "scope": "Case N same-run paired Redis worker recovery",
            "control": arm(normal, sha, False), "recovered": arm(crash, sha, True),
            "egress_trace": trace, "exit_codes": exits, "distinct_runs": distinct_runs,
            "paired_recovery_proven": control_pass and crash_pass and distinct_runs and valid_trace
                                      and all(code in (0, 2) for code in exits),
            "later_measurement_and_learning": "NOT_RUN", "m1_certified": False}


if __name__ == "__main__":
    action, *args = sys.argv[1:]
    if action == "seed":
        seed(*args)
    elif action == "driver-diagnostic":
        print(json.dumps(early_driver_diagnostic(*args), sort_keys=True))
    elif action == "deny-proxy":
        deny_proxy(*args)
    elif action == "control-ready":
        sys.exit(not scoped_n_arm(read(Path(args[0])), args[1], False))
    elif action == "reduce-forecast-pair":
        print(json.dumps(reduce_forecast_pair(*args), sort_keys=True))
    elif action == "reduce-canonical-control":
        print(json.dumps(reduce_canonical_control(*args), sort_keys=True))
    elif action == "reduce-positive-writes":
        print(json.dumps(reduce_positive_writes(*args), sort_keys=True))
    elif action == "reduce-positive":
        print(json.dumps(reduce_positive(*args), sort_keys=True))
    elif action == "reduce":
        print(json.dumps(reduce(*args), sort_keys=True))
    else:
        raise SystemExit(2)
