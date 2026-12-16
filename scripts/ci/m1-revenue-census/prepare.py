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
# Full primary tenant source inventory retained, including open/lost deals.
# The positive arm is a separately declared synthetic currency-bearing variant.
# Missing arm uses the original immutable provider data without edits.
from calendar import monthrange
from datetime import timedelta, date
from decimal import Decimal
currency_mode = os.environ["REVENUE_CURRENCY_MODE"]
assert currency_mode in ("explicit", "missing")
next_month = 1 if AS_OF.month == 12 else AS_OF.month + 1
next_year = AS_OF.year + int(AS_OF.month == 12)
span = monthrange(next_year, next_month)[1]
today = AS_OF.date()
split = today - timedelta(days=span)
lower = split - timedelta(days=span)
fixture_won_ids = set()
prior = Decimal(0)
recent = Decimal(0)
with state.lock:
    assert len(state.data["acme"]["deals"]) == 91
    for row in state.data["acme"]["deals"]:
        props = row["properties"]
        assert not props.get("deal_currency_code")
        if currency_mode == "explicit":
            props["deal_currency_code"] = "USD"
        if props.get("dealstage") != "closedwon":
            continue
        day = date.fromisoformat(props["closedate"][:10])
        if lower <= day < today:
            fixture_won_ids.add(row["id"])
            if day < split:
                prior += Decimal(props["amount"])
            else:
                recent += Decimal(props["amount"])
assert 0 < len(fixture_won_ids) < 20 and prior > recent > 0
fixture_expectation = {"currency_mode": currency_mode, "won_ids": fixture_won_ids,
                       "target": str(prior), "baseline": str(recent), "full_count": 91}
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
    product=backend_sha(), denied_egress=_denied_egress, expected=fixture_expectation))
'''
m=adapt_model(model.read_bytes(),"f08f760d66cbff077b2c3355d9a31e53828973ead9720222bd32239c8ac28091")
for f,t in ((driver,s),(model,m)):
    compile(t,str(f),"exec")
    f.write_text(t)
