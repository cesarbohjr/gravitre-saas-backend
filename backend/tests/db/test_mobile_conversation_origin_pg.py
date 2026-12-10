from types import SimpleNamespace
from unittest.mock import MagicMock

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row

from app.routers import conversations as route
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg


@requires_pg
def test_conversation_origin_upgrade_and_admission(monkeypatch):
    ddl = """CREATE TABLE conversations (
        id serial PRIMARY KEY, org_id text NOT NULL, user_id text NOT NULL,
        title text, preview text, message_count int, created_at timestamptz, updated_at timestamptz
    )"""
    original = (MIGRATIONS / "20261026200000_conversation_surface.sql").read_text()
    upgrade = (MIGRATIONS / "20261210000000_mobile_conversation_surface.sql").read_text()
    with pg_cluster(ddl, original) as pg, psycopg.connect(
        host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True,
        row_factory=dict_row,
    ) as db:
        def insert(row):
            cols = list(row)
            query = sql.SQL("INSERT INTO conversations ({}) VALUES ({}) RETURNING *").format(
                sql.SQL(",").join(map(sql.Identifier, cols)),
                sql.SQL(",").join(sql.Placeholder() for _ in cols),
            )
            result = db.execute(query, list(row.values())).fetchone()
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=[result]))

        table = MagicMock()
        table.insert.side_effect = insert
        storage = MagicMock()
        storage.table.return_value = table
        monkeypatch.setattr(route, "shared_service_client", lambda *_: storage)
        monkeypatch.setattr(route, "_find_duplicate_conversation", lambda *a, **kw: None)
        guard = MagicMock()
        monkeypatch.setattr(route, "assert_conversation_create_allowed", guard)
        app = FastAPI()
        app.include_router(route.router)
        app.dependency_overrides[route.get_settings] = lambda: object()
        with TestClient(app) as http:
            def create(**fields):
                return http.post("/api/conversations", json=fields)

            assert create(surface="mobile").status_code in (401, 403)
            app.dependency_overrides[route.get_current_user] = lambda: {"user_id": "actor"}
            app.dependency_overrides[route.get_org_context] = lambda: None
            assert create(surface="mobile").status_code == 403
            app.dependency_overrides[route.get_org_context] = lambda: "workspace"
            assert create().status_code == 201
            with pytest.raises(psycopg.errors.CheckViolation) as rejected:
                create(surface="mobile")
            assert rejected.value.diag.constraint_name == "conversations_surface_check"
            db.execute(upgrade)
            assert db.execute("SELECT surface FROM conversations").fetchall() == [{"surface": None}]
            for origin in (None, "web", "desktop", "extension", "voice", "mobile"):
                fields = {} if origin is None else {"surface": origin}
                response = create(**fields)
                assert response.status_code == 201
                assert response.json()["surface"] == origin
                row = table.insert.call_args.args[0]
                assert row["org_id"] == "workspace" and row["user_id"] == "actor"
                assert set(row) == {"org_id", "user_id", "title", "preview", "message_count",
                                    "created_at", "updated_at"} | set(fields)
                guard.assert_called_with("workspace", actor_id="actor", actor_email=None)
            assert create(surface="unknown").status_code == 422
            with pytest.raises(psycopg.errors.CheckViolation):
                insert({"org_id": "workspace", "user_id": "actor", "surface": "unknown"})
