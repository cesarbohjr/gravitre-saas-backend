"""Independent events in the pinned S2 synthetic source. No product state writes."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from m1_unattended_observe import approved_update_window, grade_safe_reopen_next_step_loss

DEAL = "9001000"
OPEN = "appointmentscheduled"
CHANGE = {"hs_next_step": "Schedule a follow-up"}


def _deal(state):
    (row,) = [r for r in state.data["acme"]["deals"] if r["id"] == DEAL]
    return row


def reopen(state):
    """A separate rep changes the source before the signed-in journey begins."""
    with state.lock:
        row = _deal(state)
        original = deepcopy(row)
        props = row["properties"]
        assert not state.writes and props["dealstage"] == "closedlost"
        assert props["amount"] == "8000" and props["deal_currency_code"] == "USD"
        opening = datetime.now(timezone.utc)
        assert datetime.fromisoformat(props["closedate"]) < opening
        props.update(dealstage=OPEN, hs_is_closed="false", hs_is_closed_won="false",
                     closedate="", hs_lastmodifieddate=opening.isoformat())
        return original, deepcopy(row)


def observe_and_close(client, *, org, objective, run, actioned, fixture_state, anchor, earliest,
                      prior, dated, first_read, requested_at):
    target, receipt, start, end = approved_update_window(
        client, org=org, objective=objective, run=run, actioned=actioned)
    (saved,) = (client.table("write_invoke_idempotency")
                .select("id,original_args,connector_id,invoke_action,status,dispatch_committed_at")
                .eq("org_id", org).eq("authority_run_id", run).execute().data or [])
    assert saved["invoke_action"] == "hubspot.deals.update" and saved["status"] == "completed"
    assert saved["dispatch_committed_at"] and saved["original_args"]["properties"] == CHANGE
    assert str(saved["original_args"]["deal_id"]) == DEAL
    source = dict(account=str(fixture_state.hub_ids["acme"]), connector_id=saved["connector_id"],
                  environment="staging", record_id=DEAL)
    assert receipt["source"] == saved["original_args"]["_approved_measurement_source"] == source
    assert receipt["receiptId"] == saved["id"]

    original, opened = prior
    opening = datetime.fromisoformat(opened["properties"]["hs_lastmodifieddate"])
    previous = datetime.fromisoformat(original["properties"]["closedate"])
    (patch,) = fixture_state.snapshot()["writes"]
    assert (patch["tenant"], patch["method"], patch["object_type"]) == ("acme", "PATCH", "deals")
    assert patch["record_ids"] == [DEAL] and patch["request_body"] == {"properties": CHANGE}
    assert opening.timestamp() < first_read < requested_at < patch["at"]
    edit = datetime.fromtimestamp(patch["at"], timezone.utc)
    # For controls outside the target window, a fresh independent loss must
    # still not be mistaken for in-window shortfall. Only the dated arm crosses it.
    if dated:
        loss = max(start, earliest) + timedelta(hours=2)
        due = loss + timedelta(hours=1)
        assert start <= loss < due < end and anchor.date() < loss.date()
    else:
        loss = anchor + timedelta(minutes=1)
        due = earliest
        assert loss < min(start, due)
    assert previous < opening < edit < anchor < loss < due
    with fixture_state.lock:
        row = _deal(fixture_state)
        edited = deepcopy(row)
        assert edited == dict(opened, properties={**opened["properties"], **CHANGE})
        # Only the outside source closes the deal, after the independent edit read.
        row["properties"].update(dealstage="closedlost", hs_is_closed="true", hs_is_closed_won="false",
                                 closedate=loss.isoformat(), hs_lastmodifieddate=loss.isoformat())
        lost = deepcopy(row)
    assert fixture_state.snapshot()["writes"] == [patch]
    return dict(due=due, close=end + timedelta(hours=1), day=str(loss.date()), target=target,
                source=source, receipt=receipt, previous=previous, opening=opening, edit=edit,
                loss=datetime.fromisoformat(lost["properties"]["closedate"]),
                saved=(saved["id"], saved["original_args"]), snapshots=(*prior, edited, lost))


def grade(lifecycle, run, actioned, decisions, at):
    (primary,) = [r for r in decisions if r["metadata"]["metric_key"] == "won_revenue"]
    return grade_safe_reopen_next_step_loss(
        run=run, actioned=actioned, primary=primary, observed_at=at, amount="8000", open_stage=OPEN,
        **{k: lifecycle[k] for k in ("snapshots", "source", "previous", "opening", "edit", "loss", "saved")})
