"""Separate bounded CRM census diagnostic, not the original S2 acceptance journey.
Overlay the immutable fixture only. Actual backend, OAuth, approvals and database remain untouched.
"""
from pathlib import Path
import sys
from prepare_m1_targeted_signed_in_entry import adapt_driver, adapt_model, change_once

root=Path(sys.argv[1])
driver=root/"s2_unattended.py"
model=root/"s2_stand_in_model.py"
s=adapt_driver(driver.read_bytes())
s=change_once(s,'server, state = fixture.start(as_of=AS_OF, tokens={"seed-acme": "acme", "seed-other": "other"}, case=CASE)',
'''server, state = fixture.start(as_of=AS_OF, tokens={"seed-acme": "acme", "seed-other": "other"}, case=CASE)
# A separately declared synthetic bounded account, with two genuine historical
# provider-shaped records before intake; no outcome or learning ledger is seeded.
from calendar import monthrange
next_month = 1 if AS_OF.month == 12 else AS_OF.month + 1
next_year = AS_OF.year + int(AS_OF.month == 12)
span = monthrange(next_year, next_month)[1]
with state.lock:
    for old in state.data["acme"]["deals"]:
        state.owner.pop(old["id"], None)
    state.data["acme"]["deals"] = []
    for rid, days, amount in (("9900001", span + 4, "100.5"), ("9900002", 4, "50")):
        closed=ds._iso(AS_OF,days)
        state.data["acme"]["deals"].append(ds._record(rid, {
            "dealname": "SYNTHETIC historical won deal", "dealstage": "closedwon",
            "pipeline": "default", "amount": amount, "deal_currency_code": "USD",
            "closedate": closed, "createdate": ds._iso(AS_OF,days+10),
            "hs_lastmodifieddate": closed, "hs_is_closed":"true", "hs_is_closed_won":"true"}))
        state.owner[rid]="acme"
''')
s=change_once(s,'    review_trace = install_fixture_review_entry(api, config, base, requester_org, qualification_environment_id)',
'''    os.environ.update({
        "OBJECTIVE_SOURCE_RESEARCH_QUALIFICATION_ENABLED":"true",
        "OBJECTIVE_SOURCE_RESEARCH_ORG_ID":requester_org,
        "OBJECTIVE_SOURCE_RESEARCH_ENVIRONMENT_ID":qualification_environment_id})
    fixture_settings.cache_clear()
    review_trace = install_fixture_review_entry(api, config, base, requester_org, qualification_environment_id)''')
s=change_once(s, '        r = http.put(f"/api/plays/{key}/installation", headers=requester,',
'''        from verified_play_installation import allow_action_mode
        binding_response = http.get(f"/api/plays/{key}/workflow-bindings", headers=requester)
        if not binding_response.is_success or not allow_action_mode(binding_response.json()):
            not_earned.append(key)
            continue
        r = http.put(f"/api/plays/{key}/installation", headers=requester,''')
# Stop before any provider mutation; the signed-in diagnostic exercises only
# source proposal -> explicit confirmation -> same revision opt-in -> pending approval.
marker="# ---- G3-1: the one sentence."
assert s.count(marker)==1
s=s[:s.index(marker)]+'''
from research_consent_observe import exercise
raise SystemExit(exercise(http=http, requester=requester, approver=approver, other=other,
    org=requester_org, workspace=qualification_environment_id, owner=requester_id,
    approver_id=approver_id, config=config, state=state, statement=STATEMENT,
    product=backend_sha(), denied_egress=_denied_egress))
'''
m=adapt_model(model.read_bytes(),"f08f760d66cbff077b2c3355d9a31e53828973ead9720222bd32239c8ac28091")
for f,t in ((driver,s),(model,m)):
    compile(t,str(f),"exec")
    f.write_text(t)
