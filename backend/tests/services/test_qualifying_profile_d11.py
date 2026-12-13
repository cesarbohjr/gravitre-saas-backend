"""D11: the governed-write recovery path is opt-in per deployment, proven on the qualifying profile.

The qualifying profile is three settings a deployment sets in its own environment.
The global defaults stay off; this file pins both facts, and that the prepared
Objective path refuses to run without the durable handoff. The end-to-end proofs on
real Postgres that use exactly this profile are listed in PROFILE_PROOFS and run in
the tests/db suite.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings

QUALIFYING_PROFILE = {
    "WRITE_AUTHORITY_MODE": "enforce",
    "WRITE_INVOKE_IDEMPOTENCY_ENABLED": "true",
    "NEXUS_DURABLE_CORE_HANDOFF_ENABLED": "true",
}
PROFILE_MIGRATIONS = (
    "20261016032018_write_invoke_idempotency.sql",
    "20261016032029_write_invoke_idempotency_grants.sql",
    "20261102095000_autonomous_atomic_write_claim.sql",
    "20261128150000_run_write_dispatch_commit.sql",
    "20261210005000_stage_observed_core_handoff.sql",
)
PROFILE_PROOFS = (
    "tests/db/test_step_claim_restart_pg.py",
    "tests/db/test_receipt_finalization_restart_pg.py",
    "tests/db/test_objective_freshservice_receipt_pg.py",
    "tests/db/test_autonomous_full_dispatcher_pg.py",
)
BACKEND = Path(__file__).resolve().parents[2]


def _settings(**extra):
    return Settings(_env_file=None, app_env="dev", supabase_url="https://fixture.invalid",
                    supabase_anon_key="anon-fixture", supabase_jwt_secret="jwt-fixture", **extra)


@pytest.fixture
def clean_env(monkeypatch):
    for name in QUALIFYING_PROFILE:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    return monkeypatch


def test_global_defaults_stay_off(clean_env):
    settings = _settings()
    assert settings.write_invoke_idempotency_enabled is False
    assert settings.nexus_durable_core_handoff_enabled is False


def test_the_qualifying_profile_is_three_environment_settings(clean_env):
    for name, value in QUALIFYING_PROFILE.items():
        clean_env.setenv(name, value)
    settings = _settings()
    assert settings.write_authority_mode == "enforce"
    assert settings.write_invoke_idempotency_enabled is True
    assert settings.nexus_durable_core_handoff_enabled is True


def test_profile_migrations_and_proofs_are_in_the_repo():
    migrations = BACKEND.parent / "supabase" / "migrations"
    for name in PROFILE_MIGRATIONS:
        assert (migrations / name).is_file(), name
    for proof in PROFILE_PROOFS:
        source = (BACKEND / proof).read_text()
        # Each proof runs with the profile's flags on, not the defaults.
        assert "nexus_durable_core_handoff_enabled" in source and "write_invoke_idempotency_enabled=True" in source, proof


def test_a_prepared_objective_write_refuses_without_the_durable_handoff():
    """The profile is required, not optional, for a prepared write: no flag, no dispatch."""
    import inspect

    from app.services import tool_service

    source = inspect.getsource(tool_service.invoke_tool)
    guard = source.index("if prepared_lineage_required and (")
    block = source[guard:source.index("run_dispatch_committed = False", guard)]
    assert 'getattr(ctx.settings, "nexus_durable_core_handoff_enabled", False) is not True' in block
    assert 'code="prepared_lineage_required"' in block
