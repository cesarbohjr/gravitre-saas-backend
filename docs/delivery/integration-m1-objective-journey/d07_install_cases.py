import json, os, time, logging, subprocess
from pathlib import Path
import jwt
cfg = json.loads(Path(os.environ["MSP_LOCAL_CONFIG"]).read_text())
os.environ.update({"SUPABASE_URL": cfg["API_URL"], "SUPABASE_SERVICE_ROLE_KEY": cfg["SERVICE_ROLE_KEY"],
                   "SUPABASE_ANON_KEY": cfg["ANON_KEY"], "SUPABASE_JWT_SECRET": cfg["JWT_SECRET"], "APP_ENV": "dev",
                   "NEXUS_GOAL_REVIEWER_ENABLED": "true", "NEXUS_GOAL_REVIEW_POLICY_VERSION": "disposable-d07"})
from types import SimpleNamespace
from app.config import get_settings
from app.services.nexus_goal_reviewer import install_goal_recommendation_reviewer
reasons = []
class H(logging.Handler):
    def emit(self, r): reasons.append(r.getMessage().split("reason=")[-1])
logging.getLogger("app.services.nexus_goal_reviewer").addHandler(H())
def key(role):
    t = int(time.time()); return jwt.encode({"role": role, "iss": "supabase", "iat": t, "exp": t + 600}, cfg["JWT_SECRET"], algorithm="HS256")
def psql(sql):
    subprocess.run(["docker", "exec", "supabase_db_stack", "psql", "-U", "postgres", "-d", "postgres", "-qc", sql], check=True)
def case(name, k, enabled="true"):
    os.environ["NEXUS_ATTESTOR_SUPABASE_KEY"] = k; os.environ["NEXUS_GOAL_REVIEWER_ENABLED"] = enabled
    get_settings.cache_clear(); reasons.clear(); app = SimpleNamespace(state=SimpleNamespace())
    install_goal_recommendation_reviewer(app, get_settings())
    out = {"case": name, "installed": app.state.goal_recommendation_reviewer is not None, "refusal": reasons[-1] if reasons else None}
    print(json.dumps(out)); return out
res = [case("attestor JWT (role gravitre_model_attestor)", key("gravitre_model_attestor")),
       case("switch off", key("gravitre_model_attestor"), enabled="false"),
       case("service-role key as attestor", cfg["SERVICE_ROLE_KEY"]),
       case("anon key as attestor", cfg["ANON_KEY"]),
       case("JWT role authenticated", key("authenticated")),
       case("JWT role service_role", key("service_role")),
       case("opaque key", "sb_secret_disposable_opaque"),
       case("empty key", "")]
psql("REVOKE gravitre_model_attestor FROM authenticator; NOTIFY pgrst, 'reload schema';"); time.sleep(3)
res.append(case("attestor JWT, authenticator not a member of the role", key("gravitre_model_attestor")))
psql("GRANT gravitre_model_attestor TO authenticator; NOTIFY pgrst, 'reload schema';"); time.sleep(3)
psql("GRANT SELECT ON public.organizations TO gravitre_model_attestor;")
res.append(case("attestor role widened with SELECT on organizations", key("gravitre_model_attestor")))
psql("REVOKE SELECT ON public.organizations FROM gravitre_model_attestor;")
res.append(case("attestor JWT after revert", key("gravitre_model_attestor")))
Path(os.environ["OUT"]).write_text(json.dumps(res, indent=2))
