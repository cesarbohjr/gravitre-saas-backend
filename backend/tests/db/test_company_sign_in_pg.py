"""Signing in with the company, on real PostgreSQL and PostgREST. The two providers are signed SAML made here and a stand-in
OpenID Connect server; the hosted sign-in service is a stand-in that hands out tokens. Nothing leaves this machine.
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import socket
import subprocess
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from fastapi.testclient import TestClient
from onelogin.saml2.utils import OneLogin_Saml2_Utils
from postgrest import SyncPostgrestClient

from app.config import get_settings
from app.middleware.entitlements import get_entitlements_dependency
from app.routers import sso
from app.services import company_sign_in
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

BINARY = os.environ.get("GRAVITRE_POSTGREST_BIN") or shutil.which("postgrest")
pytestmark = [requires_pg, pytest.mark.skipif(not BINARY, reason="needs PostgREST")]
ACME, OTHER = "aaaaaaaa-1111-4111-8111-111111111111", "bbbbbbbb-1111-4111-8111-111111111111"
HERE, ISSUER, IDP = "https://app.example", "https://login.acme.example", "https://idp.acme.example"
SETUP = """CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE SCHEMA auth; CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS 'select null::uuid';
CREATE TABLE auth.users (id uuid primary key default gen_random_uuid(), email text, encrypted_password text, email_confirmed_at timestamptz, deleted_at timestamptz,
  is_sso_user boolean not null default false, created_at timestamptz not null default now(), confirmation_sent_at timestamptz, last_sign_in_at timestamptz,
  raw_app_meta_data jsonb not null default '{}');
CREATE TABLE auth.sessions (id uuid primary key default gen_random_uuid(), user_id uuid not null references auth.users(id) on delete cascade);
CREATE TABLE public.audit_events (id uuid primary key default gen_random_uuid(), org_id uuid, action text, metadata jsonb, created_at timestamptz default now());
CREATE TABLE public.audit_logs (id uuid primary key default gen_random_uuid(), org_id uuid, action text, details jsonb, created_at timestamptz default now());
CREATE TABLE public.organizations (id uuid primary key default gen_random_uuid(), name text);
CREATE TABLE public.users (id uuid primary key default gen_random_uuid(), org_id uuid not null references public.organizations(id) on delete cascade,
  auth_user_id uuid unique references auth.users(id) on delete cascade, directory_auth_user_id uuid references auth.users(id) on delete set null,
  email text not null, full_name text, role text not null default 'member' check (role in ('owner', 'admin', 'member', 'viewer')),
  status text not null default 'active' check (status in ('active', 'invited', 'disabled')), updated_at timestamptz not null default now());
