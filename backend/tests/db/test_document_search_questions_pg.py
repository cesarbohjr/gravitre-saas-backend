"""Questions with the right documents written down first, asked of the search page's own route over real PostgreSQL.

What this can't show: how well a real model finds a page by its meaning. None is called here: a stand-in puts texts near each other when
they share words."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import math
import re
import zlib
from collections import Counter

import pytest

from tests.db.pg_harness import requires_pg

from tests.db.test_document_search_access_pg import _text, database  # noqa: F401
from tests.support import document_world
from tests.support.document_world import ADMIN, ORG, OUTSIDER

pytestmark = requires_pg
SOURCES = {"wiki": ("notion", "Company wiki", "workspace"), "desk": ("zendesk", "Support desk", "workspace"), "crm": ("hubspot", "Sales notes", "workspace"),
           "files": ("manual", "Contracts folder", "workspace"), "pay": ("manual", "Payroll", "restricted")}
# name: source, title, days since it changed there, passages
PAGES = {
    "refunds": ("wiki", "Refund policy", 5, ["Customers may return goods within 30 days.", "Refunds over 500 dollars need a manager. Payment terms are net 30."]),
    "refunds-old": ("wiki", "Refund policy 2024 (superseded)", 400, ["Customers may return goods within 14 days.", "This page is superseded."]),
    "leave": ("wiki", "Staff handbook: leave", 60, ["Annual leave is 25 days. Parental leave is 16 weeks."]),
    "expenses": ("wiki", "Staff handbook: expenses", 20, ["Claim travel within 60 days. Flights need approval."]),
    "oncall": ("wiki", "On-call guide", 3, ["Page the secondary after 15 minutes. Incident severity one is customer facing."]),
    "incident": ("desk", "Checkout outage 12 March", 250, ["The checkout outage lasted 42 minutes. Root cause: an expired certificate."]),
    "slow": ("desk", "Checkout is slow", 2, ["Customer says checkout is slow on mobile. No outage."]),
    "acme-ticket": ("desk", "Login problem at Acme", 10, ["They sign in at portal.acme.com and see a blank page."]),
    "acme-deal": ("crm", "Acme renewal", 15, ["Renewal in June, 40 seats. Wants net 45, we offered net 30."]),
    "globex-deal": ("crm", "Globex expansion", 1, ["Asked for a refund on unused seats. Payment terms net 300 days was a typo."]),
    "msa": ("files", "Globex master agreement", 700, ["The supplier is to be paid on receipt. Renewal is automatic."]),
    "campaign": ("crm", "Spring campaign brief", 30, ["Audience: lapsed customers. Budget 12,000 dollars."]),
    "deploy": ("wiki", "Deploying the API", 8, ["Use a staged release. Roll back with the previous image."]),
    "remote": ("wiki", "How it is to work at home", 9, ["Keep core hours. Tell your lead where you are."]),
    "people": ("wiki", "Who to ask in HR", 9, ["Ask HR about payslips."]),
    "manual": ("files", "Terms of carriage", 9, [f"The blue whale clause, part {n}." for n in range(25)]),
    "memo": ("files", "Memo to the harbour", 9, ["It says that the blue whale clause no longer applies to barges."]),
    "lease-umbra": ("files", "Lease, Umbra", 9, ["This lease is made between the parties named below. " * 13 + "The north gate clause applies to Umbra."]),
    "lease-initech": ("files", "Lease, Initech", 9, ["This lease is made between the parties named below. " * 13 + "The north gate clause applies to Initech."]),
    "crm-a": ("files", "Settings, first team", 9, ["The renewal window is set in Salesforce."]),
    "crm-b": ("files", "Settings, second team", 9, ["The renewal window is set in HubSpot."]),
    "lease-ru": ("files", "Договор", 9, ["Terms in Russian."]),
    "split": ("files", "Lease of the north dock", 9, ["The rent is due in alpha terms.", "Repairs are due in omega terms."]),
    "salaries": ("pay", "Salary bands", 5, ["Engineers: band 4. Refund of overpaid salary takes 30 days."]),
}
# Asked, the dates, and every document that is right. All of them must come back, and nothing else.
EXACT = [
    ('"net 30"', None, {"refunds", "acme-deal"}),
    ('"NET 30" renewal', None, {"acme-deal", "refunds"}),
    ('"to be"', None, {"msa"}),
    ('"how it is"', None, {"remote"}),
    ('"acme"', None, {"acme-ticket", "acme-deal"}),
    ('"acme" -renewal', None, {"acme-ticket"}),
    ('"root cause"', None, {"incident"}),
    ("refund -superseded", None, {"refunds", "globex-deal"}),
    ('refund -superseded -"unused seats"', None, {"refunds"}),
    ("title:handbook", None, {"leave", "expenses"}),
    ("title:handbook leave", None, {"leave", "expenses"}),
    ('title:"staff handbook" -title:expenses', None, {"leave"}),
    ("source:zendesk checkout", None, {"incident", "slow"}),
    ("source:zendesk checkout -slow", None, {"incident"}),
    ('source:"sales notes" seats', None, {"acme-deal", "globex-deal"}),
    ("source:hubspot source:zendesk acme", None, {"acme-ticket", "acme-deal"}),
    ("refund -source:notion", None, {"globex-deal"}),
    ("checkout outage", "7d", {"slow"}),
    ("checkout outage", "365d", {"slow", "incident"}),
    ('"customers may return"', None, {"refunds", "refunds-old"}),
    ('"customers may return"', "365d", {"refunds"}),
    ("source:notion refund", "30d", {"refunds"}),
    ('"blue whale clause"', None, {"manual", "memo"}),
    ('"north gate clause"', None, {"lease-umbra", "lease-initech"}),
    ('"HR" UK', None, {"people"}),
    ('"договор" аренды', None, {"lease-ru"}),
    ('"renewal window"', None, {"crm-a", "crm-b"}),
    ('"renewal window" hubspot', None, {"crm-a", "crm-b"}),
    ('"alpha terms" "omega terms"', None, {"split"}),
    ('"north dock" "omega terms"', None, {"split"}),
    ('"alpha terms" "blue whale"', None, set()),
    ('"alpha terms" -"omega terms"', None, set()),
    ('"green whale"', None, set()),
    ("source:sharepoint refund", None, set()),
]
# Asked in a person's own words, and the document that should be first, though others may follow.
FIRST = [
    ("how much parental leave do we give", "leave"), ("expired certificate root cause", "incident"), ("who approves flights", "expenses"),
    ("previous image roll back", "deploy"), ("lapsed customers campaign budget", "campaign"), ("page the secondary on call", "oncall"), ("supplier paid on receipt", "msa"),
]


def _near(text, *_a, **_kw):
    """A vector of 1,536 numbers from the words in a text."""
    counts = Counter(zlib.crc32(word.rstrip("s").encode()) % 1536 for word in re.findall(r"\w+", text.lower()))
    length = math.sqrt(sum(n * n for n in counts.values())) or 1.0
    return [round(counts.get(i, 0) / length, 6) for i in range(1536)]


@pytest.fixture(scope="module")
def pages(database):  # noqa: F811
    pg = database.rule.pg
    now = datetime.now(timezone.utc)
    pg.psql("DELETE FROM public.rag_sources; ALTER TABLE public.rag_sources ADD COLUMN type text, ADD COLUMN updated_at timestamptz DEFAULT now();"
            "CREATE OR REPLACE FUNCTION public.apart(float8[], float8[]) RETURNS float8 LANGUAGE sql IMMUTABLE AS $$ SELECT 1 - coalesce(sum(x * y), 0) FROM unnest($1, $2) AS t(x, y) $$;")
    pg.psql(f"INSERT INTO public.organization_members (org_id, user_id, role) VALUES ('{ORG}', '{ADMIN}', 'admin'), ('{ORG}', '{OUTSIDER}', 'member');")
    for name, (kind, title, access) in SOURCES.items():
        pg.psql(f"INSERT INTO public.rag_sources (org_id, title, type, environment, access) VALUES ('{ORG}', {_text(title)}, '{kind}', 'production', '{access}');")
    for name, (source, title, days, passages) in PAGES.items():
        changed = (now - timedelta(days=days)).isoformat()
        document = pg.value(f"INSERT INTO public.rag_documents (org_id, source_id, title, environment, is_active, metadata) SELECT '{ORG}', id, {_text(title)}, 'production', true, "
                            f"jsonb_build_object('notion_last_edited_time', '{changed}') FROM public.rag_sources WHERE title = {_text(SOURCES[source][1])} RETURNING id;").split()[0]
        for i, passage in enumerate(passages):
            pg.psql(f"WITH c AS (INSERT INTO public.rag_chunks (org_id, document_id, source_id, content, chunk_index, environment) SELECT '{ORG}', id, source_id, {_text(passage)}, {i}, 'production' "
                    f"FROM public.rag_documents WHERE id = '{document}' RETURNING id) INSERT INTO public.rag_embeddings (chunk_id, org_id, embedding, environment) SELECT id, '{ORG}', '{{{','.join(map(str, _near(f'{title} {passage}')))}}}', 'production' FROM c;")
    return database


@pytest.fixture(params=["by meaning and words", "by words, without embeddings"])
def ask(request, pages, monkeypatch):
    from app.rag import retrieval
    from app.routers import search
    from app.services import rag_service

    world = document_world.connect(monkeypatch, fallback="without" in request.param, environment="production")
    kept = world.table
    monkeypatch.setattr(world, "table", lambda name: pages.table(name) if name.startswith("rag_") else kept(name), raising=False)
    monkeypatch.setattr(world, "rpc", pages.rpc, raising=False)
    if "without" not in request.param:
        monkeypatch.setattr(rag_service, "embed_with_failover", lambda text, *_a, **_k: (_near(text), "openai"))
    served = document_world.serve(world, monkeypatch, search)
    for module, name in ((retrieval, "create_client"), (rag_service, "get_supabase_client")):
        monkeypatch.setattr(module, name, lambda *_a, **_k: world)

    def found(query, dates=None, who=OUTSIDER):
        got = served.call(who, "POST", "/api/search", json={"query": query, "filters": {"types": ["document"], **({"dateRange": dates} if dates else {})}})
        # Without embeddings it says it couldn't look by meaning.
        assert got.status_code == 200 and got.json()["incomplete"] is ("without" in request.param), got.text
        names = {title: name for name, (_, title, _, _) in PAGES.items()}
        return [names[row["title"]] for row in got.json()["results"]]

    found.served, found.by_meaning = served, "without" not in request.param
    return found


@pytest.mark.parametrize(("query", "dates", "right"), EXACT, ids=[f"{q} {d or ''}".strip() for q, d, _ in EXACT])
def test_exact_rules_bring_every_right_document_and_no_other(ask, query, dates, right):
    got = ask(query, dates)
    assert set(got) == right and len(got) == len(right)


@pytest.mark.parametrize(("query", "right"), FIRST, ids=[q for q, _ in FIRST])
def test_a_question_in_plain_words_brings_its_document_first(ask, query, right):
    assert ask(query)[:1] == [right]


def test_a_question_of_one_short_word(ask):
    """Words of two letters aren't in the word search of passages. A title has few words, so there they are looked for."""
    assert ask("HR")[:1] == ["people"]


