"""Recover a verified chat completion from its prospective outbox election."""
from app.core.durable_insert import outcome_delivery_id
from app.services.domain_events import handlers_for, register_domain_event_handler

EVENT = "execution.chat_notification_elected"
HANDLER = "chat_completion_inbox_v1"


def deliver(client, event):
    org, run = event["org_id"], event["aggregate_id"]
    response = client.rpc("deliver_elected_chat_notification", {
        "p_org": org, "p_run": run, "p_event": event["event_id"],
        "p_owner": event["lease_owner"], "p_generation": event["attempts"],
        "p_notice": outcome_delivery_id(org, run, "completed", "notification"),
    }).execute()
    if response.data is not True:
        raise RuntimeError("Elected notification checkpoint refused")


def register_elected_chat_delivery():
    if not any(reg.name == HANDLER for reg in handlers_for(EVENT)):
        register_domain_event_handler(EVENT, HANDLER, deliver)
