"""Ordinary catalog reseed may not redefine an installed version (#638 7658063372).

Disposable PostgreSQL behind the real PostgREST binary, driven through
``postgrest.SyncPostgrestClient``. So ``upsert`` / ``on_conflict`` /
``ignore_duplicates`` and the NOT NULL / UNIQUE constraints behave as on Supabase.
The marketplace columns and constraints used here are copied from
``20260617130000_marketplace_unified_assets_schema.sql``; auth foreign keys and
unrelated columns are left out.

The real code runs unchanged: ``upsert_catalog_asset`` (seed),
``approve_asset_for_public_publish`` (versioned publish), ``_record_install``
(install / reinstall bookkeeping) and ``bound_play_runtime_inputs`` (what an
installed workflow's canvas may bind). Only the audit writer is stubbed.

Cases:
1. new asset setup: seed from empty -> v1 and one snapshot;
2. repeated identical seed: no new version, the snapshot is byte-identical;
3. changed entry through the ordinary seed: refused, and nothing changes;
4. approved publication: v2 snapshot appended, v1 kept; reseeding the matching
   entry then leaves ``current_version`` at 2;
5. reinstall moves only the intended org's install to v2.
"""
from __future__ import annotations

import dataclasses
import json
import os
import socket
import subprocess
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from postgrest import SyncPostgrestClient
from postgrest.exceptions import APIError

from app.marketplace.publish import approve_asset_for_public_publish
from app.marketplace.seed_catalog import catalog_assets_by_slug
from app.marketplace.seed_service import CatalogVersionChangeRequired, upsert_catalog_asset
from app.marketplace.service import _record_install
from app.workflows.play_declared_inputs import bound_play_runtime_inputs
from tests.db.pg_harness import pg_cluster, requires_pg

PLAY = "msp3-play-sla-rescue"
PUBLISHER = "00000000-0000-4000-8000-0000000000d1"
ORG_A, ORG_B = "00000000-0000-4000-8000-0000000000a1", "00000000-0000-4000-8000-0000000000a2"
WF_A, WF_B = "00000000-0000-4000-8000-0000000000b1", "00000000-0000-4000-8000-0000000000b2"
REVIEWER = "00000000-0000-4000-8000-0000000000e1"

ORIGINAL = catalog_assets_by_slug()[PLAY]
ORIGINAL_INPUTS = frozenset(ORIGINAL.config["runtime_inputs"])
CHANGED_INPUTS = ORIGINAL_INPUTS | {"OTHER_ID"}
CHANGED = dataclasses.replace(ORIGINAL, config={**ORIGINAL.config, "runtime_inputs": sorted(CHANGED_INPUTS)})

