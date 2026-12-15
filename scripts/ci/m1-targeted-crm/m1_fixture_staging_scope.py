"""Stage the CRM qualification workspace through the real owner route only."""
from urllib.parse import urlsplit
from uuid import UUID

BRANCH="refs/heads/qualification/m1-registered-evidence-20261213"


def prepare_fixture_scope(http, owner_headers, *, supabase_url, org_id, branch, runner, environ, reset_settings):
    if branch!=BRANCH or runner!="github-hosted":
        raise ValueError("not the disposable qualification branch")
    url=urlsplit(supabase_url)
    if (url.scheme,url.hostname,url.port,url.path,url.username,url.password,url.query,url.fragment)!=(
        "http","127.0.0.1",54321,"",None,None,"",""
    ):
        raise ValueError("not the disposable local API")
    scope_org=str(UUID(org_id))
    if not UUID(scope_org).int or not owner_headers.get("Authorization"):
        raise ValueError("missing signed-in owner scope")
    sent=dict(owner_headers)
    sent["x-org-id"]=scope_org
    path="/api/environments"

    def listed():
        response=http.get(path,headers=sent)
        if response.status_code!=200:
            raise RuntimeError("fixture owner cannot read environment inventory")
        entries=response.json().get("environments")
        if not isinstance(entries,list):
            raise RuntimeError("missing fixture environment inventory")
        rows=[row for row in entries if isinstance(row,dict) and row.get("name")=="staging"]
        if len(rows)>1:
            raise RuntimeError("ambiguous fixture staging environment")
        return rows

    rows=listed()
    if not rows:
        response=http.post(path,headers=sent,json={"name":"staging"})
        if response.status_code not in {201,409}:
            raise RuntimeError("fixture plan or authorization refused staging")
        rows=listed()
    if len(rows)!=1 or rows[0].get("is_active",rows[0].get("isActive")) is not True:
        raise RuntimeError("no active fixture staging environment")
    scope_env=str(UUID(rows[0]["id"]))
    if not UUID(scope_env).int:
        raise ValueError("bad fixture environment identity")
    # This is a bounded fixture profile, not a production feature switch.
    environ.update({"APP_ENV":"test",
        "OBJECTIVE_VERIFIED_REUSE_QUALIFICATION_ENABLED":"true",
        "OBJECTIVE_VERIFIED_REUSE_QUALIFICATION_ORG_ID":scope_org,
        "OBJECTIVE_VERIFIED_REUSE_QUALIFICATION_ENVIRONMENT_ID":scope_env})
    reset_settings()
    return {**sent,"x-environment":"staging"},scope_env

