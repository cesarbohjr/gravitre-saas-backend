"""Prepare the immutable CRM fixture for single-objective positive recovery.
No application module is rewritten; the child receives the signed-in workspace.
"""
from pathlib import Path
import hashlib
import sys

from prepare_m1_targeted_signed_in_entry import adapt_driver, adapt_model, change_once

root = Path(sys.argv[1])
driver = root / "s2_unattended.py"
model = root / "s2_stand_in_model.py"
child = root / "s2_child.py"
scheduler = root / "s2_case_p_scheduler.py"
s = adapt_driver(driver.read_bytes())
# Additional acceptance scenario: the authenticated member explicitly chooses a
# count and calendar window; the original sentence-only fixture stays immutable.
s = change_once(s, 'STATEMENT = "Increase sales next month"',
                'STATEMENT = "Create 100 sales opportunities this month"')
s = change_once(s, 'json={"statement": STATEMENT, **({"continuation": CONTINUATION} if CONTINUATION else {})}))',
                'json={"statement": STATEMENT, "metricKey": "opportunities_created", "target": 100, "period": "month", "definitionConfirmed": True, **({"continuation": CONTINUATION} if CONTINUATION else {})}))')
# Extend the existing bounded disposable staging carrier to the crash arm.
s = change_once(s, 'and CASE == "P" and P_ARM == "approve" and STAND_IN is not None',
                'and CASE == "P" and P_ARM in {"approve", "crash"} and STAND_IN is not None')
s = change_once(s, 'if CASE != "P" or P_ARM != "approve" or STAND_IN is None:',
                'if CASE != "P" or P_ARM not in {"approve", "crash"} or STAND_IN is None:')
s = change_once(s, '        r = http.put(f"/api/plays/{key}/installation", headers=requester,',
'''        from verified_play_installation import allow_action_mode
        binding_response = http.get(f"/api/plays/{key}/workflow-bindings", headers=requester)
        if not binding_response.is_success or not allow_action_mode(binding_response.json()):
            not_earned.append(key)
            continue
        r = http.put(f"/api/plays/{key}/installation", headers=requester,''')
s = change_once(s, 'def _awaiting(body):', '''def _awaiting(body):
    from pending_history import pending_workflow
    revision = (created or {}).get("revisionId")
    if not (progress or {}).get("revisionId"):
        return []
    if not revision or revision != (progress or {}).get("revisionId"):
        raise RuntimeError("approval not bound to original saved revision")
    from supabase import create_client
    scoped = pending_workflow(create_client(base, config["SERVICE_ROLE_KEY"]), org=requester_org,
        environment=qualification_environment_id, objective=oid, revision=revision,
        play="meeting-to-opportunity", workflow_id=next(iter(P_WORKFLOW_IDS)))
    if scoped is None:
        return []
    return [r for r in ((body or {}).get("runs") or []) if r.get("id")==scoped["id"]
            and (r.get("status") in ("awaiting_approval","pending_approval")
                or r.get("approval_status") in ("pending","awaiting","required"))]

def _unscoped_awaiting(body):''')
s = change_once(s, 'proc = _child("decide", run_id, reviewer["Authorization"], reviewer["x-org-id"])',
                'proc = _child("decide", run_id, reviewer["Authorization"], reviewer["x-org-id"], reviewer["x-environment"])')
# No grade is inferred from a successful write: check the original receipt and recovery audit.
s = change_once(s, '    P_RESULT["pass"] = bool(local_pass)', '''    from m1_unattended_observe import observe_recovery
    P_RESULT["recovery"] = observe_recovery(_svc(), org=requester_org,
        environment=qualification_environment_id, run=gate_run["id"], record=rid,
        preview=shown, outcome=_final_outcome(gate_run["id"]), restart=RESTART,
        duplicates=_restart_duplicates(gate_run["id"], OBJECTIVE["submitted_at"]), arm=P_ARM,
        stages=steps, separate=requester_id != approver_id, same_run=run_id == gate_run["id"],
        safety=SAFETY_EXTRA)
    P_RESULT["pass"] = bool(local_pass)''')
