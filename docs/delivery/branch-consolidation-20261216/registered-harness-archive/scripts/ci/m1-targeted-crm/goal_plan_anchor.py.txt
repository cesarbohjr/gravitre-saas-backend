"""Qualification only: bind the approval revision without conflating it with a later plan."""
from uuid import UUID

def uuid_text(value):
    try:
        key=UUID(value)
        return type(value) is str and value==str(key) and bool(key.int)
    except (ValueError,TypeError,AttributeError):
        return False

def read_saved_approval_plan(client,goal,*,org,environment,metric,objective,approved):
    goal=goal if isinstance(goal,dict) else {}
    if not all(uuid_text(v) for v in (org,environment,objective,approved)):
        raise ValueError("canonical IDs required")
    contract=(goal.get("success_metrics") or {}).get("contract") or {}
    scope=(goal.get("id"),goal.get("org_id"),contract.get("environmentId"),contract.get("metricKey"))==(objective,org,environment,metric)
    result={"goal_scope_matches":scope,"original_revision_found":False,"original_revision_scope":False,"latest_is_original":False}
    if not scope or goal.get("status")!="active":
        return result,[]
    rows=(client.table("goal_plans").select("id,org_id,goal_id,estimated_impact,proposed_steps")
          .eq("org_id",org).eq("goal_id",objective).eq("id",approved).limit(2).execute().data or [])
    if len(rows)!=1 or not isinstance(rows[0],dict):
        return result,[]
    saved=rows[0]
    result["original_revision_found"]=(saved.get("id"),saved.get("org_id"),saved.get("goal_id"))==(approved,org,objective)
    info=saved.get("estimated_impact") or {}
    result["original_revision_scope"]=result["original_revision_found"] and info.get("environmentId")==environment
    result["latest_is_original"]=(goal.get("plan") or {}).get("id")==approved
    steps=saved.get("proposed_steps")
    return result,steps if result["original_revision_scope"] and isinstance(steps,list) else []
