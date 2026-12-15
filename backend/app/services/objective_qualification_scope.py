"""Only the declared, loopback disposable staging organization may reuse outcomes."""
from urllib.parse import urlsplit
from uuid import UUID


def _canonical_id(value):
    try:
        return value if isinstance(value, str) and str(UUID(value)) == value else None
    except (ValueError, TypeError):
        return None


def allows_verified_reuse(client, org_id, environment_name, settings, *, active_environment):
    if (getattr(settings, "app_env", "") != "test"
            or getattr(settings, "objective_verified_reuse_qualification_enabled", False) is not True):
        return False
    if environment_name == "synthetic":
        return True  # existing component scope; never translated to another environment
    if environment_name != "staging":
        return False
    expected_org = _canonical_id(getattr(settings, "objective_verified_reuse_qualification_org_id", None))
    expected_env = _canonical_id(getattr(settings, "objective_verified_reuse_qualification_environment_id", None))
    if not expected_org or not expected_env or org_id != expected_org:
        return False
    try:
        endpoint = urlsplit(settings.supabase_url)
        if (endpoint.scheme != "http" or endpoint.hostname not in {"127.0.0.1", "::1"}
                or endpoint.username is not None or endpoint.password is not None or not endpoint.port
                or endpoint.path not in ("", "/") or endpoint.query or endpoint.fragment):
            return False
        return active_environment(client, org_id, environment_name) == expected_env
    except Exception:
        return False
