"""Four synthetic inputs for prior approved journeys. Never seeds outcomes or votes."""
from datetime import timedelta
from copy import deepcopy
from s2_crm_dataset_p import build as original

def inputs(slot, as_of):
    if type(slot) is not int or not 1 <= slot <= 4 or as_of.utcoffset() is None:
        raise ValueError("previous synthetic slot 1–4 and aware time required")
    # Four bounded, disjoint source records. Don't modify the original fifth.
    rows=deepcopy(original(as_of-timedelta(days=slot*2)))
    c,m=rows["contacts"][0],rows["meetings"][0]
    c["id"]=str(9310000+slot)
    m["id"]=str(9410000+slot)
    c["properties"]["lastname"]=f"Fixture buyer {slot}"
    m["properties"]["hs_meeting_title"]=f"SYNTHETIC discovery meeting cohort {slot}"
    m["association_index"]={"contact":[c["id"]]}
    return rows