CREATE UNIQUE INDEX idx_users_org_email ON public.users (org_id, email);
CREATE TABLE public.organization_members (id uuid primary key default gen_random_uuid(), org_id uuid not null references public.organizations(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade, role text not null, unique (org_id, user_id));
-- As in production: every new sign-in gets a profile and a workspace of its own.
CREATE FUNCTION public.handle_new_user() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER AS $$ DECLARE own uuid; BEGIN
  INSERT INTO public.organizations (name) VALUES ('Own') RETURNING id INTO own;
  INSERT INTO public.users (org_id, auth_user_id, email, role) VALUES (own, NEW.id, NEW.email, 'owner');
  INSERT INTO public.organization_members (org_id, user_id, role) VALUES (own, NEW.id, 'owner'); RETURN NEW; END $$;
CREATE TRIGGER made AFTER INSERT ON auth.users FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();
"""


def keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "idp")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1)).sign(key, hashes.SHA256()))
    return (key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode(),
            cert.public_bytes(serialization.Encoding.PEM).decode())


KEY, CERT = keypair()


class Auth:
    """The two admin calls the product makes."""

    def __init__(self, pg):
        self.pg, self.admin = pg, self

    def create_user(self, asked):
        assert asked["email_confirm"] is True
        made = self.pg.value(f"INSERT INTO auth.users (email, email_confirmed_at, encrypted_password, raw_app_meta_data) VALUES ('{asked['email']}', now(), "
                             f"'made up by the service', '{json.dumps(asked['app_metadata'])}') RETURNING id").splitlines()[0]
        return SimpleNamespace(user=SimpleNamespace(id=made))

    def update_user_by_id(self, user, change):
        password = f"'{change['password']}'" if "password" in change else "encrypted_password"
        confirmed = "coalesce(email_confirmed_at, now())" if change.get("email_confirm") else "email_confirmed_at"
        self.pg.psql(f"UPDATE auth.users SET encrypted_password = {password}, email_confirmed_at = {confirmed}, "
                     f"raw_app_meta_data = raw_app_meta_data || '{json.dumps(change.get('app_metadata', {}))}' WHERE id = '{user}'")


@pytest.fixture(scope="module")
def pg():
    grants = ("GRANT USAGE ON SCHEMA public TO service_role, anon, authenticated; GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role, anon, authenticated;")
    with pg_cluster(SETUP, (MIGRATIONS / "20260428000000_sso_configuration.sql").read_text(), grants,
                    (MIGRATIONS / "20261230140000_company_sign_in.sql").read_text()) as server:
        yield server


@pytest.fixture(scope="module")
def database(pg):
    with socket.socket() as spare:
        spare.bind(("127.0.0.1", 0))
        port = spare.getsockname()[1]
    secret = secrets.token_urlsafe(48)
    api = subprocess.Popen([BINARY], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={
        "PGRST_DB_URI": f"host={pg.host} port={pg.port} user=postgres dbname=postgres", "PGRST_DB_ANON_ROLE": "anon", "PGRST_JWT_SECRET": secret,
        "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port)})

    def as_(role):
        token = jwt.encode({"role": role, "exp": int(time.time()) + 900}, secret, algorithm="HS256")
        return SyncPostgrestClient(f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {token}"})

    try:
        for _ in range(200):
            try:
                as_("service_role").table("sso_domains").select("id").limit(1).execute()
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.05)
        yield as_
    finally:
        api.terminate()
        api.wait()


class World:
    def __init__(self, pg, database, monkeypatch):
        self.pg, self.client = pg, database("service_role")
        self.client.auth = Auth(pg)
        self.dns: dict[str, list[str]] = {}
        self.said: dict = {}
        self.audit: list[dict] = []
        self.plan = {ACME: True, OTHER: True}
        settings = SimpleNamespace(public_app_url=HERE, supabase_url="https://auth.example", supabase_service_role_key="service")
        app = FastAPI()
        app.include_router(sso.router)
        app.dependency_overrides[get_settings] = lambda: settings
        self.member_of = ACME
        app.dependency_overrides[sso.get_org_context] = lambda: self.member_of
        self.me = None
        self.unchecked = False  # Whether the sign-in service lets people sign up without opening a message.
        app.dependency_overrides[sso.get_current_user] = lambda: {"user_id": self.me}
        app.dependency_overrides[get_entitlements_dependency] = lambda: {"features": {"sso_saml": True}}
        monkeypatch.setattr(sso, "shared_service_client", lambda *_a: self.client)
        monkeypatch.setattr("app.middleware.entitlements.resolve_entitlements", lambda _s, org: {"features": {"sso_saml": self.plan[org]}})
        monkeypatch.setattr(company_sign_in, "_resolve_txt", lambda host: self.dns.get(host, []))
        monkeypatch.setattr(company_sign_in, "resolve_and_validate_host", lambda host: None if host.endswith(".example") else 1 / 0)
        for place in (company_sign_in, sso):
            monkeypatch.setattr(place, "write_audit_event", lambda _c, **what: self.audit.append(what))
        real = httpx.Client
        monkeypatch.setattr(company_sign_in.httpx, "Client", lambda **how: real(transport=httpx.MockTransport(self.answer), **how))
        self.browser = lambda: TestClient(app, base_url=HERE, follow_redirects=False)

    def answer(self, request: httpx.Request) -> httpx.Response:
        """The stand-in for the OpenID Connect provider and for the hosted sign-in service."""
        path = request.url.path
        if path == "/auth/v1/settings":
            return httpx.Response(200, json={"mailer_autoconfirm": self.unchecked}) if self.unchecked is not None else httpx.Response(503)
        if path == "/auth/v1/admin/generate_link":
            email = json.loads(request.content)["email"]
            return httpx.Response(200, json={"id": self.pg.value(f"SELECT id FROM auth.users WHERE email = '{email}'"), "hashed_token": f"token-for-{email}"})
        if path == "/.well-known/openid-configuration":
            return httpx.Response(200, json={"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/go", "token_endpoint": f"{ISSUER}/swap",
                                             "userinfo_endpoint": f"{ISSUER}/who", **self.said.get("published", {})})
        if path == "/swap":
            asked = parse_qs(request.content.decode())
            assert asked["code"] == ["the-code"] and asked["client_secret"] == ["shh"] and asked["redirect_uri"] == [f"{HERE}/api/auth/sso/callback"]
            claims = {"iss": ISSUER, "aud": "gravitre", "sub": "u1", "exp": int(time.time()) + 300, "nonce": self.nonce, **self.said.get("token", {})}
            return httpx.Response(200, json={"access_token": "a", "id_token": jwt.encode({k: v for k, v in claims.items() if v is not None}, "k" * 32, algorithm="HS256")})
        return httpx.Response(200, json=self.said.get("who", {}))

    def workspace(self, org, kind="oidc", **config):
        base = {"org_id": org, "provider_type": kind, "is_enabled": True, "oidc_issuer": ISSUER, "oidc_client_id": "gravitre", "oidc_client_secret": "shh",
                "saml_entity_id": f"{IDP}/meta", "saml_sso_url": f"{IDP}/sso", "saml_certificate": CERT}
        self.client.table("organizations").upsert({"id": org, "name": "W"}).execute()
        self.client.table("sso_configurations").insert({**base, **config}).execute()

    def prove(self, org, domain):
        row = company_sign_in.add_domain(self.client, org, domain)
        self.dns[row["record_host"]] = [row["record_value"]]
        assert company_sign_in.verify_domain(self.client, org, row["id"])["verified_at"]
        return row

    def person(self, email, *, confirmed="now()", sent="now()"):
        """Someone who signed up by themselves, a day ago, and is signed in."""
        made = self.pg.value(f"INSERT INTO auth.users (email, encrypted_password, created_at, email_confirmed_at, confirmation_sent_at, last_sign_in_at) VALUES "
                             f"('{email}', 'theirs', now() - interval '1 day', {confirmed}, {sent}, now()) RETURNING id").splitlines()[0]
        self.pg.psql(f"INSERT INTO auth.sessions (user_id) VALUES ('{made}')")
        return made

    def main_workspace(self, email):
        return self.pg.value(f"SELECT p.org_id FROM public.users p JOIN auth.users u ON u.id = p.auth_user_id WHERE u.email = '{email}'")

    def role(self, email, org=ACME):
        return self.pg.value(f"SELECT m.role FROM public.organization_members m JOIN auth.users u ON u.id = m.user_id WHERE u.email = '{email}' AND m.org_id = '{org}'")

    def go(self, browser, email="ana@acme.example"):
        gone = browser.post("/api/auth/sso/start", json={"email": email})
        assert gone.status_code == 200, gone.text
        asked = {k: v[0] for k, v in parse_qs(urlparse(gone.json()["redirect_url"]).query).items()}
        self.nonce = asked.get("nonce")
        return asked

    def back(self, browser, asked, **query):
        return where(browser.get("/api/auth/sso/callback", params={"state": asked["state"], "code": "the-code", **query}))


def where(answer) -> str:
    """The token that signs them in, or the reason they were refused."""
    assert answer.status_code == 303
    at = urlparse(answer.headers["location"])
    asked = {k: v[0] for k, v in parse_qs(at.query).items()}
    assert f"{at.scheme}://{at.netloc}" == HERE and at.path in ("/auth/callback", "/login")
    return asked["token_hash"] if at.path == "/auth/callback" else asked["reason"]


@pytest.fixture()
def world(pg, database, monkeypatch):
    pg.psql("DELETE FROM auth.users; DELETE FROM public.organizations; DELETE FROM public.audit_events; DELETE FROM public.audit_logs;")
    made = World(pg, database, monkeypatch)
    made.workspace(ACME)
    made.prove(ACME, "acme.example")
    made.said = {"token": {"email": "ana@acme.example", "given_name": "Ana", "email_verified": True}}
    return made


def saml_answer(asked, *, email="ana@acme.example", to=None, reply=None, key=KEY, sign=("assertion", "response"), extra="", audience=None):
    request = OneLogin_Saml2_Utils.decode_base64_and_inflate(asked["SAMLRequest"]).decode()
    question = reply if reply is not None else request.split(' ID="')[1].split('"')[0]
    now, at = datetime.now(timezone.utc), "%Y-%m-%dT%H:%M:%SZ"
    soon, to = (now + timedelta(minutes=5)).strftime(at), to or f"{HERE}/api/auth/sso/callback"
    answers = f'InResponseTo="{question}"' if question else ""
    aid, rid = f"_{uuid4().hex}", f"_{uuid4().hex}"
    assertion = f"""<saml:Assertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" ID="{aid}" Version="2.0" IssueInstant="{now.strftime(at)}"><saml:Issuer>{IDP}/meta</saml:Issuer><saml:Subject><saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress">{email}</saml:NameID><saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer"><saml:SubjectConfirmationData NotOnOrAfter="{soon}" Recipient="{to}" {answers}/></saml:SubjectConfirmation></saml:Subject><saml:Conditions NotBefore="{(now - timedelta(minutes=5)).strftime(at)}" NotOnOrAfter="{soon}"><saml:AudienceRestriction><saml:Audience>{audience or HERE + '/api/auth/sso/metadata'}</saml:Audience></saml:AudienceRestriction></saml:Conditions><saml:AuthnStatement AuthnInstant="{now.strftime(at)}" SessionIndex="s"><saml:AuthnContext><saml:AuthnContextClassRef>urn:oasis:names:tc:SAML:2.0:ac:classes:Password</saml:AuthnContextClassRef></saml:AuthnContext></saml:AuthnStatement><saml:AttributeStatement><saml:Attribute Name="firstName"><saml:AttributeValue xsi:type="xs:string">Ana</saml:AttributeValue></saml:Attribute>{extra}</saml:AttributeStatement></saml:Assertion>"""
    if "assertion" in sign:
        assertion = OneLogin_Saml2_Utils.add_sign(assertion, key, CERT)
        assertion = (assertion.decode() if isinstance(assertion, bytes) else assertion).split("?>\n")[-1]
    response = f"""<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" ID="{rid}" Version="2.0" IssueInstant="{now.strftime(at)}" Destination="{to}" {answers}><saml:Issuer>{IDP}/meta</saml:Issuer><samlp:Status><samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/></samlp:Status>{assertion}</samlp:Response>"""
    if "response" in sign:
        response = OneLogin_Saml2_Utils.add_sign(response, key, CERT)
    return {"SAMLResponse": base64.b64encode(response if isinstance(response, bytes) else response.encode()).decode(), "RelayState": asked["RelayState"]}


@pytest.fixture()
def saml(world):
    world.client.table("sso_configurations").update({"provider_type": "saml"}).eq("org_id", ACME).execute()
    return world


def post(browser, form):
    return where(browser.post("/api/auth/sso/callback", data=form))


def test_someone_new_gets_in_the_first_time_and_every_time_after(world):
    with world.browser() as browser:
        assert world.back(browser, world.go(browser)) == "token-for-ana@acme.example"
        assert world.role("ana@acme.example") == "member"
        assert world.pg.value(f"SELECT count(*) FROM public.users WHERE email = 'ana@acme.example' AND org_id = '{ACME}'") == "1"
        assert world.back(browser, world.go(browser, "Ana@ACME.example")) == "token-for-ana@acme.example"
    assert world.pg.value("SELECT count(*) FROM auth.users") == "1"
    assert [said["action"] for said in world.audit] == ["org.member.joined", "auth.company_sign_in", "auth.company_sign_in"]
    assert "ana" not in json.dumps([said["metadata"] for said in world.audit])


def test_a_signed_saml_answer_gets_them_in(saml):
    with saml.browser() as browser:
        assert post(browser, saml_answer(saml.go(browser))) == "token-for-ana@acme.example"
    assert saml.role("ana@acme.example") == "member"


@pytest.mark.parametrize("wrong", [
    {"key": keypair()[0]}, {"sign": ("response",)}, {"sign": ("assertion",)}, {"sign": ()}, {"to": "https://elsewhere.example/acs"},
    {"audience": "https://elsewhere.example"}, {"reply": "_another"}, {"reply": ""}],
    ids=["another key", "assertion not signed", "answer not signed", "nothing signed", "for another site", "for another audience", "to another question", "to no question"])
def test_a_saml_answer_that_isnt_right_gets_nobody_in(saml, wrong):
    with saml.browser() as browser:
        assert post(browser, saml_answer(saml.go(browser), **wrong)) == "provider"
    assert saml.pg.value("SELECT count(*) FROM auth.users") == "0"


def test_two_addresses_in_one_answer_are_not_chosen_between(saml):
    two = "".join(f"<saml:AttributeValue>{who}@acme.example</saml:AttributeValue>" for who in ("boss", "ana"))
    with saml.browser() as browser:
        assert post(browser, saml_answer(saml.go(browser), email="", extra=f'<saml:Attribute Name="email">{two}</saml:Attribute>')) in ("provider", "no_email")
    assert saml.pg.value("SELECT count(*) FROM auth.users") == "0"


def test_an_attempt_is_used_once_by_the_browser_that_started_it_and_in_time(world):
    with world.browser() as browser, world.browser() as stranger:
        asked = world.go(browser)
        assert world.back(stranger, asked) == "expired"
        assert world.back(browser, asked) == "expired"  # The stranger's try used it up.
        asked = world.go(browser)
        assert world.back(browser, asked).startswith("token")
        world.go(browser)
        assert world.back(browser, asked) == "expired"
        asked = world.go(browser)
        world.pg.psql("UPDATE public.sso_sessions SET expires_at = now() - interval '1 second'")
        assert world.back(browser, asked) == "expired"
        assert where(browser.get("/api/auth/sso/callback")) == "expired"


@pytest.mark.parametrize(("said", "reason"), [
    ({"token": {"email": "ana@acme.example", "nonce": "another"}}, "provider"), ({"token": {"email": "ana@acme.example", "nonce": None}}, "provider"),
    ({"token": {"email": "ana@acme.example", "aud": "another"}}, "provider"), ({"token": {"email": "ana@acme.example", "iss": "https://evil.example"}}, "provider"),
    ({"token": {"email": "ana@acme.example", "exp": 1}}, "provider"), ({"token": {"email": "ana@acme.example", "email_verified": False}}, "no_email"),
    ({"token": {}, "who": {"sub": "another", "email": "ana@acme.example"}}, "provider"), ({"token": {}, "who": {"sub": "u1"}}, "no_email"),
    ({"token": {"email": "ana@acme.example"}, "published": {"issuer": "https://evil.example"}}, "provider"),
    ({"token": {"email": "ana@acme.example"}, "published": {"token_endpoint": "http://login.acme.example/swap"}}, "provider"),
    ({"token": {"email": "ana@other.example"}}, "other_domain"), ({"token": {"email": "ana@sub.acme.example"}}, "other_domain"),
    ({"token": {"email": "ana@acme.example@evil.example"}}, "no_email"), ({"token": {"email": ["ana@acme.example"]}}, "no_email")])
def test_an_openid_answer_that_isnt_right_gets_nobody_in(world, said, reason):
    with world.browser() as browser:
        asked = world.go(browser)
        world.said = said
        assert world.back(browser, asked) == reason
    assert world.pg.value("SELECT count(*) FROM auth.users") == "0"


def test_the_address_may_come_from_the_user_info(world):
    world.said = {"token": {}, "who": {"sub": "u1", "email": "ana@acme.example"}}
    with world.browser() as browser:
        assert world.back(browser, world.go(browser)) == "token-for-ana@acme.example"


def test_another_workspaces_provider_cannot_sign_in_our_people(world):
    ana = world.person("ana@acme.example")
    world.workspace(OTHER)
    world.member_of = OTHER
    with world.browser() as browser:
        gone = browser.post("/api/auth/sso/init")
        asked = {k: v[0] for k, v in parse_qs(urlparse(gone.json()["redirect_url"]).query).items()}
        world.nonce = asked["nonce"]
        assert world.back(browser, asked) == "other_domain"
    assert world.role("ana@acme.example", OTHER) == "" and ana


def test_a_domain_belongs_to_whoever_proves_it_and_old_proof_is_checked_again(world):
    world.workspace(OTHER)
    theirs = company_sign_in.add_domain(world.client, OTHER, "acme.example")
    assert company_sign_in.verify_domain(world.client, OTHER, theirs["id"])["verified_at"] is None
    ours = world.dns.pop(theirs["record_host"])
    world.pg.psql("UPDATE public.sso_domains SET verified_at = now() - interval '31 days' WHERE verified_at IS NOT NULL")
    with world.browser() as browser:
        refused = browser.post("/api/auth/sso/start", json={"email": "ana@acme.example"})
        assert refused.status_code == 404 and "hasn't set up" in refused.json()["detail"]
        world.dns[theirs["record_host"]] = ours
        world.go(browser)
    world.dns[theirs["record_host"]] = [theirs["record_value"]]  # The domain was sold.
    assert company_sign_in.verify_domain(world.client, OTHER, theirs["id"])["verified_at"]
    assert world.pg.value("SELECT org_id FROM public.sso_domains WHERE verified_at IS NOT NULL") == OTHER


def test_who_was_removed_stays_out_until_invited_and_nobody_changes_role(world):
    ana = world.person("ana@acme.example")
    world.client.table("organization_members").insert({"org_id": ACME, "user_id": ana, "role": "admin"}).execute()
    with world.browser() as browser:
        assert world.back(browser, world.go(browser)).startswith("token")
        assert world.role("ana@acme.example") == "admin"
        world.client.table("organization_members").delete().eq("org_id", ACME).eq("user_id", ana).execute()
        assert world.back(browser, world.go(browser)) == "removed"
        world.client.table("organization_members").insert({"org_id": ACME, "user_id": ana, "role": "viewer"}).execute()
        assert world.back(browser, world.go(browser)).startswith("token")
    assert world.role("ana@acme.example") == "viewer"
    world.pg.psql(f"DELETE FROM public.organizations WHERE id = '{ACME}'; DELETE FROM auth.users;")
    assert world.pg.value("SELECT count(*) FROM public.org_former_members") == "0"


@pytest.mark.parametrize("made", [{"confirmed": "null"}, {"confirmed": "now() - interval '1 day'", "sent": "null"}], ids=["never confirmed", "confirmed by nobody"])
def test_the_password_and_sessions_of_an_account_nobody_proved_stop_working(world, made):
    world.person("ana@acme.example", **made)
    now = lambda: world.pg.value("SELECT encrypted_password || (SELECT count(*) FROM auth.sessions) FROM auth.users")  # noqa: E731
    with world.browser() as browser:
        assert world.back(browser, world.go(browser)).startswith("token")
        assert world.pg.value("SELECT encrypted_password <> 'theirs' AND email_confirmed_at IS NOT NULL FROM auth.users") == "t" and now().endswith("0")
        world.pg.psql("INSERT INTO auth.sessions (user_id) SELECT id FROM auth.users")
        before = now()
        assert world.back(browser, world.go(browser)).startswith("token")
        assert now() == before  # From then on they are left alone.


def test_a_try_that_broke_off_still_ends_the_old_sessions(world):
    world.person("ana@acme.example", confirmed="null")
    with world.browser() as browser:
        world.pg.psql("ALTER FUNCTION public.end_sign_in_sessions RENAME TO away")
        assert world.back(browser, world.go(browser)) == "try_again"
        world.pg.psql("ALTER FUNCTION public.away RENAME TO end_sign_in_sessions")
        assert world.back(browser, world.go(browser)).startswith("token")
    assert world.pg.value("SELECT count(*) FROM auth.sessions") == "0"


def test_someone_who_came_this_way_first_keeps_what_they_set_later(world):
    with world.browser() as browser:
        assert world.back(browser, world.go(browser)).startswith("token")
        world.pg.psql("UPDATE auth.users SET encrypted_password = 'chosen'; INSERT INTO auth.sessions (user_id) SELECT id FROM auth.users")
        for world.unchecked in (False, True, None):
            assert world.back(browser, world.go(browser)).startswith("token")
    assert world.pg.value("SELECT encrypted_password || (SELECT count(*) FROM auth.sessions) FROM auth.users") == "chosen1"


@pytest.mark.parametrize("unchecked", [True, None], ids=["anyone can be anyone", "the service won't say"])
def test_an_account_made_without_a_message_does_not_join(world, unchecked):
    world.unchecked = unchecked
    world.person("ana@acme.example")
    world.pg.psql("""UPDATE auth.users SET raw_app_meta_data = '{"address_proved": "someone@else.example"}'""")  # Proved for another address, then changed.
    with world.browser() as browser:
        assert world.back(browser, world.go(browser)) == "unproved"
    assert world.role("ana@acme.example") == ""


def test_someone_removed_while_signing_in_stays_removed(world, monkeypatch):
    ana = world.person("ana@acme.example")
    world.client.table("organization_members").insert({"org_id": ACME, "user_id": ana, "role": "admin"}).execute()
    monkeypatch.setattr(company_sign_in, "_make_theirs", lambda *_a: world.client.table("organization_members").delete().eq("org_id", ACME).execute())
    with world.browser() as browser:
        assert world.back(browser, world.go(browser)) == "removed"
    assert world.role("ana@acme.example") == "" and world.pg.value("SELECT count(*) FROM public.org_former_members") == "1"


def test_someone_invited_who_never_signed_in_opens_this_workspace_first(world):
    ana = world.person("ana@acme.example", confirmed="null")
    world.pg.psql("UPDATE auth.users SET last_sign_in_at = null")
    world.client.table("organization_members").insert({"org_id": ACME, "user_id": ana, "role": "viewer"}).execute()
    with world.browser() as browser:
        assert world.back(browser, world.go(browser)).startswith("token")
    assert world.main_workspace("ana@acme.example") == ACME and world.role("ana@acme.example") == "viewer"


def test_a_proved_account_keeps_its_password_sessions_and_workspace(world):
    world.person("ana@acme.example")
    own = world.main_workspace("ana@acme.example")
    with world.browser() as browser:
        assert world.back(browser, world.go(browser)).startswith("token")
    assert world.pg.value("SELECT encrypted_password || (SELECT count(*) FROM auth.sessions) FROM auth.users") == "theirs1"
    assert world.main_workspace("ana@acme.example") == own != ACME and world.role("ana@acme.example") == "member"


@pytest.mark.parametrize("here_before", [False, True])
def test_the_company_directorys_entry_becomes_theirs(world, here_before):
    entry = world.pg.value(f"INSERT INTO public.users (org_id, email, full_name) VALUES ('{ACME}', 'Ana@acme.example', 'Ana A') RETURNING id").splitlines()[0]
    if here_before:
        world.person("ana@acme.example")
    with world.browser() as browser:
        for _ in range(2):
            assert world.back(browser, world.go(browser)).startswith("token")
    tied = world.pg.value(f"SELECT (auth_user_id IS NOT NULL)::text || (directory_auth_user_id IS NOT NULL) FROM public.users WHERE id = '{entry}'")
    assert tied == ("falsetrue" if here_before else "truefalse")
    assert (world.main_workspace("ana@acme.example") == ACME) is not here_before


def test_a_company_role_and_a_try_that_broke_off_still_open_this_workspace_first(world):
    world.client.table("sso_configurations").update({"default_role": "sales_lead"}).eq("org_id", ACME).execute()
    with world.browser() as browser:
        world.pg.psql("ALTER FUNCTION public.join_by_company_sign_in RENAME TO away")
        assert world.back(browser, world.go(browser)) == "try_again"
        world.pg.psql("ALTER FUNCTION public.away RENAME TO join_by_company_sign_in")
        assert world.role("ana@acme.example") == ""
        assert world.back(browser, world.go(browser)).startswith("token")
    assert world.role("ana@acme.example") == "sales_lead" and world.main_workspace("ana@acme.example") == ACME


def test_only_an_owner_chooses_who_signs_people_in(world):
    boss, admin = world.person("boss@acme.example"), world.person("admin@acme.example")
    for who, role in ((boss, "owner"), (admin, "admin")):
        world.client.table("organization_members").insert({"org_id": ACME, "user_id": who, "role": role}).execute()
    new = {"provider_type": "oidc", "oidc_issuer": "https://mine.example", "oidc_client_id": "x", "oidc_client_secret": "y"}
    domain = world.client.table("sso_domains").select("id").execute().data[0]["id"]
    with world.browser() as browser:
        def ask():
            return [browser.post("/api/auth/sso" + path, json=body).status_code for path, body in (
                ("/config", new), ("/config/enable", {}), ("/domains", {"domain": "two.example"}), (f"/domains/{domain}/verify", {}))]
        world.me = admin
        assert ask() == [403] * 4
        assert world.client.table("sso_configurations").select("oidc_issuer").execute().data == [{"oidc_issuer": ISSUER}]
        assert browser.post("/api/auth/sso/config/disable").status_code == 200  # Turning it off is safe for anyone who runs the workspace.
        world.me = boss
        assert ask() == [200] * 4
        world.client.table("organization_members").update({"role": "admin"}).eq("user_id", boss).execute()
        world.me = admin
        assert ask()[0] == 200  # An older workspace, with no owner at all.
        assert browser.post("/api/auth/sso/config", json={**new, "default_role": "admin"}).status_code == 400
    assert {"sso.configuration.saved", "sso.configuration.enabled", "sso.configuration.disabled", "sso.domain.verified"} <= {said["action"] for said in world.audit}


def test_a_domain_another_workspace_still_proves_is_refused_plainly(world):
    world.workspace(OTHER)
    theirs = company_sign_in.add_domain(world.client, OTHER, "acme.example")
    world.dns[theirs["record_host"]] = [*world.dns.get(theirs["record_host"], []), theirs["record_value"]]
    with pytest.raises(company_sign_in.DomainTaken):
        company_sign_in.verify_domain(world.client, OTHER, theirs["id"])


def test_details_that_cannot_work_say_so(saml):
    saml.client.table("sso_configurations").update({"saml_sso_url": "javascript:alert(1)"}).eq("org_id", ACME).execute()
    with saml.browser() as browser:
        refused = browser.post("/api/auth/sso/start", json={"email": "ana@acme.example"})
    assert refused.status_code == 400 and "Ask your admin" in refused.json()["detail"]


def test_an_answer_that_names_another_provider_is_refused(world):
    with world.browser() as browser:
        assert world.back(browser, world.go(browser), iss="https://evil.example") == "provider"
        assert world.back(browser, world.go(browser), iss=ISSUER).startswith("token")


def test_people_removed_before_this_existed_are_remembered(world):
    ana, bob = world.person("ana@acme.example"), world.person("bob@acme.example")
    world.client.table("organization_members").insert({"org_id": ACME, "user_id": bob, "role": "member"}).execute()
    for who in (ana, bob, "not-a-person"):
        world.pg.psql(f"INSERT INTO public.audit_events (org_id, action, metadata) VALUES ('{ACME}', 'org.member.removed', '{json.dumps({'removed_user_id': who})}')")
    cat = world.person("cat@acme.example")
    world.pg.psql(f"INSERT INTO public.audit_logs (org_id, action, details) VALUES ('{ACME}', 'org.member.removed', '{json.dumps({'removed_user_id': cat})}')")
    world.pg.psql((MIGRATIONS / "20261230140000_company_sign_in.sql").read_text())  # Also: applying it twice does no harm.
    assert set(world.pg.value("SELECT user_id FROM public.org_former_members").split()) == {ana, cat}


@pytest.mark.parametrize(("config", "email", "ends"), [
    ({"default_role": "owner"}, "ana@acme.example", "member"), ({"default_role": "admin"}, "ana@acme.example", "member"),
    ({"default_role": "viewer"}, "ana@acme.example", "viewer"), ({"auto_provision_users": False}, "ana@acme.example", None),
    ({"allowed_domains": ["else.example"]}, "ana@acme.example", None), ({"allowed_domains": ["ACME.example"]}, "ana@acme.example", "member")])
def test_what_the_workspace_chose_is_kept_to(world, config, email, ends):
    world.client.table("sso_configurations").update(config).eq("org_id", ACME).execute()
    with world.browser() as browser:
        came = world.back(browser, world.go(browser))
    assert came == (f"token-for-{email}" if ends else "not_invited" if "auto_provision_users" in config else "other_domain")
    assert world.role(email) == (ends or "")


def test_turned_off_people_and_workspaces_stay_out(world):
    ana = world.person("ana@acme.example")
    world.pg.psql(f"UPDATE public.users SET org_id = '{ACME}', status = 'disabled' WHERE auth_user_id = '{ana}'")
    with world.browser() as browser:
        assert world.back(browser, world.go(browser)) == "turned_off"
        asked = world.go(browser)
        world.plan[ACME] = False
        assert world.back(browser, asked) == "not_set_up"
        assert browser.post("/api/auth/sso/start", json={"email": "ana@acme.example"}).status_code == 404
        world.plan[ACME] = True
        world.client.table("sso_configurations").update({"is_enabled": False}).eq("org_id", ACME).execute()
        assert browser.post("/api/auth/sso/start", json={"email": "ana@acme.example"}).status_code == 404


def test_a_browser_reads_none_of_it(database, world):
    for role in ("anon", "authenticated"):
        for table in ("sso_domains", "sso_configurations", "sso_sessions", "org_former_members"):
            with pytest.raises(Exception, match="permission denied"):
                database(role).table(table).select("*").limit(1).execute()
        with pytest.raises(Exception, match="permission denied"):
            database(role).rpc("sign_in_for_email", {"p_email": "ana@acme.example"}).execute()


@pytest.mark.parametrize("bad", ["", "acme", "http://acme.example", "acme.example/x", "*.acme.example", "a b.example"])
def test_only_a_plain_domain_is_taken(bad):
    with pytest.raises(ValueError, match="domain"):
        company_sign_in.clean_domain(bad)
