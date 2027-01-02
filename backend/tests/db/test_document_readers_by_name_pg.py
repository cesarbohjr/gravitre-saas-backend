"""The people a sync names on a restricted source, and matching them by email, on real PostgreSQL."""
from __future__ import annotations

import subprocess

import pytest

from tests.db.pg_harness import MIGRATIONS, requires_pg
from tests.db.test_document_access_pg import ADMIN, EXPECTED, LEFT, NOBODYS, ORG, OTHER_ORG, OUTSIDER, OWNER, SHARED, World, _world

pytestmark = requires_pg
SIGN_IN = (MIGRATIONS / "20261230140000_company_sign_in.sql").read_text()
SIGN_IN = SIGN_IN[SIGN_IN.index("create or replace function public.sign_in_for_email("):SIGN_IN.index("grant execute on function public.sign_in_for_email(text)")]
READERS = (MIGRATIONS / "20261230260000_document_readers_by_name.sql").read_text()
USERS = """CREATE TABLE auth.users (id uuid primary key, email text, encrypted_password text, email_confirmed_at timestamptz, deleted_at timestamptz,
  is_sso_user boolean not null default false, created_at timestamptz not null default now() - interval '1 day', confirmation_sent_at timestamptz, raw_app_meta_data jsonb not null default '{}');"""


@pytest.fixture(scope="module")
def world():
    with _world(False) as pg:
        here = World(pg, False)
        here.migrate()
        pg.psql(USERS + SIGN_IN + READERS)
        here.migrate(READERS)  # Running it again changes nothing.
        yield here


def _name(world: World, *people: str) -> None:
    world.pg.psql(f"UPDATE public.rag_sources SET access = 'restricted', readers = ARRAY[{','.join(repr(p) for p in people)}]::uuid[] WHERE id = '{SHARED}';")


def test_only_who_is_named_and_still_in_the_workspace_may_read_it_besides_owners_and_admins(world):
    assert {user: world.readable(user) for user in EXPECTED} == EXPECTED  # Nobody is named yet, so nothing changed.
    _name(world, NOBODYS, LEFT, OUTSIDER)
    for user in EXPECTED:
        expected = EXPECTED[user] | ({"shared"} if user in (NOBODYS, OWNER, ADMIN) else set())
        assert world.readable(user) == world.search(user) == expected, user
    assert world.readable(None) == set() and world.search(OUTSIDER, org=OTHER_ORG) == {"foreign"}
    _name(world)
    assert world.readable(NOBODYS) == set() and "shared" in world.readable(OWNER)


def test_an_email_names_someone_only_when_confirmed_and_in_this_workspace(world):
    who = {NOBODYS: ("Ana@Example.com", "now()"), ADMIN: ("unconfirmed@example.com", "NULL"), OUTSIDER: ("other@example.com", "now()"), LEFT: ("left@example.com", "now()")}
    world.pg.psql("".join(f"INSERT INTO auth.users (id, email, email_confirmed_at) VALUES ('{i}', '{email}', {at});" for i, (email, at) in who.items()))
    asked = "SELECT string_agg(email || ' ' || user_id, ',') FROM public.members_by_confirmed_email('{}', ARRAY['ana@example.com', 'unconfirmed@example.com', 'other@example.com', 'left@example.com', 'nobody@example.com']);"
    assert world.pg.value(asked.format(ORG)) == f"ana@example.com {NOBODYS}"
    assert world.pg.value(asked.format(OTHER_ORG)) == f"other@example.com {OUTSIDER}"
    for role in ("anon", "authenticated"):
        with pytest.raises(subprocess.CalledProcessError):
            world.pg.psql(f"SET ROLE {role}; {asked.format(ORG)}")
