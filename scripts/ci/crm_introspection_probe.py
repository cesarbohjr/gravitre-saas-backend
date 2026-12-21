"""Mock-only 2026-03 access-token observation. No runtime import or permission decision."""
import json
from dataclasses import dataclass
from types import SimpleNamespace

import httpx

from app.connectors.hubspot_oauth import hubspot_credentials

URL = "https://api.hubapi.com/oauth/2026-03/token/introspect"
DEAL_SCOPES = frozenset({"crm.objects.deals.read", "crm.objects.deals.write"})


@dataclass(frozen=True)
class Installation:
    org: str
    workspace: str
    connector: str
    revision: int
    generation: int
    portal: int
    app: int
    install: str
    granted: tuple[str, ...]
    slot: int


@dataclass(frozen=True)
class Observation:
    installation: Installation
    granted: frozenset[str]
    deadline: float  # process-local monotonic time, never a durable grant


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("ambiguous JSON")
    return obj


def _matches(data, bound, client_id, access):
    if not isinstance(data, dict):
        return False
    signed = data.get("signed_access_token")
    scopes = data.get("scopes")
    return (
        data.get("active") is True
        and type(data.get("is_private_distribution")) is bool
        and type(data.get("user_id")) is int
        and data.get("token_use") == "access_token"
        and data.get("token_type") in ("bearer", "Bearer")
        and data.get("token") == access
        and data.get("client_id") == client_id
        and type(data.get("app_id")) is int and data["app_id"] == bound.app
        and type(data.get("hub_id")) is int and data["hub_id"] == bound.portal
        and isinstance(signed, dict)
        and type(signed.get("hubId")) is int and signed["hubId"] == bound.portal
        and type(signed.get("appId")) is int and signed["appId"] == bound.app
        and signed.get("appInstallId") == bound.install
        and type(data.get("expires_in")) is int and 0 < data["expires_in"] < 2**63
        and isinstance(scopes, list)
        and all(isinstance(s, str) and s and not any(c.isspace() for c in s) for s in scopes)
        and len(scopes) == len(set(scopes))
        and DEAL_SCOPES.issubset(scopes)
        and sorted(scopes) == sorted(bound.granted)
    )


def _current(db, bound, *, lock=False):
    # Fixture-only installation snapshot. Generation is a local storage invariant.
    row = db.execute(
        """SELECT org, workspace, connector, revision, generation, portal, app,
                  install, granted, slot
             FROM fixture_installation
            WHERE org=%s AND workspace=%s AND connector=%s AND enabled"""
        + (" FOR SHARE" if lock else ""),
        (bound.org, bound.workspace, bound.connector),
    ).fetchone()
    if row and Installation(*row[:8], tuple(row[8]), row[9]) == bound:
        return row[9]
    return None


def observe(db, bound, *, transport, clock):
    """Only synthetic handles from the disposable fixture can cross this mock."""
    if (type(transport) is not httpx.MockTransport or not db.autocommit
            or type(bound.slot) is not int or bound.workspace != "test" or not bound.install.strip()
            or min(bound.portal, bound.app, bound.generation, bound.revision) <= 0):
        return None
    slot = _current(db, bound)
    access = {1: "fixture-first", 2: "fixture-second"}.get(slot)
    if not access:
        return None
    settings = SimpleNamespace(hubspot_sandbox_client_id="fixture-app",
                               hubspot_sandbox_client_secret="fixture-placeholder")
    client_id, client_secret = hubspot_credentials(settings, bound.workspace)
    start = clock()
    try:
        with httpx.Client(transport=transport, trust_env=False, follow_redirects=False) as client:
            response = client.post(URL, data={
                "client_id": client_id, "client_secret": client_secret,
                "token": access, "token_type_hint": "access_token",
            })
        if (response.status_code != 200 or
                response.headers.get("content-type", "").split(";")[0].strip() != "application/json"):
            return None
        data = json.loads(response.content, object_pairs_hook=_unique)
    except (httpx.HTTPError, ValueError, RecursionError):
        return None
    if not _matches(data, bound, client_id, access):
        return None
    # Count network and lock time against the issuer TTL. Do not hold a lock over HTTP.
    deadline = start + data["expires_in"]
    with db.transaction():
        if _current(db, bound, lock=True) != slot or not start <= clock() < deadline:
            return None
        return Observation(bound, frozenset(data["scopes"]), deadline)
