"""Who may find a document, on real PostgreSQL.

Applies ``20261230150000_document_search_access.sql`` on top of the table shapes, policies
and foreign keys it changes. Every case that hides a restricted source also shows the
shared one found and the restricted one found by somebody who may have it.

pgvector is not installed everywhere: the vector type is then a stand-in (an array
and its own ``<=>``), so the rule in ``rag_search`` is still run. With pgvector the
same tests also run on the real type.
"""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.db.pg_harness import MIGRATIONS, PG_BIN, pg_cluster, requires_pg

pytestmark = requires_pg

MIGRATION = (MIGRATIONS / "20261230150000_document_search_access.sql").read_text()

ORG = "11111111-1111-4111-8111-111111111111"
OTHER_ORG = "99999999-1111-4111-8111-111111111111"


def _uid(n: int) -> str:
    return f"00000000-0000-4000-8000-0000000000{n:02d}"


OWNER, ADMIN, CREATOR, FINANCE, FINANCE_MANAGER, SALES, NOBODYS, OUTSIDER, LEFT = (_uid(n) for n in range(1, 10))
D_FINANCE, D_SALES, D_OTHER = (_uid(n) for n in range(20, 23))
A_LABEL, A_ASSIGNED = (_uid(n) for n in range(30, 32))
SHARED, BY_DEPT, BY_AGENT, BY_ASSIGNED, BY_BOTH, FOREIGN = (_uid(n) for n in range(40, 46))
NAMES = {SHARED: "shared", BY_DEPT: "dept", BY_AGENT: "agent", BY_ASSIGNED: "assigned", BY_BOTH: "both", FOREIGN: "foreign"}

# Assigned only in agents' Knowledge panels, which leaves the source itself without agent or department. Planted by _in_panels.
IN_PANELS, SWITCHED_OFF, PANEL_AND_DEPT = (_uid(n) for n in range(50, 53))
PANEL_NAMES = {IN_PANELS: "panels", SWITCHED_OFF: "off", PANEL_AND_DEPT: "panel and dept"}

EXPECTED = {
    OWNER: {"dept", "agent", "assigned", "both"},
    ADMIN: {"dept", "agent", "assigned", "both"},
    CREATOR: {"agent"},  # made A_LABEL, in no department: not "both", which also asks for the department
    FINANCE: {"dept", "agent", "both"},
    FINANCE_MANAGER: {"dept", "agent", "both"},
    SALES: {"assigned"},
    NOBODYS: set(),
    OUTSIDER: set(),
    LEFT: set(),  # still listed in the department, no longer in the workspace
}


def _pgvector() -> bool:
    if PG_BIN is None:
        return False
    share = PG_BIN.parent.parent.parent.parent / "share" / "postgresql" / PG_BIN.parent.name / "extension"
    return (share / "vector.control").exists()


STAND_IN = """
CREATE DOMAIN public.vector AS float8[];
CREATE FUNCTION public.apart(float8[], float8[]) RETURNS float8 LANGUAGE sql IMMUTABLE AS
  $$ SELECT coalesce(sum(abs(x - y)), 0) FROM unnest($1, $2) AS t(x, y) $$;
CREATE OPERATOR public.<=> (LEFTARG = float8[], RIGHTARG = float8[], FUNCTION = public.apart);
"""

