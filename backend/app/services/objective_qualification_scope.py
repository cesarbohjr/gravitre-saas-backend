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


def planning_read_context(client, org_id, environment_name, settings, requester_id):
    """Give the qualified read adapter the current requester and immutable workspace."""
    if environment_name != "staging" or not requester_id:
        return None
    from app.services.objective_continuation import current_execution_role
    from app.services.objective_execution_scope import active_environment_id
    from app.services.sealed_read_execution import attributable_read_actor_id
    from app.services.tool_types import ToolContext

    actor = attributable_read_actor_id(requester_id)
    if not actor or not allows_verified_reuse(client, org_id, environment_name, settings,
                                             active_environment=active_environment_id):
        return None
    if not current_execution_role(client, org_id, actor):
        return None
    return ToolContext(settings=settings, client=client, org_id=org_id, actor_id=actor,
                       environment_name=environment_name,
                       planning_environment_id=settings.objective_verified_reuse_qualification_environment_id)