SCHEMA = """
CREATE ROLE catalog_api;
CREATE TABLE marketplace_assets (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  publisher_id uuid, org_id uuid,
  slug text NOT NULL, title text NOT NULL, description text,
  asset_type text NOT NULL, category text, department text,
  tags text[] NOT NULL DEFAULT '{}'::text[],
  visibility text NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'internal', 'public')),
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'pending_review', 'published', 'archived')),
  review_scope text, review_feedback text,
  pricing_type text NOT NULL DEFAULT 'free', price_cents integer NOT NULL DEFAULT 0,
  pack_tier text, currency text NOT NULL DEFAULT 'usd',
  config jsonb NOT NULL DEFAULT '{}'::jsonb,
  required_connectors jsonb NOT NULL DEFAULT '[]'::jsonb,
  required_permissions jsonb NOT NULL DEFAULT '[]'::jsonb,
  install_variables jsonb NOT NULL DEFAULT '[]'::jsonb,
  install_count integer NOT NULL DEFAULT 0,
  current_version integer NOT NULL DEFAULT 1 CHECK (current_version >= 1),
  published_at timestamptz, published_by uuid,
  business_outcome text, use_case text, estimated_hours_saved numeric,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT marketplace_assets_slug_key UNIQUE (slug)
);
CREATE TABLE marketplace_asset_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  asset_id uuid NOT NULL REFERENCES marketplace_assets(id) ON DELETE CASCADE,
  version_number integer NOT NULL CHECK (version_number >= 1),
  config jsonb NOT NULL,
  required_connectors jsonb NOT NULL DEFAULT '[]'::jsonb,
  required_permissions jsonb NOT NULL DEFAULT '[]'::jsonb,
  install_variables jsonb NOT NULL DEFAULT '[]'::jsonb,
  change_summary text, published_by uuid,
  published_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT marketplace_asset_versions_asset_version_key UNIQUE (asset_id, version_number)
);
CREATE TABLE marketplace_installs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL,
  asset_id uuid NOT NULL REFERENCES marketplace_assets(id) ON DELETE RESTRICT,
  asset_version integer NOT NULL CHECK (asset_version >= 1),
  installed_entity_type text NOT NULL, installed_entity_id uuid NOT NULL,
  install_variables jsonb NOT NULL DEFAULT '{}'::jsonb,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'failed', 'uninstalled')),
  installed_by uuid, installed_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(), metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE workflow_defs (id uuid PRIMARY KEY, org_id uuid NOT NULL, config jsonb NOT NULL DEFAULT '{}'::jsonb);
GRANT USAGE ON SCHEMA public TO catalog_api;
GRANT SELECT, INSERT, UPDATE ON marketplace_assets, marketplace_asset_versions, marketplace_installs,
  workflow_defs TO catalog_api;
-- The Supabase roles the migration's grants name; the seed calls it as service_role.
CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role;
GRANT service_role TO catalog_api;
"""

# The atomic publication function exactly as it ships.
PUBLICATION = (Path(__file__).resolve().parents[3] / "supabase" / "migrations"
               / "20261220090000_atomic_catalog_asset_publication.sql").read_text()