def test_what_matched_is_shown_and_opens_its_source(ask, pages):
    [row] = ask.served.call(OUTSIDER, "POST", "/api/search", json={"query": '"root cause"', "filters": None}).json()["results"]
    assert row["entity_type"] == "document" and "Root cause: an expired certificate" in row["description"]
    assert row["url"] == f"/sources/{pages.rule.pg.value('SELECT id FROM public.rag_sources WHERE type = ' + _text('zendesk') + ';')}"


@pytest.mark.parametrize("rule", ["", "-engineers", "-pelicans", '-"takes 30 days"', '-"takes 31 days"', "source:payroll", "source:other", "-source:payroll", '"salary bands"', '"band 4"', "title:salary"])
def test_a_document_someone_may_not_read_answers_nothing_about_itself(ask, rule):
    assert "salaries" not in ask(f"salary {rule}")


def test_someone_who_may_read_it_finds_it_by_title_and_by_text(ask):
    assert ask("salary bands", who=ADMIN)[:1] == ask('"band 4"', who=ADMIN) == ["salaries"]
    assert ask('"salary bands" -engineers', who=ADMIN) == []


def test_a_rule_alone_says_what_is_missing(ask):
    got = ask.served.call(OUTSIDER, "POST", "/api/search", json={"query": "-draft", "filters": None})
    assert got.status_code == 400 and "words" in got.text
    got = ask.served.call(OUTSIDER, "POST", "/api/search", json={"query": "refund " + " ".join(f"-w{i}" for i in range(11)), "filters": None})
    assert got.status_code == 400 and "at most 10" in got.text


