"""Prepare a targeted replan probe from the pinned CRM scheduler fixture."""
import hashlib
import sys
from pathlib import Path

PIN="bfd6a8a152870dee42be80a943a370f5554294492b9bf54d3117be5cfcb72ed7"

def _once(source,old,new):
    if source.count(old)!=1:
        raise ValueError("pinned fixture seam changed")
    return source.replace(old,new,1)

def prepare(original):
    if hashlib.sha256(original).hexdigest()!=PIN:
        raise ValueError("wrong original CRM fixture")
    s=original.decode()
    s=_once(s,"import asyncio\n","import asyncio\nfrom contextlib import nullcontext\n")
    s=_once(s,'            patch.object(composer, "replan_due_objectives", return_value=None),',
              '            patch.object(composer, "_now", return_value=clock),')
    s=_once(s,'            patch.object(objective_continuation, "continue_due_objectives", no_continue),',
              '            (patch.object(objective_continuation, "continue_due_objectives", no_continue)\n'
              '             if hasattr(objective_continuation, "continue_due_objectives") else nullcontext()),')
    s=_once(s,'    boundary = fixture_state.snapshot()\n', '''    def saved_plan():
        goal = composer.load_objective(client, org_id, objective_id) or {}
        plan = goal.get("plan") or {}
        impact = plan.get("estimated_impact") or {}
        steps = plan.get("proposed_steps") or []
        contract = (goal.get("success_metrics") or {}).get("contract") or {}
        return {"id": plan.get("id"), "scope": impact.get("environmentId"),
                "contract_scope": contract.get("environmentId"), "metric": contract.get("metricKey"),
                "active": goal.get("status") == "active", "planned_at": impact.get("planned_at"),
                "reason": impact.get("reason"), "order": [step.get("playKey") for step in steps],
                "selected_samples": ((steps[0].get("strategyEvidence") or {}).get("decidedSamples")) if steps else None}

    earlier_plan = saved_plan()
    boundary = fixture_state.snapshot()
''')
    s=_once(s,'    final = fixture_state.snapshot()\n','''    after_measurement = saved_plan()
    later_plan = after_measurement
    after_replan_replay = after_measurement
    joined_replan = arm == "approve"
    if joined_replan and earlier_plan["id"] and earlier_plan["planned_at"]:
        scheduled = max(
            anchor + timedelta(hours=27),
            datetime.fromisoformat(earlier_plan["planned_at"].replace("Z", "+00:00"))
            + composer.REPLAN_EVERY + timedelta(seconds=1),
        )
        asyncio.run(tick(scheduled))
        later_plan = saved_plan()
        asyncio.run(tick(scheduled + timedelta(seconds=1)))
        after_replan_replay = saved_plan()
    final = fixture_state.snapshot()
''')
    s=_once(s,'        "product_ticks_completed": ticks == [True, True, True],',
              '        "product_ticks_completed": ticks == ([True] * (5 if joined_replan else 3)),')
    s=_once(s,'    return {"result": "measured", **checks, "passed": all(checks.values())}\n','''    if joined_replan:
        # A stale scheduler tick alone is not evidence of a learned ranking.
        source_play = (_meta(actions[0]).get("play_key") if len(actions) == 1 else None)
        old_order, new_order = earlier_plan["order"], later_plan["order"]
        checks["measurement_does_not_revise_early"] = bool(earlier_plan["id"] and
            earlier_plan["id"] == after_measurement["id"])
        checks["later_revision_saved_in_exact_scope"] = bool(
            later_plan["id"] and later_plan["id"] != earlier_plan["id"] and later_plan["active"]
            and earlier_plan["active"] and earlier_plan["scope"] and earlier_plan["scope"] ==
            earlier_plan["contract_scope"] == later_plan["scope"] == later_plan["contract_scope"]
            and earlier_plan["metric"] == later_plan["metric"] == METRIC)
        checks["later_saved_order_uses_measured_play"] = bool(
            source_play and old_order and new_order and source_play in old_order
            and old_order[0] != source_play and new_order[0] == source_play
            and set(old_order) == set(new_order) and type(later_plan["selected_samples"]) is int
            and later_plan["selected_samples"] > 0)
        checks["replay_leaves_revision_unchanged"] = bool(later_plan["id"] and
            later_plan == after_replan_replay and credit(rows()) == due_credit)
    return {"result": "measured", **checks, "passed": all(checks.values())}
''')
    compile(s,"s2_case_p_scheduler.py","exec")
    return s

if __name__=="__main__":
    source,target=map(Path,sys.argv[1:])
    target.write_text(prepare(source.read_bytes()))