@contextmanager
def _postgrest():
    binary = os.environ.get("GRAVITRE_POSTGREST_BIN")
    if not binary:
        pytest.skip("set GRAVITRE_POSTGREST_BIN for disposable PostgREST")
    with pg_cluster(SCHEMA, PUBLICATION) as pg, ExitStack() as stack:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen([binary], env={
            "PGRST_DB_URI": f"postgresql://postgres@127.0.0.1:{pg.port}/postgres",
            "PGRST_DB_ANON_ROLE": "catalog_api", "PGRST_SERVER_HOST": "127.0.0.1",
            "PGRST_SERVER_PORT": str(port),
        }, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        stack.callback(process.wait, 5)
        stack.callback(process.terminate)
        url = f"http://127.0.0.1:{port}"
        with httpx.Client(trust_env=False) as probe:
            for _ in range(200):
                try:
                    if probe.get(url).is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("loopback PostgREST startup timed out")
        http = stack.enter_context(httpx.Client(trust_env=False, base_url=url))
        client = stack.enter_context(SyncPostgrestClient(url, http_client=http))
        yield pg, client


def _seed(client, entry):
    with patch("app.capabilities.agency_enrichment.enrichment_for_slug", return_value=None):
        return upsert_catalog_asset(client, PUBLISHER, entry)


def _dump(pg, table, order="id"):
    return pg.psql(f"SELECT coalesce(json_agg(t ORDER BY {order}), '[]') FROM {table} t;").stdout.strip()


def _snapshots(pg, asset_id):
    out = pg.psql(
        "SELECT version_number || ':' || (SELECT string_agg(v, ',' ORDER BY v) "
        "FROM jsonb_array_elements_text(config->'runtime_inputs') v) "
        f"FROM marketplace_asset_versions WHERE asset_id='{asset_id}' ORDER BY version_number;"
    ).stdout.split()
    return {int(v): frozenset(i.split(",")) for v, i in (row.split(":") for row in out)}


def _install(client, pg, org, workflow, asset_id):
    """An org installs the Play: workflow binding plus the real install bookkeeping."""
    pg.psql(
        f"INSERT INTO workflow_defs VALUES ('{workflow}', '{org}', "
        f"'{{\"marketplaceAssetId\": \"{asset_id}\", \"play\": {{\"key\": \"sla-rescue\", \"version\": \"1\"}}}}')"
        " ON CONFLICT (id) DO NOTHING;"
    )
    asset = client.table("marketplace_assets").select("*").eq("id", asset_id).limit(1).execute().data[0]
    return _record_install(
        client, org_id=org, asset=asset,
        installed={"entityType": "workflow", "entityId": workflow, "workflowId": workflow, "workflowIds": [workflow]},
        actor_id=REVIEWER, install_variables=None, checklist=[],
    )


@requires_pg
def test_seed_guard_keeps_installed_versions_on_postgres(monkeypatch):
    # PostgREST connects to this disposable cluster over 127.0.0.1, not a Unix socket.
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    with _postgrest() as (pg, client):
        # 1. New asset setup.
        asset_id = _seed(client, ORIGINAL)["id"]
        assert pg.value(f"SELECT current_version FROM marketplace_assets WHERE id='{asset_id}'") == "1"
        assert _snapshots(pg, asset_id) == {1: ORIGINAL_INPUTS}
        _install(client, pg, ORG_A, WF_A, asset_id)
        _install(client, pg, ORG_B, WF_B, asset_id)
        assert bound_play_runtime_inputs(client, ORG_A, WF_A) == ORIGINAL_INPUTS

        # 2. Repeated identical seed: same version, byte-identical snapshot.
        snapshots_before = _dump(pg, "marketplace_asset_versions")
        assert _seed(client, ORIGINAL)["id"] == asset_id
        assert pg.value(f"SELECT current_version FROM marketplace_assets WHERE id='{asset_id}'") == "1"
        assert _dump(pg, "marketplace_asset_versions") == snapshots_before

        # 3. Changed entry through the ordinary seed: refused, nothing changes.
        state = [_dump(pg, t) for t in ("marketplace_assets", "marketplace_asset_versions", "marketplace_installs")]
        with pytest.raises(CatalogVersionChangeRequired) as refused:
            _seed(client, CHANGED)
        assert refused.value.fields == ("config",) and refused.value.current_version == 1
        assert [_dump(pg, t) for t in ("marketplace_assets", "marketplace_asset_versions",
                                       "marketplace_installs")] == state
        assert bound_play_runtime_inputs(client, ORG_A, WF_A) == ORIGINAL_INPUTS

        # 4. Approved publication of the revision (pending public review staged by the test).
        inputs = json.dumps(sorted(CHANGED_INPUTS))
        pg.psql(
            "UPDATE marketplace_assets SET status='pending_review', review_scope='public', "
            f"config = jsonb_set(config, '{{runtime_inputs}}', '{inputs}'::jsonb) WHERE id='{asset_id}';"
        )
        with patch("app.marketplace.publish.write_audit_event"):
            approve_asset_for_public_publish(client, asset_id, actor_id=REVIEWER)
        assert pg.value(f"SELECT current_version FROM marketplace_assets WHERE id='{asset_id}'") == "2"
        assert _snapshots(pg, asset_id) == {1: ORIGINAL_INPUTS, 2: CHANGED_INPUTS}
        # Both installs are still on v1.
        assert bound_play_runtime_inputs(client, ORG_A, WF_A) == ORIGINAL_INPUTS
        assert bound_play_runtime_inputs(client, ORG_B, WF_B) == ORIGINAL_INPUTS
        # The catalog entry now matches v2: reseeding it is unchanged and never lowers the version.
        snapshots_before = _dump(pg, "marketplace_asset_versions")
        _seed(client, CHANGED)
        assert pg.value(f"SELECT current_version FROM marketplace_assets WHERE id='{asset_id}'") == "2"
        assert _dump(pg, "marketplace_asset_versions") == snapshots_before
        # The stale (v1) entry is now the changed one, and is refused.
        with pytest.raises(CatalogVersionChangeRequired):
            _seed(client, ORIGINAL)

        # 5. Reinstall moves only the intended install.
        _install(client, pg, ORG_A, WF_A, asset_id)
        versions = pg.psql("SELECT org_id || '=' || asset_version FROM marketplace_installs ORDER BY org_id;").stdout.split()
        assert versions == [f"{ORG_A}=2", f"{ORG_B}=1"]
        assert bound_play_runtime_inputs(client, ORG_A, WF_A) == CHANGED_INPUTS
        assert bound_play_runtime_inputs(client, ORG_B, WF_B) == ORIGINAL_INPUTS
        assert _snapshots(pg, asset_id) == {1: ORIGINAL_INPUTS, 2: CHANGED_INPUTS}


def _enrich(client, entry=CHANGED):
    with patch("app.capabilities.agency_enrichment.enrichment_for_slug",
               side_effect=lambda slug: object() if slug == PLAY else None):
        return upsert_catalog_asset(client, PUBLISHER, entry)


def _state(pg):
    return [_dump(pg, t) for t in ("marketplace_assets", "marketplace_asset_versions")]


def _current(pg, asset_id):
    return pg.value(f"SELECT current_version FROM marketplace_assets WHERE id='{asset_id}'")


def _publish_sql(asset_id, expected, inputs, publisher=PUBLISHER):
    """Call the function directly with the stored listing and changed runtime inputs."""
    return (f"SELECT public.publish_catalog_asset_version('{asset_id}', '{publisher}', {expected}, "
            f"to_jsonb(a) || jsonb_build_object('config', jsonb_set(a.config, '{{runtime_inputs}}', "
            f"'{json.dumps(sorted(inputs))}'::jsonb)), 'test publish', 'test baseline') "
            f"FROM marketplace_assets a WHERE a.id='{asset_id}';")


@requires_pg
def test_enrichment_path_runs_on_the_real_snapshot_schema(monkeypatch):
    """Acceptance: the approved enrichment path publishes on the migration's constraints."""
    # PostgREST connects to this disposable cluster over 127.0.0.1, not a Unix socket.
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    with _postgrest() as (pg, client):
        asset_id = _seed(client, ORIGINAL)["id"]
        _enrich(client)
        assert _current(pg, asset_id) == "2"
        assert _snapshots(pg, asset_id) == {1: ORIGINAL_INPUTS, 2: CHANGED_INPUTS}
        assert pg.value("SELECT count(*) FROM marketplace_asset_versions WHERE published_at IS NULL") == "0"
        assert frozenset(json.loads(pg.value(
            f"SELECT config->'runtime_inputs' FROM marketplace_assets WHERE id='{asset_id}'"))) == CHANGED_INPUTS


@requires_pg
def test_a_legacy_asset_without_a_snapshot_keeps_its_installed_version(monkeypatch):
    """An asset installed at v1 before snapshots existed: publishing preserves v1 first."""
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    with _postgrest() as (pg, client):
        asset_id = _seed(client, ORIGINAL)["id"]
        pg.psql(f"DELETE FROM marketplace_asset_versions WHERE asset_id='{asset_id}';")
        _enrich(client)
        assert _current(pg, asset_id) == "2"
        assert _snapshots(pg, asset_id) == {1: ORIGINAL_INPUTS, 2: CHANGED_INPUTS}
        assert pg.value("SELECT count(*) FROM marketplace_asset_versions WHERE published_at IS NULL") == "0"


@requires_pg
def test_the_new_version_is_invisible_until_commit_and_a_concurrent_publish_fails_closed(monkeypatch):
    import psycopg

    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    with _postgrest() as (pg, client):
        asset_id = _seed(client, ORIGINAL)["id"]
        dsn = f"host=127.0.0.1 port={pg.port} user=postgres dbname=postgres"
        with psycopg.connect(dsn) as writer, psycopg.connect(dsn, autocommit=True) as reader:
            writer.execute(_publish_sql(asset_id, 1, CHANGED_INPUTS))  # inside an open transaction
            # Another session still reads the previous version and cannot see the new snapshot.
            assert reader.execute(f"SELECT current_version FROM marketplace_assets WHERE id='{asset_id}'"
                                  ).fetchone() == (1,)
            assert reader.execute(f"SELECT array_agg(version_number ORDER BY version_number) "
                                  f"FROM marketplace_asset_versions WHERE asset_id='{asset_id}'").fetchone() == ([1],)
            # A concurrent publish waits on the row lock; it never interleaves.
            reader.execute("SET lock_timeout = '200ms'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                reader.execute(_publish_sql(asset_id, 1, CHANGED_INPUTS | {"THIRD_ID"}))
            writer.commit()
            assert reader.execute(f"SELECT current_version FROM marketplace_assets WHERE id='{asset_id}'"
                                  ).fetchone() == (2,)
            # The loser read version 1: after the commit it is refused, and nothing changes.
            before = _state(pg)
            with pytest.raises(psycopg.errors.SerializationFailure, match="catalog_version_stale"):
                reader.execute(_publish_sql(asset_id, 1, CHANGED_INPUTS | {"THIRD_ID"}))
            assert _state(pg) == before
        assert _snapshots(pg, asset_id) == {1: ORIGINAL_INPUTS, 2: CHANGED_INPUTS}


@requires_pg
def test_a_publish_racing_inside_another_cannot_commit_a_snapshot_the_pointer_never_reaches(monkeypatch):
    """Pause publication A between its version check and its pointer move; B must wait for it."""
    import threading

    import psycopg

    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    with _postgrest() as (pg, client):
        asset_id = _seed(client, ORIGINAL)["id"]
        pg.psql("CREATE FUNCTION pause_publication() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                "IF current_setting('test.pause', true) = 'on' THEN PERFORM pg_advisory_lock(42); "
                "PERFORM pg_advisory_unlock(42); END IF; RETURN NEW; END $$; "
                "CREATE TRIGGER pause_publication BEFORE INSERT ON marketplace_asset_versions "
                "FOR EACH ROW EXECUTE FUNCTION pause_publication();")
        dsn = f"host=127.0.0.1 port={pg.port} user=postgres dbname=postgres"
        outcome: dict = {}
        with psycopg.connect(dsn, autocommit=True) as gate, psycopg.connect(dsn, autocommit=True) as racer:
            gate.execute("SELECT pg_advisory_lock(42)")

            def publish_a():
                with psycopg.connect(dsn, autocommit=True) as conn:
                    conn.execute("SET test.pause = 'on'")
                    try:
                        outcome["a"] = conn.execute(_publish_sql(asset_id, 1, CHANGED_INPUTS)).fetchone()[0]
                    except psycopg.Error as exc:  # pragma: no cover - reported by the assertion below
                        outcome["a"] = exc

            thread = threading.Thread(target=publish_a)
            thread.start()
            for _ in range(200):  # until A waits inside its publication
                if gate.execute("SELECT count(*) FROM pg_stat_activity WHERE wait_event = 'advisory'"
                                ).fetchone()[0]:
                    break
                time.sleep(0.02)
            else:
                pytest.fail("publication A never reached its pause")
            racer.execute("SET lock_timeout = '300ms'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                racer.execute(_publish_sql(asset_id, 1, CHANGED_INPUTS | {"THIRD_ID"}))
            gate.execute("SELECT pg_advisory_unlock(42)")
            thread.join(10)
        assert outcome["a"] == 2
        assert _current(pg, asset_id) == "2"
        assert _snapshots(pg, asset_id) == {1: ORIGINAL_INPUTS, 2: CHANGED_INPUTS}


@requires_pg
def test_an_interrupted_publication_rolls_back_and_a_retry_publishes_exactly_one_version(monkeypatch):
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    with _postgrest() as (pg, client):
        asset_id = _seed(client, ORIGINAL)["id"]
        before = _state(pg)
        # Fail after both snapshot inserts, at the pointer move.
        pg.psql("CREATE FUNCTION interrupt() RETURNS trigger LANGUAGE plpgsql AS "
                "$$ BEGIN RAISE EXCEPTION 'interrupted'; END $$; "
                "CREATE TRIGGER interrupt BEFORE UPDATE ON marketplace_assets FOR EACH ROW EXECUTE FUNCTION interrupt();")
        with pytest.raises(APIError, match="interrupted"):
            _enrich(client)
        assert _state(pg) == before, "the snapshot and the pointer roll back together"
        pg.psql("DROP TRIGGER interrupt ON marketplace_assets;")

        _enrich(client)  # retry
        _enrich(client)  # a retry of a publication that already committed mints nothing
        assert _current(pg, asset_id) == "2"
        assert _snapshots(pg, asset_id) == {1: ORIGINAL_INPUTS, 2: CHANGED_INPUTS}


@requires_pg
def test_a_stale_publisher_cannot_overwrite_a_newer_version_or_an_archive(monkeypatch):
    from app.marketplace.seed_service import _update_approved_enrichment

    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    with _postgrest() as (pg, client):
        asset_id = _seed(client, ORIGINAL)["id"]
        stale = client.table("marketplace_assets").select("*").eq("id", asset_id).execute().data[0]
        _enrich(client)  # someone else publishes v2 first
        before = _state(pg)

        # A publisher still holding version 1 is refused, through the seed and directly.
        third = {**CHANGED.config, "runtime_inputs": sorted(CHANGED_INPUTS | {"THIRD_ID"})}
        with pytest.raises(RuntimeError, match="retry from its current version"):
            _update_approved_enrichment(client, stale, {**stale, "config": third}, slug=PLAY)
        assert "catalog_version_stale" in pg.psql(
            _publish_sql(asset_id, 1, CHANGED_INPUTS | {"THIRD_ID"}), check=False).stderr
        assert _state(pg) == before

        # Another publisher, or a tenant asset, is refused.
        other = "00000000-0000-4000-8000-0000000000d9"
        assert "catalog_publisher_mismatch" in pg.psql(
            _publish_sql(asset_id, 2, CHANGED_INPUTS | {"THIRD_ID"}, publisher=other), check=False).stderr
        assert _state(pg) == before

        # Archived snapshots are never rewritten, and the new version is above every existing one.
        pg.psql(f"INSERT INTO marketplace_asset_versions (asset_id, version_number, config, published_at) "
                f"VALUES ('{asset_id}', 5, '{{\"runtime_inputs\": [\"ARCHIVED_ID\"]}}', now());")
        archive = _dump(pg, "marketplace_asset_versions")
        pg.psql(_publish_sql(asset_id, 2, CHANGED_INPUTS | {"THIRD_ID"}))
        assert _current(pg, asset_id) == "6"
        snapshots = _snapshots(pg, asset_id)
        assert snapshots[1] == ORIGINAL_INPUTS and snapshots[2] == CHANGED_INPUTS
        assert snapshots[5] == frozenset({"ARCHIVED_ID"}) and snapshots[6] == CHANGED_INPUTS | {"THIRD_ID"}
        # Every snapshot that existed before is byte-identical; only v6 was added.
        after = json.loads(_dump(pg, "marketplace_asset_versions"))
        assert json.loads(archive) == [row for row in after if row["version_number"] != 6]

        # An archived listing is not republished.
        pg.psql(f"UPDATE marketplace_assets SET status='archived' WHERE id='{asset_id}';")
        before = _state(pg)
        assert "catalog_asset_archived" in pg.psql(_publish_sql(asset_id, 6, ORIGINAL_INPUTS), check=False).stderr
        assert _state(pg) == before


@requires_pg
def test_only_service_role_may_execute_the_publication_function(monkeypatch):
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    with _postgrest() as (pg, _client):
        signature = "public.publish_catalog_asset_version(uuid, uuid, integer, jsonb, text, text)"
        rows = pg.psql(f"SELECT r || '=' || has_function_privilege(r, '{signature}', 'EXECUTE') "
                       "FROM unnest(ARRAY['anon', 'authenticated', 'service_role']) r;").stdout.split()
        assert rows == ["anon=false", "authenticated=false", "service_role=true"]
        assert pg.value(f"SELECT prosecdef FROM pg_proc WHERE oid = '{signature}'::regprocedure") == "f"
