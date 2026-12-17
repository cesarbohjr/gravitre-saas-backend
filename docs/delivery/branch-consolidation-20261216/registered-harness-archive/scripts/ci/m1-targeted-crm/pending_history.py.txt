"""Discover one historically qualified pending workflow without choosing across scopes."""
from uuid import UUID

def pending_workflow(client, *, org, environment, objective, revision, play, workflow_id):
    for v in (org, environment, objective, revision, workflow_id):
        if str(UUID(v))!=v or UUID(v).int==0:
            raise ValueError("canonical persisted IDs required")
    request={"objective_id":objective,"objective_execution":{"version":1,"environment_id":environment,"revision":revision}}
    plays=(client.table("play_runs").select("id,workflow_run_ids,metadata").eq("org_id",org)
           .eq("play_key",play).contains("metadata",request).limit(2).execute().data or [])
    if not plays: return None
    if len(plays)!=1:
        raise RuntimeError("ambiguous historical Play run")
    pr=plays[0]; ids=pr.get("workflow_run_ids")
    if ids==[]: return None
    if not isinstance(ids,list) or len(ids)!=1 or str(UUID(ids[0]))!=ids[0]:
        raise RuntimeError("historical Play needs exactly one persisted run")
    run=(client.table("workflow_runs").select("id,status,approval_status,parameters").eq("org_id",org)
         .eq("environment_id",environment).eq("run_type","execute").eq("workflow_id",workflow_id)
         .eq("id",ids[0]).limit(2).execute().data or [])
    if len(run)!=1 or run[0].get("id")!=ids[0]:
        raise RuntimeError("missing exact scoped workflow")
    row=run[0]; linked=(row.get("parameters") or {}).get("play") or {}
    if (linked.get("run_id"),linked.get("objective_id"),linked.get("key"))!=(pr["id"],objective,play):
        raise RuntimeError("wrong historical run lineage")
    return row
