"""One-purpose attestor transport for the disposable signed-in CRM test runner."""
from dataclasses import dataclass
from pathlib import Path
import re
import stat
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import UUID

_ROLE="m1_fixture_nexus_attestor"
_CALL="attest_nexus_policy_default"
_KEYS=("p_org","p_env","p_goal","p_rev","p_play","p_run","p_step",
       "p_action","p_call","p_model","p_provider","p_rec")
_UUIDS={0,1,2,3,4,5,6,8,11}

@dataclass(repr=False, frozen=True)
class FixtureAttestor:
    _password: str
    _connect: object

    def rpc(self,name,args):
        if name!=_CALL or type(args) is not dict or set(args)!=set(_KEYS):
            raise ValueError("unsupported fixture attestor request")
        cleaned=[]
        for i,k in enumerate(_KEYS):
            value=args[k]
            if not isinstance(value,str) or not 1<=len(value)<=200 or value!=value.strip():
                raise ValueError("invalid fixture attestor input")
            if i in _UUIDS:
                value=UUID(value)
                if value.int==0:
                    raise ValueError("invalid fixture attestor identity")
            cleaned.append(value)

        def execute():
            # No caller-controlled endpoint, principal or statement.
            with self._connect(host="127.0.0.1",port=54322,dbname="postgres",
                               user=_ROLE,password=self._password,connect_timeout=3,
                               sslmode="disable") as conn:
                conn.execute("SET LOCAL ROLE gravitre_model_attestor")
                result=conn.execute(
                    "SELECT public.attest_nexus_policy_default(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    tuple(cleaned)).fetchone()
                return SimpleNamespace(data=bool(result and result[0] is True))

        return SimpleNamespace(execute=execute)


def load_fixture_attestor(config_path, *, supabase_url, branch, runner, connect):
    """Refuse every context except the isolated qualification branch and stack."""
    if branch!="refs/heads/qualification/m1-registered-evidence-20261213" or runner!="github-hosted":
        raise ValueError("not the authorized disposable fixture")
    u=urlsplit(supabase_url)
    if (u.scheme,u.hostname,u.port,u.path,u.query,u.fragment,u.username,u.password)!=(
        "http","127.0.0.1",54321,"","", "",None,None
    ):
        raise ValueError("not the disposable local API")
    config=Path(config_path)
    password_file=config.with_name("nexus-attestor-password")
    if (config.is_symlink() or password_file.is_symlink()
            or not re.fullmatch(r"/tmp/m1-signed-in\.[A-Za-z0-9]+/home/config\.json",str(config))
            or not password_file.is_file()
            or stat.S_IMODE(password_file.stat().st_mode)!=0o600):
        raise ValueError("missing private disposable attestor identity")
    # Issued from the disposable cluster only; never printed or exported in evidence.
    password=password_file.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{64}",password):
        raise ValueError("invalid disposable attestor identity")
    return FixtureAttestor(password,connect)