TABLES = f"""
CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE SCHEMA auth;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS
  $$ SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
CREATE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS
  $$ SELECT jsonb_build_object('org_id', '{ORG}') $$;
GRANT USAGE ON SCHEMA public, auth TO anon, authenticated, service_role;
CREATE TABLE public.organization_members (org_id uuid NOT NULL, user_id uuid NOT NULL, role text NOT NULL);
CREATE TABLE public.departments (id uuid PRIMARY KEY, org_id uuid NOT NULL, name text NOT NULL);
CREATE TABLE public.department_members (
  department_id uuid REFERENCES public.departments(id) ON DELETE CASCADE, user_id uuid NOT NULL, role text NOT NULL DEFAULT 'viewer');
CREATE TABLE public.department_resource_assignments (
  org_id uuid NOT NULL, department_id uuid REFERENCES public.departments(id) ON DELETE CASCADE,
  resource_type text NOT NULL, resource_id text NOT NULL);
CREATE TABLE public.agents (id uuid PRIMARY KEY, org_id uuid NOT NULL, name text, department text, created_by uuid);
CREATE TABLE public.rag_sources (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, title text,
  environment text NOT NULL DEFAULT 'default', deleted_at timestamptz,
  department_id uuid REFERENCES public.departments(id) ON DELETE SET NULL,
  agent_id uuid REFERENCES public.agents(id) ON DELETE SET NULL);
CREATE TABLE public.agent_knowledge_assignments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL,
  agent_id uuid NOT NULL REFERENCES public.agents(id) ON DELETE CASCADE,
  source_type text NOT NULL, source_id text NOT NULL, enabled boolean NOT NULL DEFAULT true);
CREATE TABLE public.rag_documents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, title text,
  source_id uuid NOT NULL REFERENCES public.rag_sources(id) ON DELETE CASCADE,
  environment text NOT NULL DEFAULT 'default', is_active boolean NOT NULL DEFAULT true);
CREATE TABLE public.rag_chunks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, source_id uuid NOT NULL,
  document_id uuid NOT NULL REFERENCES public.rag_documents(id) ON DELETE CASCADE,
  chunk_index int NOT NULL DEFAULT 0, content text, environment text NOT NULL DEFAULT 'default');
CREATE TABLE public.rag_embeddings (
  chunk_id uuid PRIMARY KEY REFERENCES public.rag_chunks(id) ON DELETE CASCADE,
  org_id uuid NOT NULL, environment text NOT NULL DEFAULT 'default', embedding vector(1536));
CREATE TABLE public.rag_ingest_jobs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, source_id uuid, external_id text);
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO authenticated;
GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
ALTER TABLE public.organization_members ENABLE ROW LEVEL SECURITY;
CREATE POLICY members_self ON public.organization_members FOR SELECT USING (user_id = auth.uid());
"""

POLICIES_BEFORE = "\n".join(
    f'ALTER TABLE public.{t} ENABLE ROW LEVEL SECURITY; CREATE POLICY "{p}" ON public.{t} FOR ALL USING '
    "(org_id = (SELECT org_id FROM public.organization_members WHERE user_id = auth.uid() LIMIT 1));"
    for t, p in (
        ("rag_sources", "rag_sources_org"), ("rag_documents", "rag_documents_org"), ("rag_chunks", "rag_chunks_org"),
        ("rag_embeddings", "rag_embeddings_org"), ("rag_ingest_jobs", "rag_ingest_jobs_org"),
        ("departments", "departments_org_scope"),
        ("department_resource_assignments", "department_resource_assignments_org_isolation"),
        ("agents", "agents_org_scope"), ("agent_knowledge_assignments", "agent_knowledge_assignments_org"),
    )
) + """
ALTER TABLE public.department_members ENABLE ROW LEVEL SECURITY;
CREATE POLICY "department_members_org_scope" ON public.department_members FOR ALL USING (
  department_id IN (SELECT id FROM public.departments));
"""

PEOPLE = f"""
INSERT INTO public.organization_members VALUES
  ('{ORG}', '{OWNER}', 'owner'), ('{ORG}', '{ADMIN}', 'admin'), ('{ORG}', '{CREATOR}', 'member'),
  ('{ORG}', '{FINANCE}', 'member'), ('{ORG}', '{FINANCE_MANAGER}', 'member'), ('{ORG}', '{SALES}', 'member'),
  ('{ORG}', '{NOBODYS}', 'member'), ('{OTHER_ORG}', '{OUTSIDER}', 'owner');
INSERT INTO public.departments VALUES
  ('{D_FINANCE}', '{ORG}', 'Finance'), ('{D_SALES}', '{ORG}', 'Sales'), ('{D_OTHER}', '{OTHER_ORG}', 'Finance');
INSERT INTO public.department_members VALUES
  ('{D_FINANCE}', '{FINANCE}', 'viewer'), ('{D_FINANCE}', '{FINANCE_MANAGER}', 'admin'), ('{D_SALES}', '{SALES}', 'viewer'),
  ('{D_OTHER}', '{OUTSIDER}', 'admin'), ('{D_FINANCE}', '{LEFT}', 'viewer');
INSERT INTO public.agents VALUES
  ('{A_LABEL}', '{ORG}', 'Payroll helper', ' finance ', '{CREATOR}'), ('{A_ASSIGNED}', '{ORG}', 'Quote helper', 'Operations', NULL);
INSERT INTO public.department_resource_assignments VALUES ('{ORG}', '{D_SALES}', 'agent', '{A_ASSIGNED}');
"""