# Keep the real initial approval and recovery observations; export the later observations separately.
s = change_once(s, '    finish("Case P disposable signed-in arm", 0 if local_pass else 2)',
                '    finish("Case P disposable signed-in arm", 0 if local_pass else 2)')
m = adapt_model(model.read_bytes(), "f08f760d66cbff077b2c3355d9a31e53828973ead9720222bd32239c8ac28091")
c = child.read_text()
c = change_once(c, 'def decide(run_id: str, bearer: str, org_id: str) -> None:',
                'def decide(run_id: str, bearer: str, org_id: str, environment: str) -> None:')
c = change_once(c, 'headers = {"Authorization": bearer, "x-org-id": org_id}',
                'headers = {"Authorization": bearer, "x-org-id": org_id, "x-environment": environment}')
raw = scheduler.read_bytes()
if hashlib.sha256(raw).hexdigest() != "bfd6a8a152870dee42be80a943a370f5554294492b9bf54d3117be5cfcb72ed7":
    raise ValueError("scheduler fixture pin mismatch")
q = raw.decode()
q = change_once(q, 'from unittest.mock import patch', 'from unittest.mock import patch\nfrom app.services import strategy_performance_ledger as ranking')
q = change_once(q, '            patch.object(composer, "replan_due_objectives", return_value=None),',
                '            patch.object(composer, "_now", return_value=clock),\n            patch.object(ranking, "_now", return_value=clock),')
# The current product no longer exposes continue_due_objectives. No synthetic continuation.
q = change_once(q, '            patch.object(objective_continuation, "continue_due_objectives", no_continue),', '')
q = change_once(q, '    boundary = fixture_state.snapshot()', '''    from m1_unattended_observe import plan_state, observe_adaptation
    before = plan_state(client, org_id, objective_id)
    boundary = fixture_state.snapshot()''')
q = change_once(q, '    due = rows()', '    due = rows()\n    successor = plan_state(client, org_id, objective_id)')
q = change_once(q, '    replay = rows()', '    replay = rows()\n    repeated = plan_state(client, org_id, objective_id)')
# Check the terminal lifecycle on the same contract after the due/replay
# observations. Advance only the fixture's scheduler clock, not stored data.
q = change_once(q, '    replay = rows()\n    repeated = plan_state(client, org_id, objective_id)',
'''    replay = rows()
    repeated = plan_state(client, org_id, objective_id)
    terminal = {}
    terminal_replay = {}
    window = (before["contract"].get("target") or {}).get("window") or {}
    if window.get("end"):
        terminal_clock = datetime.fromisoformat(window["end"]).replace(tzinfo=timezone.utc) + timedelta(days=1)
        if terminal_clock > anchor + timedelta(hours=26):
            asyncio.run(tick(terminal_clock))
            terminal = plan_state(client, org_id, objective_id)
            asyncio.run(tick(terminal_clock))
            terminal_replay = plan_state(client, org_id, objective_id)''')
q = change_once(q, '"product_ticks_completed": ticks == [True, True, True],',
                '"product_ticks_completed": ticks == ([True]*5 if terminal else [True]*3),')
q = change_once(q, '    return {"result": "measured", **checks, "passed": all(checks.values())}',
'''    adaptation = observe_adaptation(client, org=org_id, objective=objective_id,
        run=run_id, before=before, successor=successor, repeated=repeated,
        verified=successes, measurement=checks, terminal=terminal, terminal_replay=terminal_replay)
    return {"result": "measured", **checks, "adaptation": adaptation, "passed": all(checks.values())}''')
for f,t in ((driver,s),(model,m),(child,c),(scheduler,q)):
    compile(t,str(f),"exec")
    f.write_text(t)
