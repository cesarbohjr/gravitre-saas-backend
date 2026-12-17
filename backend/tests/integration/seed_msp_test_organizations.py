"""Seed disposable MSP database fixtures. Refuses non-local database targets."""
import sys
import uuid

import psycopg

from msp_local_config import local_database_url

LABELS = ("customer-a", "customer-b")


def seed(dsn):
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            # The full migration ledger can add slug to an existing table
            # without its legacy miniature schema's unique index. Serialize
            # this disposable seed, and validate uniqueness explicitly rather
            # than requiring an application schema change for a test fixture.
            cur.execute("LOCK TABLE public.organizations IN SHARE ROW EXCLUSIVE MODE")
            for label in LABELS:
                slug = "msp-isolation-ci-" + label
                cur.execute("SELECT id, status FROM public.organizations WHERE slug=%s", (slug,))
                rows = cur.fetchall()
                if not rows:
                    cur.execute(
                        "INSERT INTO public.organizations (id, name, slug, status) VALUES (%s, %s, %s, 'active')",
                        (uuid.uuid4(), "MSP isolated fixture " + label, slug),
                    )
                elif len(rows) != 1 or rows[0][1] != "active":
                    raise RuntimeError("Ambiguous or inactive disposable customer fixture")
            cur.execute(
                "SELECT id, slug FROM public.organizations WHERE slug IN (%s, %s) ORDER BY slug",
                ("msp-isolation-ci-customer-a", "msp-isolation-ci-customer-b"),
            )
            rows = cur.fetchall()
            if len(rows) != 2 or len({r[0] for r in rows}) != 2 or [r[1] for r in rows] != [
                "msp-isolation-ci-customer-a", "msp-isolation-ci-customer-b"
            ]:
                raise RuntimeError("Failed to seed two distinct disposable customer organizations")


if __name__ == "__main__":
    try:
        seed(local_database_url())
    except psycopg.Error as exc:
        # No DSN, auth values, SQL arguments, or database message in CI.
        state = exc.sqlstate
        print("MSP seed failure: sqlstate " + (state if isinstance(state, str) and len(state) == 5
              and state.isascii() and state.isalnum() else "UNKNOWN"), file=sys.stderr)
        sys.exit(1)
    except (ValueError, KeyError, OSError):
        print("MSP seed failure: invalid-disposable-config", file=sys.stderr)
        sys.exit(1)
    except RuntimeError:
        print("MSP seed failure: ambiguous-fixture", file=sys.stderr)
        sys.exit(1)
    print("Seeded two disposable customer organizations for MSP database tests.")