def _panel(source: str, agent: str, enabled: bool = True) -> str:
    return ("INSERT INTO public.agent_knowledge_assignments (org_id, agent_id, source_type, source_id, enabled) "
            f"VALUES ('{ORG}', '{agent}', 'rag_source', '{source}', {enabled});")


def _in_panels() -> str:
    """Two agents name the first; the second is switched off; the third also names a department on the source."""
    out = []
    for source, name in PANEL_NAMES.items():
        dept = f"'{D_FINANCE}'" if source == PANEL_AND_DEPT else "NULL"
        out.append(
            f"INSERT INTO public.rag_sources (id, org_id, title, department_id) VALUES ('{source}', '{ORG}', '{name}', {dept});"
            f"INSERT INTO public.rag_documents (id, org_id, title, source_id) VALUES ('{source}', '{ORG}', '{name}', '{source}');"
            f"INSERT INTO public.rag_chunks (id, org_id, source_id, document_id, content) VALUES ('{source}', '{ORG}', '{source}', '{source}', '{name} text');"
            f"INSERT INTO public.rag_embeddings (chunk_id, org_id, embedding) VALUES ('{source}', '{ORG}', '{{0.9}}');"
        )
    return "".join(out) + (
        _panel(IN_PANELS, A_LABEL) + _panel(IN_PANELS, A_ASSIGNED) + _panel(SWITCHED_OFF, A_LABEL, False) + _panel(PANEL_AND_DEPT, A_LABEL)
        # The same id under another type of knowledge is not this source.
        + f"INSERT INTO public.agent_knowledge_assignments (org_id, agent_id, source_type, source_id) VALUES ('{ORG}', '{A_LABEL}', 'knowledge_pack', '{SHARED}');"
    )


PANELS_EXPECTED = {
    ADMIN: {"panels", "off", "panel and dept"}, FINANCE: {"panels", "panel and dept"}, SALES: {"panels"}, CREATOR: {"panels"}, NOBODYS: set(),
}


def _plant(real_vector: bool) -> str:
    out = []
    for i, (sid, name) in enumerate(NAMES.items()):
        org = OTHER_ORG if name == "foreign" else ORG
        dept = f"'{D_FINANCE}'" if name in {"dept", "both"} else "NULL"
        agent = f"'{A_LABEL}'" if name in {"agent", "both"} else f"'{A_ASSIGNED}'" if name == "assigned" else "NULL"
        vec = "[" + ",".join([f"0.{i + 1}"] * 1536) + "]" if real_vector else "{0." + str(i + 1) + "}"
        out.append(
            f"INSERT INTO public.rag_sources (id, org_id, title, department_id, agent_id) VALUES ('{sid}', '{org}', '{name}', {dept}, {agent});"
            f"INSERT INTO public.rag_documents (id, org_id, title, source_id) VALUES ('{sid}', '{org}', '{name}', '{sid}');"
            f"INSERT INTO public.rag_chunks (id, org_id, source_id, document_id, content) VALUES ('{sid}', '{org}', '{sid}', '{sid}', '{name} text');"
            f"INSERT INTO public.rag_embeddings (chunk_id, org_id, embedding) VALUES ('{sid}', '{org}', '{vec}');"
            f"INSERT INTO public.rag_ingest_jobs (org_id, source_id, external_id) VALUES ('{org}', '{sid}', '{name}');"
        )
    return "\n".join(out)


