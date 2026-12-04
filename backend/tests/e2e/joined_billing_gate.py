"""Disposable SQL backing for the actual signed HTTP billing middleware."""
from types import SimpleNamespace

import psycopg
from psycopg.rows import dict_row


# The queried columns, filters, and order are part of the middleware contract.
QUERIES = {
    "organization_members": (
        "org_id, created_at", "user_id", "created_at",
        "SELECT org_id::text, created_at FROM qa_billing_members "
        "WHERE user_id=%s ORDER BY created_at LIMIT %s",
    ),
    "org_billing": (
        "*", "org_id", None,
        "SELECT plan_code, billing_status FROM qa_billing_state WHERE org_id=%s LIMIT %s",
    ),
    "organizations": (
        "settings", "id", None,
        "SELECT '{}'::jsonb AS settings FROM public.organizations WHERE id=%s LIMIT %s",
    ),
}


class ScopedBillingClient:
    def __init__(self, pg, actor, org):
        self.pg = pg
        self.actor = actor
        self.org = org
        self.reads = []
        with self.connect() as conn:
            conn.execute(
                "CREATE TABLE qa_billing_members (user_id uuid, org_id uuid, "
                "created_at timestamptz DEFAULT now())"
            )
            conn.execute(
                "CREATE TABLE qa_billing_state (org_id uuid PRIMARY KEY, "
                "plan_code text, billing_status text)"
            )
            conn.execute("INSERT INTO qa_billing_members (user_id,org_id) VALUES (%s,%s)", (actor, org))
            conn.execute("INSERT INTO qa_billing_state VALUES (%s,'node','active')", (org,))

    def connect(self):
        return psycopg.connect(
            host=self.pg.host, port=self.pg.port, dbname="postgres",
            user="postgres", row_factory=dict_row,
        )

    def set_billing_status(self, status):
        with self.connect() as conn:
            conn.execute("UPDATE qa_billing_state SET billing_status=%s WHERE org_id=%s", (status, self.org))

    def table(self, name):
        columns, key, ordering, sql = QUERIES[name]
        self.reads.append(name)
        filt = None
        limit = None
        observed_order = None
        selected = None
        outer = self

        class Query:
            def select(self, value):
                nonlocal selected
                selected = value
                return self

            def eq(self, name, value):
                nonlocal filt
                assert filt is None and name == key
                filt = value
                return self

            def limit(self, value):
                nonlocal limit
                assert value == (100 if ordering else 1)
                limit = value
                return self

            def order(self, value):
                nonlocal observed_order
                observed_order = value
                return self

            def execute(self):
                assert selected == columns and observed_order == ordering and limit
                assert filt == (outer.actor if name == "organization_members" else outer.org)
                with outer.connect() as conn:
                    rows = conn.execute(sql, (filt, limit)).fetchall()
                return SimpleNamespace(data=rows)

        return Query()