def test_more_matches_than_can_be_looked_at_is_said(ask, pages):
    pg = pages.rule.pg
    pg.psql(f"INSERT INTO public.rag_chunks (org_id, document_id, source_id, content, chunk_index, environment) SELECT '{ORG}', id, source_id, 'the same words again', g, 'production' "
            "FROM public.rag_documents, generate_series(10, 600) g WHERE title = 'Deploying the API';")
    try:
        got = ask.served.call(OUTSIDER, "POST", "/api/search", json={"query": '"same words again"', "filters": None}).json()
        assert got["incomplete"] is True and [r["title"] for r in got["results"]] == ["Deploying the API"]
    finally:
        pg.psql("DELETE FROM public.rag_chunks WHERE content = 'the same words again';")


def test_a_page_is_found_as_soon_as_it_is_indexed(ask, pages):
    """Also by someone who looked for it a moment before. The results of a search are kept for a few minutes elsewhere."""
    if not ask.by_meaning:
        return  # Nothing is kept of a search without meaning.
    pg = pages.rule.pg
    add = lambda words, n: pg.psql(f"INSERT INTO public.rag_chunks (org_id, document_id, source_id, content, chunk_index, environment) SELECT '{ORG}', id, source_id, '{words}', {n}, 'production' "  # noqa: E731
                                   "FROM public.rag_documents WHERE title = 'Deploying the API';")
    try:
        assert ask('"saffron pallets"') == []
        add("The saffron pallets go out on Tuesdays", 900)
        assert ask('"saffron pallets"') == ["deploy"]
    finally:
        pg.psql("DELETE FROM public.rag_chunks WHERE content LIKE '%saffron%';")