class World:
    def __init__(self, pg, real_vector: bool) -> None:
        self.pg, self.real = pg, real_vector
        self.query = "[" + ",".join(["0.1"] * 1536) + "]" if real_vector else "{0.1}"

    def migrate(self, sql: str = MIGRATION) -> None:
        self.pg.psql(sql if self.real else sql.replace("vector(1536)", "vector"))

    def readable(self, user: str | None, org: str = ORG) -> set[str]:
        who = f"'{user}'" if user else "NULL"
        got = json.loads(self.pg.value(f"SET ROLE service_role; SELECT public.rag_reader('{org}', {who});").splitlines()[-1])
        return {(NAMES | PANEL_NAMES)[i] for i in got["readable"]}

    def version(self) -> str:
        return json.loads(self.pg.value(f"SELECT public.rag_reader('{ORG}');"))["version"]

    def search(self, user: str | None, extra: str = "", org: str = ORG) -> set[str]:
        who = f"'{user}'" if user else "NULL"
        out = self.pg.value(
            "SELECT coalesce(string_agg(source_title, ','), '') FROM public.rag_search("
            f"p_org_id => '{org}', p_query_embedding => '{self.query}', p_top_k => 50{extra}, p_readable_source_ids => "
            f"(SELECT array(SELECT jsonb_array_elements_text(public.rag_reader('{org}', {who})->'readable'))::uuid[]));"
        )
        return set(filter(None, out.split(",")))

    def as_user(self, user: str, sql: str, *, check: bool = True):
        return self.pg.psql(
            f"SET ROLE authenticated; SELECT set_config('request.jwt.claim.sub', '{user}', false); {sql}", check=check
        )

    def direct(self, user: str, table: str, column: str = "title") -> set[str]:
        out = self.as_user(user, f"SELECT 'row:' || {column} FROM public.{table};").stdout
        return {line.strip().removeprefix("row:").removesuffix(" text") for line in out.splitlines() if line.strip().startswith("row:")}


def _world(real_vector: bool):
    vector = "CREATE EXTENSION vector;" if real_vector else STAND_IN
    tables = TABLES if real_vector else TABLES.replace("vector(1536)", "vector")
    return pg_cluster(vector, tables, POLICIES_BEFORE, PEOPLE, _plant(real_vector))


@pytest.fixture(scope="module", params=[False, True], ids=["stand-in", "pgvector"])
def settled(request):
    """After the migration; nothing below changes it."""
    if request.param and not _pgvector():
        pytest.skip("pgvector extension not installed")
    with _world(request.param) as pg:
        world = World(pg, request.param)
        world.migrate()
        yield world


@pytest.fixture()
def before():
    """Before the migration, for the tests that change things."""
    with _world(False) as pg:
        yield World(pg, False)


@pytest.mark.parametrize("user", list(EXPECTED))
def test_who_may_read_what(settled, user):
    org = ORG
    assert settled.readable(user, org) == EXPECTED[user]
    assert settled.search(user, org=org) == {"shared"} | EXPECTED[user]


def test_no_person_finds_shared_documents_only(settled):
    assert settled.readable(None) == set()
    assert settled.search(None) == {"shared"}


def test_a_search_by_meaning_that_does_not_say_who_reads_finds_shared_documents_only(settled):
    """The eight arguments of the call before this migration, by name as PostgREST does."""
    out = settled.pg.value(
        "SELECT string_agg(source_title, ',') FROM public.rag_search("
        f"p_org_id => '{ORG}', p_query_embedding => '{settled.query}', p_top_k => 50, p_source_id => NULL, "
        "p_document_id => NULL, p_environment => 'default', p_department_id => NULL, p_agent_id => NULL);"
    )
    assert out == "shared"
    assert settled.pg.value("SELECT count(*) FROM pg_proc WHERE proname = 'rag_search';") == "1"


def test_choosing_an_agent_only_narrows(settled):
    agent = f", p_agent_id => '{A_LABEL}'"
    assert settled.search(NOBODYS, agent) == {"shared"}
    assert settled.search(FINANCE, agent) == {"shared", "dept", "agent", "both"}
    assert settled.search(OWNER, agent) == {"shared", "dept", "agent", "both"}  # not the other agent's
    assert settled.search(SALES, f", p_agent_id => '{A_ASSIGNED}'") == {"shared", "assigned"}


def test_a_list_of_another_workspace_opens_nothing(settled):
    assert settled.readable(OWNER, OTHER_ORG) == set()
    assert settled.search(OUTSIDER, org=OTHER_ORG) == {"foreign"}
    ids = ",".join(f"'{i}'" for i in NAMES)
    out = settled.pg.value(
        f"SELECT string_agg(source_title, ',') FROM public.rag_search('{OTHER_ORG}', '{settled.query}', 50, "
        f"p_readable_source_ids => ARRAY[{ids}]::uuid[]);"
    )
    assert out == "foreign"


