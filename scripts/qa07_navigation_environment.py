"""Validate dedicated navigation credentials before exporting or seeding anything."""
from __future__ import annotations

import os
from pathlib import Path

from billing_acceptance_safety import ACCEPTANCE_URL


def navigation_environment(env):
    keys = ("URL", "ANON_KEY", "SERVICE_ROLE_KEY", "JWT_SECRET")
    required = ["E2E_SUPABASE_" + key for key in keys] + ["E2E_SUPABASE_ALLOWED_URL"]
    missing = [key for key in required if not env.get(key, "").strip()]
    if missing:
        raise ValueError("Navigation NOT RUN: missing configuration names: " + ", ".join(missing))
    if any("\n" in env[key] or "\r" in env[key] for key in required):
        raise ValueError("Navigation blocked: multiline configuration (values redacted)")
    if any(env[key] != ACCEPTANCE_URL for key in ("E2E_SUPABASE_URL", "E2E_SUPABASE_ALLOWED_URL")):
        raise ValueError("Navigation blocked: dedicated acceptance target required (values redacted)")
    return {
        **{"SUPABASE_" + key: env["E2E_SUPABASE_" + key] for key in keys},
        "NEXT_PUBLIC_SUPABASE_URL": env["E2E_SUPABASE_URL"],
        "NEXT_PUBLIC_SUPABASE_ANON_KEY": env["E2E_SUPABASE_ANON_KEY"],
        "E2E_APP_NAV": "1",
        "E2E_SKIP_FIXTURE_SEED": "0",
    }


def main():
    try:
        values = navigation_environment(os.environ)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    with Path(os.environ["GITHUB_ENV"]).open("a") as output:
        for key, value in values.items():
            output.write(f"{key}={value}\n")
    print("Dedicated navigation configuration validated; browser acceptance has not run yet")


if __name__ == "__main__":
    main()
