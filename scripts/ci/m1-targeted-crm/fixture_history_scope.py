"""Stage one synthetic meeting at a time on the exact in-process CRM fixture."""
from contextlib import contextmanager
from cohort_inputs import inputs
from s2_crm_fixture_server import FixtureState
from s2_crm_dataset_p import MEETING_ID

@contextmanager
def historical_input(state, slot):
    if type(state) is not FixtureState or state.case!="P":
        raise ValueError("exact in-process case-P fixture required")
    overlay=inputs(slot,state.as_of)
    contact,meeting=overlay["contacts"][0],overlay["meetings"][0]
    with state.lock:
        data=state.data["acme"]
        if state.mode.get("acme")!="normal" or state.owner.get(MEETING_ID)!="acme":
            raise ValueError("original case-P data unavailable")
        saved=list(data.get("meetings") or [])
        if getattr(state,"_history_slot",None) is not None or not any(r["id"]==MEETING_ID for r in saved):
            raise ValueError("history runs must be serial and nonoverlapping")
        if contact["id"] in state.owner or meeting["id"] in state.owner:
            raise ValueError("historical input already used")
        state._history_slot=slot
        data.setdefault("contacts",[]).append(contact)
        state.owner[contact["id"]]="acme"
        state.owner[meeting["id"]]="acme"
        # Only rotate the planted meeting. Preserve unrelated records, all deals,
        # both OAuth identities and the ledger/scheduler state for the whole cohort.
        data["meetings"]=[r for r in saved if r["id"]!=MEETING_ID]+[meeting]
    try:
        yield contact["id"],meeting["id"]
    finally:
        with state.lock:
            data["meetings"]=[r for r in data["meetings"] if r["id"]!=meeting["id"]]
            data["meetings"].extend(r for r in saved if r["id"]==MEETING_ID)
            state.owner.pop(meeting["id"],None)
            state._history_slot=None