def test_existing_assignments_become_restricted_and_nothing_else_changes(before):
    snapshot = "SELECT string_agg(concat_ws('|', id, title, agent_id, department_id), ',' ORDER BY id) FROM public.rag_sources;"
    was = before.pg.value(snapshot)
    before.migrate()
    assert before.pg.value(snapshot) == was
    assert before.pg.value(
        "SELECT string_agg(title || ':' || access, ',' ORDER BY title) FROM public.rag_sources;"
    ) == "agent:restricted,assigned:restricted,both:restricted,dept:restricted,foreign:workspace,shared:workspace"
    # Running it again changes nothing, a source restricted by hand included.
    before.pg.psql(f"UPDATE public.rag_sources SET access = 'restricted' WHERE id = '{SHARED}';")
    before.migrate()
    assert before.search(NOBODYS) == set() and before.search(OWNER) == set(NAMES.values()) - {"foreign"}


def test_assigning_restricts_and_sharing_needs_the_assignment_gone(before):
    before.migrate()
    was = before.version()
    before.pg.psql(f"UPDATE public.rag_sources SET department_id = '{D_SALES}' WHERE id = '{SHARED}';")
    assert before.version() != was
    assert before.search(NOBODYS) == set() and before.search(SALES) == {"shared", "assigned"}
    before.pg.psql(f"UPDATE public.rag_sources SET access = 'workspace' WHERE id = '{SHARED}';")
    assert before.search(NOBODYS) == set(), "still assigned, so still restricted"
    before.pg.psql(f"UPDATE public.rag_sources SET access = 'workspace', department_id = NULL WHERE id = '{SHARED}';")
    assert before.search(NOBODYS) == {"shared"} and before.version() == was
    with pytest.raises(subprocess.CalledProcessError):
        before.pg.psql(f"UPDATE public.rag_sources SET access = 'public' WHERE id = '{SHARED}';")


@pytest.mark.parametrize("deleted_by", ["backend", "member"])
def test_deleting_an_agent_or_department_leaves_its_documents_to_admins(before, deleted_by):
    before.migrate()
    delete_agent = f"DELETE FROM public.agents WHERE id = '{A_LABEL}';"
    if deleted_by == "member":
        before.as_user(NOBODYS, delete_agent)
    else:
        before.pg.psql(delete_agent)
    # "both" also named Finance: it must not open up to Finance because the agent is gone.
    assert before.search(FINANCE) == {"shared", "dept"}
    assert before.search(CREATOR) == {"shared"}
    before.pg.psql(f"DELETE FROM public.departments WHERE id = '{D_FINANCE}';")
    assert before.search(FINANCE) == {"shared"}
    assert before.search(ADMIN) == {"shared", "dept", "agent", "assigned", "both"}


def test_deleted_sources_old_documents_and_other_environments_stay_out(before):
    before.migrate()
    before.pg.psql(
        f"UPDATE public.rag_sources SET deleted_at = now() WHERE id = '{BY_DEPT}';"
        f"UPDATE public.rag_documents SET is_active = false WHERE id = '{BY_AGENT}';"
        f"UPDATE public.rag_sources SET environment = 'staging' WHERE id = '{BY_BOTH}';"
    )
    assert before.search(OWNER) == {"shared", "assigned"}


def test_a_source_in_an_agents_knowledge_panel_is_restricted_to_the_people_of_any_of_its_agents(before):
    before.pg.psql(_in_panels())
    before.migrate()
    for user, extra in PANELS_EXPECTED.items():
        assert before.search(user) == {"shared"} | EXPECTED[user] | extra, user
        assert before.readable(user) == EXPECTED[user] | extra, user
    assert before.search(None) == {"shared"}
    # Of the two agents of "panels", one is enough, and each on its own decides.
    before.pg.psql(f"UPDATE public.agent_knowledge_assignments SET enabled = false WHERE source_id = '{IN_PANELS}' AND agent_id = '{A_LABEL}';")
    assert "panels" in before.search(SALES) and "panels" not in before.search(FINANCE)


