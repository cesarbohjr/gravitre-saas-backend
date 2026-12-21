"""Disposable local generation and mocked issuer. No product permissions or OAuth configuration."""
import json
from dataclasses import replace
from urllib.parse import parse_qs

import httpx
import psycopg
import pytest

from tests.db.pg_harness import pg_cluster, requires_pg
from crm_introspection_probe import Installation, Observation, observe

pytestmark = requires_pg
BOUND = Installation("org-a", "test", "connector-a", 3, 7, 41, 82, "fixture-install",
                     ("crm.objects.deals.read", "crm.objects.deals.write", "oauth"), 1)

DDL = """
CREATE TABLE fixture_installation (
    org text, workspace text, connector text, revision int NOT NULL,
    generation bigint NOT NULL, portal int NOT NULL, app int NOT NULL,
    install text NOT NULL, granted text[] NOT NULL, slot int NOT NULL, enabled boolean NOT NULL,
    PRIMARY KEY (org, workspace, connector)
);
"""


@pytest.fixture(scope="module")
def cluster():
    with pg_cluster(DDL) as pg:
        yield pg


@pytest.fixture
def sessions(cluster):
    with psycopg.connect(host=cluster.host, port=cluster.port, dbname="postgres", user="postgres",
                         autocommit=True) as db, psycopg.connect(db.info.dsn, autocommit=True) as peer:
        peer.execute("TRUNCATE fixture_installation")
        peer.execute("""INSERT INTO fixture_installation VALUES
                     ('org-a','test','connector-a',3,7,41,82,'fixture-install',%s,1,true)""",
                     (list(BOUND.granted),))
        yield db, peer


def payload():
    return dict(active=True, app_id=82, client_id="fixture-app", expires_in=90, hub_id=41,
                is_private_distribution=False, scopes=list(reversed(BOUND.granted)),
                signed_access_token=dict(appId=82, appInstallId="fixture-install", hubId=41),
                token="fixture-first", token_type="Bearer", token_use="access_token", user_id=52)


def probe(db, data, *, bound=BOUND, during=None, elapsed=1, second=False, status=200, calls=1):
    seen = []
    def issuer(req):
        seen.append(True)
        assert req.method == "POST"
        assert str(req.url) == "https://api.hubapi.com/oauth/2026-03/token/introspect"
        assert req.headers["content-type"] == "application/x-www-form-urlencoded"
        assert "authorization" not in req.headers
        form = parse_qs(req.content.decode(), strict_parsing=True, keep_blank_values=True)
        if form != {"client_id": ["fixture-app"], "client_secret": ["fixture-placeholder"],
                    "token_type_hint": ["access_token"],
                    "token": ["fixture-second" if second else "fixture-first"]}:
            pytest.fail("unexpected mock request binding", pytrace=False)
        if during:
            during()
        if isinstance(data, bytes):
            return httpx.Response(status, content=data, headers={"content-type": "application/json"})
        return httpx.Response(status, json=data, headers={"location": "/unexpected"})
    clock = iter([100., 100. + elapsed])
    result = observe(db, bound, transport=httpx.MockTransport(issuer), clock=lambda: next(clock))
    assert len(seen) == calls
    return result


def test_identity_and_refresh(sessions, caplog):
    caplog.set_level("DEBUG")
    db, peer = sessions
    grant = probe(db, payload())
    assert grant == Observation(BOUND, frozenset(BOUND.granted), 190.)
    assert probe(db, dict(payload(), active=False)) is None  # previous observation cannot override
    peer.execute("UPDATE fixture_installation SET generation=8, slot=2")
    assert probe(db, payload(), calls=0) is None
    current = replace(BOUND, generation=8, slot=2)
    assert probe(db, payload(), bound=current, second=True) is None
    refreshed = dict(payload(), token="fixture-second")
    assert probe(db, refreshed, bound=current, second=True) == Observation(
        current, frozenset(BOUND.granted), 190.)
    assert probe(db, dict(refreshed, hub_id=42), bound=current, second=True) is None
    assert probe(db, dict(refreshed, scopes=["oauth"]), bound=current, second=True) is None
    assert peer.execute("SELECT generation, slot FROM fixture_installation").fetchall() == [(8, 2)]
    if any(v in caplog.text + repr(grant) for v in ("fixture-first", "fixture-second", "fixture-placeholder")):
        pytest.fail("unexpected fixture data in output", pytrace=False)


@pytest.mark.parametrize("key,value", [
    ("active", False), ("active", 1), ("app_id", 83), ("client_id", "foreign"),
    ("hub_id", 42), ("hub_id", "41"), ("token_use", "refresh_token"), ("token_type", "other"),
    ("token", "other"), ("expires_in", 0), ("expires_in", -1), ("expires_in", True),
    ("expires_in", "90"), ("signed_access_token", {}),
    ("scopes", ["oauth"]), ("scopes", list(BOUND.granted[:2])),
    ("scopes", [*BOUND.granted, "other"]), ("scopes", [*BOUND.granted, "oauth"]),
    ("scopes", ["crm.objects.deals.read", "crm.objects.deals.write ", "oauth"]),
    ("scopes", " ".join(BOUND.granted)),
], ids=[f"shape-{i}" for i in range(20)])
def test_issuer_refusal(sessions, key, value):
    db, _ = sessions
    data = payload()
    data[key] = value
    assert probe(db, data) is None
    del data[key]
    assert probe(db, data) is None


def test_install_and_scope(sessions):
    db, _ = sessions
    for key, value in (("hubId", 42), ("appId", 83), ("appInstallId", "other")):
        data = payload()
        data["signed_access_token"][key] = value
        assert probe(db, data) is None
        del data["signed_access_token"][key]
        assert probe(db, data) is None
    for required in ("user_id", "is_private_distribution"):
        data = payload()
        del data[required]
        assert probe(db, data) is None
    for drift in (dict(org="org-b"), dict(workspace="other"), dict(connector="connector-b"),
                  dict(revision=4), dict(portal=42), dict(install="other"), dict(generation=6)):
        assert probe(db, payload(), bound=replace(BOUND, **drift), calls=0) is None


@pytest.mark.parametrize("change", [
    "generation=generation+1, slot=2", "generation=generation+1", "slot=2", "enabled=false",
    "portal=42", "revision=4", "install='new'", "granted=ARRAY['oauth']",
], ids=["rotation", "generation", "token-slot", "revoked", "portal", "revision", "install", "scopes"])
def test_drift_during_http(sessions, change):
    db, peer = sessions
    def rotate():
        # Only the constant test cases above. A separate session commits before the response arrives.
        assert peer.execute("UPDATE fixture_installation SET " + change).rowcount == 1
    assert probe(db, payload(), during=rotate) is None
    assert probe(db, payload(), calls=0) is None


def test_time_and_transport(sessions):
    db, _ = sessions
    for elapsed in (90, 91, -1):
        assert probe(db, payload(), elapsed=elapsed) is None
    for status in (302, 401, 429, 500):
        assert probe(db, payload(), status=status) is None
    duplicate = b'{"active":false,' + json.dumps(payload()).encode()[1:]
    for raw in (b'[]', b'{"active":true', duplicate):
        assert probe(db, raw) is None
    def unavailable():
        raise httpx.ReadTimeout("fixture")
    assert probe(db, payload(), during=unavailable) is None
    assert observe(db, BOUND, transport=None, clock=lambda: 100) is None
