from uuid import UUID

def allow_action_mode(approved_binding_response):
    if not isinstance(approved_binding_response,dict): return False
    entries=approved_binding_response.get("workflowBindings")
    if not isinstance(entries,list) or not entries: return False
    ids=[]
    for entry in entries:
        try:
            workflow=entry["workflowId"]; value=UUID(workflow)
        except (AttributeError,KeyError,TypeError,ValueError): return False
        if not value.int or str(value)!=workflow:return False
        ids.append(workflow)
    return len(set(ids))==len(ids)

def safe_start_refusal(detail, code):
    allowed={"objective_inputs_required","objective_evidence_read_required"}
    if not code:return None
    if isinstance(detail, dict) and isinstance(detail.get("code"),str) and detail["code"] in allowed:
        return detail["code"]
    return "play_not_startable" if code=="play_not_startable" else "other"


def categorize_start_error(detail):
    if isinstance(detail,dict):
        code=detail.get("code")
        if isinstance(code,str) and code in ("objective_inputs_required","objective_evidence_read_required"):
            return code
        return "other_refusal"
    if not isinstance(detail,str): return "other_refusal"
    if "has no active definition" in detail or "no longer exists" in detail: return "missing_active_definition"
    if detail=="Play is not ready to act with approval": return "not_ready"
    if detail=="No workflows are linked to this Play": return "no_bound_workflow"
    if "must require approval before this Play" in detail: return "approval_required"
    if "does not permit external actions" in detail or "authorization and is not available" in detail: return "not_authorized_mode"
    return "other_refusal"