def test_assigning_in_the_panel_restricts_and_taking_it_away_never_shares(before):
    before.migrate()
    was = before.version()
    assert before.search(NOBODYS) == {"shared"}
    before.pg.psql(_panel(SHARED.upper(), A_ASSIGNED))
    assert before.version() != was
    assert before.search(NOBODYS) == set() and before.search(SALES) == {"shared", "assigned"} and "shared" not in before.search(FINANCE)
    before.pg.psql(f"UPDATE public.rag_sources SET access = 'workspace' WHERE id = '{SHARED}';")
    assert before.search(NOBODYS) == set(), "still assigned, so still restricted"
    before.pg.psql("DELETE FROM public.agent_knowledge_assignments;")
    assert before.search(NOBODYS) == set() and "shared" not in before.search(SALES) and "shared" in before.search(ADMIN)
    before.pg.psql(f"UPDATE public.rag_sources SET access = 'workspace' WHERE id = '{SHARED}';")
    assert before.search(NOBODYS) == {"shared"} and before.version() == was
    # Another workspace's assignment, or one of another kind, restricts nothing here.
    before.pg.psql(
        f"INSERT INTO public.agent_knowledge_assignments (org_id, agent_id, source_type, source_id) VALUES ('{OTHER_ORG}', '{A_LABEL}', 'rag_source', '{SHARED}'),"
        f" ('{ORG}', '{A_LABEL}', 'knowledge_pack', '{SHARED}');")
    assert before.search(NOBODYS) == {"shared"}


def test_deleting_an_agent_or_department_named_with_a_panel_opens_nothing(before):
    before.pg.psql(_in_panels() + _panel(BY_BOTH, A_ASSIGNED))
    before.migrate()
    before.pg.psql(f"DELETE FROM public.agents WHERE id = '{A_LABEL}';")
    # "panel and dept" named only that agent besides Finance, so Finance alone must not get it. "panels" and "both" keep the other.
    assert before.search(FINANCE) == {"shared", "dept"} and before.search(CREATOR) == {"shared"}
    assert before.search(SALES) == {"shared", "assigned", "panels"}
    before.pg.psql(f"DELETE FROM public.departments WHERE id = '{D_FINANCE}';")
    # Without its department, "both" would be left to the people of its remaining agent.
    assert before.search(SALES) == {"shared", "assigned", "panels"}
    assert before.search(ADMIN) == {"shared", "dept", "agent", "assigned", "both", "panels", "off", "panel and dept"}


@pytest.mark.parametrize("written", [f" {SHARED}", f"{SHARED.upper()}  ", f"\t{SHARED}\n"])
def test_an_older_assignment_with_spaces_in_its_id_counts_for_the_source_it_names(before, written):
    before.pg.psql(_panel(written, A_ASSIGNED))
    before.migrate()
    assert before.search(NOBODYS) == set() and before.search(SALES) == {"shared", "assigned"} and "shared" in before.search(ADMIN)
    assert before.pg.value("SELECT count(*) FROM public.agent_knowledge_assignments;") == "1"
    # Still counted when the access or the agent changes.
    before.pg.psql(f"UPDATE public.rag_sources SET access = 'workspace' WHERE id = '{SHARED}';")
    assert before.search(NOBODYS) == set()
    before.pg.psql(f"UPDATE public.rag_sources SET department_id = '{D_SALES}' WHERE id = '{SHARED}'; DELETE FROM public.agents WHERE id = '{A_ASSIGNED}';")
    assert "shared" not in before.search(SALES) and "shared" in before.search(ADMIN)


def test_a_new_assignment_has_its_spaces_taken_off_and_one_that_names_nothing_is_refused(before):
    before.migrate()
    before.pg.psql(_panel(f" {SHARED.upper()}\n", A_ASSIGNED))
    assert before.pg.value("SELECT source_id FROM public.agent_knowledge_assignments;") == SHARED
    assert before.search(NOBODYS) == set() and before.search(SALES) == {"shared", "assigned"}
    for wrong in ("", "refunds", f"{SHARED}x"):
        refused = before.pg.psql(_panel(wrong, A_LABEL), check=False)
        assert refused.returncode != 0 and "assigned by its id" in refused.stderr
    before.pg.psql(f"UPDATE public.agent_knowledge_assignments SET source_id = ' {BY_DEPT} ';")
    assert before.pg.value("SELECT source_id FROM public.agent_knowledge_assignments;") == BY_DEPT
    before.pg.psql(f"INSERT INTO public.agent_knowledge_assignments (org_id, agent_id, source_type, source_id) VALUES ('{ORG}', '{A_LABEL}', 'folder', ' /Policies ');")
    assert before.pg.value("SELECT '[' || source_id || ']' FROM public.agent_knowledge_assignments WHERE source_type = 'folder';") == "[ /Policies ]"
