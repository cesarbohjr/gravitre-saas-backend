"""Read-only comparison of persisted evidence for one approved history case."""
from datetime import datetime
from app.services.learning_strategy_keys import objective_segment_key, play_strategy_key

def observe(client, *, scope, run, expected_record, contact, meeting, observed_write_count,
            separate_approval, independent_read, replay_unchanged):
    org,environment,metric,play=scope
    def read(table,fields,column):
        return client.table(table).select(fields).eq("org_id",org).eq(column,run).limit(101).execute().data or []
    receipts=read("write_invoke_idempotency","id,status,verified_record_id,dispatch_committed_at","authority_run_id")
    events=read("intelligence_outcome_events","id,entity_id,recommendation_id,metadata,created_at,department","workflow_run_id")
    if len(receipts)!=1 or not receipts[0].get("dispatch_committed_at") or receipts[0].get("status")!="completed":
        raise ValueError("unique committed receipt absent")
    receipt=receipts[0]; receipt_id=receipt.get("id")
    if not receipt_id or str(receipt.get("verified_record_id"))!=expected_record:
        raise ValueError("receipt record mismatch")
    meta=lambda row:row.get("metadata") or {}
    action=[e for e in events if meta(e).get("verification_state")=="ACTIONED" and meta(e).get("play_key")==play]
    outcome=[e for e in events if meta(e).get("verification_state")=="VERIFIED SUCCESS" and meta(e).get("play_key")==play
             and meta(e).get("metric_key")==metric and meta(e).get("counted_in_total") is True]
    if len(action)!=1 or len(outcome)!=1 or not outcome[0].get("recommendation_id"):
        raise ValueError("unique verified credit absent")
    ver=outcome[0]
    if action[0].get("recommendation_id")!=ver["recommendation_id"]:
        raise ValueError("original recommendation mismatch")
    votes=[e for e in events if meta(e).get("learning_source")=="source_of_record_verified_play_result"
           and meta(e).get("strategy_key")==play_strategy_key(play) and e.get("department")==objective_segment_key(metric)]
    if len(votes)!=1 or len(events)>=101:
        raise ValueError("missing or ambiguous admitted evidence")
    vote=votes[0]; origin=meta(vote)
    if (origin.get("verified_result_id"),origin.get("governed_receipt_id"),origin.get("measurement_environment_id"),
        origin.get("verified_recommendation_id"),str(ver.get("entity_id"))) != (
        ver["id"],receipt_id,environment,ver["recommendation_id"],expected_record):
        raise ValueError("wrong measured lineage")
    return dict(scope=scope,run=run,record=expected_record,receipt=receipt_id,result=ver["id"],
                contact=contact,meeting=meeting,credit=1,writes=observed_write_count,recommendation=ver["recommendation_id"],
                admitted_at=datetime.fromisoformat(vote["created_at"]),
                separate_approval=separate_approval,independent_read=independent_read,
                replay_unchanged=replay_unchanged)
