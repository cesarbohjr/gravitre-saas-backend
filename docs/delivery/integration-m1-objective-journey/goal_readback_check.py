import json, os, sys, httpx, psycopg
S = json.load(open(os.environ["SESSION"]))
cfg = json.load(open(os.environ["MSP_LOCAL_CONFIG"]))
api = httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False, timeout=60)
def token(login):
    with httpx.Client(base_url=cfg["API_URL"], headers={"apikey": cfg["ANON_KEY"]}, trust_env=False) as a:
        return a.post("/auth/v1/token", params={"grant_type": "password"},
                      json={"email": login["email"], "password": login["password"]}).json()["access_token"]
own = {"Authorization": "Bearer " + token(S["owner"]), "x-org-id": S["orgId"]}
out_tok = token(S["outsider"])
db = psycopg.connect(os.environ["DBURL"])
res = {}
for case, c in S["cases"].items():
    r = api.get(f"/api/goals/objectives/{c['goalId']}/progress", headers=own)
    body = r.json()
    rows = db.execute("""SELECT metadata->>'metric_key', metadata->>'verification_state', metadata->>'counted_in_total',
                                outcome_event
                         FROM intelligence_outcome_events
                         WHERE org_id=%s AND metadata->>'verified_from_actioned_outcome_id'=%s ORDER BY 1""",
                      (S["orgId"], c["actionedId"])).fetchall()
    # Outsider: their own workspace header, and spoofing the owner's workspace header.
    o1 = api.get(f"/api/goals/objectives/{c['goalId']}/progress",
                 headers={"Authorization": "Bearer " + out_tok, "x-org-id": S["otherOrgId"]})
    o2 = api.get(f"/api/goals/objectives/{c['goalId']}/progress",
                 headers={"Authorization": "Bearer " + out_tok, "x-org-id": S["orgId"]})
    res[case] = {"status": r.status_code, "progress": body, "pg": rows,
                 "outsiderOwnOrg": [o1.status_code, o1.text[:160]], "outsiderSpoofOrg": [o2.status_code, o2.text[:160]]}
print(json.dumps(res, indent=1, default=str))
