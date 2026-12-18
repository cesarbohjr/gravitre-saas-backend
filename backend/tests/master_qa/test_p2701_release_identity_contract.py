"""P27-01: bounded release source identity and rollback configuration checks.

These are offline configuration regressions, NOT deployed release certification.
A live gate must separately compare actual web/API/worker revisions, environment,
routing, tenant isolation and rehearsed rollback to the signed release manifest.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
RAILWAY_CONFIG = ROOT / "railway.json"
PUBLIC_URLS = ROOT / "apps/web/lib/public-urls.ts"


def _validate_release_identity(release: dict) -> None:
    """Fail closed on absent or mismatched deployed source identities."""
    expected = release.get("expected_sha")
    environment = release.get("environment")
    services = release.get("services")
    if not isinstance(expected, str) or len(expected) != 40 or any(c not in "0123456789abcdef" for c in expected):
        raise ValueError("Release identity requires an exact 40-character lowercase commit SHA")
    if not isinstance(environment, str) or not environment.strip():
        raise ValueError("Release environment must be explicit")
    if not isinstance(services, dict) or not {"web", "api", "worker"} <= services.keys():
        raise ValueError("Web, API and worker must all have independently observed identities")
    for name in ("web", "api", "worker"):
        service = services[name]
        if not isinstance(service, dict) or service.get("observed_sha") != expected:
            raise ValueError(f"{name} observed SHA differs from approved release")
        if service.get("environment") != release.get("environment"):
            raise ValueError(f"{name} environment differs from approved release")
        if service.get("observed") is not True:
            raise ValueError(f"{name} lacks independent deployed identity observation")
    rollback = release.get("rollback")
    if not isinstance(rollback, dict) or rollback.get("rehearsed") is not True:
        raise ValueError("Rollback rehearsal evidence is mandatory")
    previous = rollback.get("previous_sha")
    if (not isinstance(previous, str) or previous == expected or len(previous) != 40
            or any(c not in "0123456789abcdef" for c in previous)):
        raise ValueError("Rollback must identify a distinct previous release")


@pytest.fixture
def release():
    sha = "a" * 40
    return {
        "expected_sha": sha, "environment": "synthetic",
        "services": {name: {"observed_sha": sha, "environment": "synthetic", "observed": True}
                     for name in ("web", "api", "worker")},
        "rollback": {"previous_sha": "b" * 40, "rehearsed": True},
    }


def test_valid_synthetic_release_identity(release):
    _validate_release_identity(release)


@pytest.mark.parametrize("name", ["web", "api", "worker"])
def test_rejects_missing_or_mismatched_service_identity(release, name):
    release["services"][name]["observed_sha"] = "c" * 40
    with pytest.raises(ValueError, match=name):
        _validate_release_identity(release)
    del release["services"][name]
    with pytest.raises(ValueError, match="Web, API and worker"):
        _validate_release_identity(release)


@pytest.mark.parametrize("name", ["web", "api", "worker"])
def test_rejects_unobserved_or_cross_environment_service(release, name):
    release["services"][name]["observed"] = False
    with pytest.raises(ValueError, match=name):
        _validate_release_identity(release)
    release["services"][name]["observed"] = True
    release["services"][name]["environment"] = "production"
    with pytest.raises(ValueError, match=name):
        _validate_release_identity(release)


def test_rejects_missing_rollback_or_invalid_source_sha(release):
    release["rollback"]["rehearsed"] = False
    with pytest.raises(ValueError, match="Rollback"):
        _validate_release_identity(release)
    release["rollback"]["rehearsed"] = True
    release["expected_sha"] = "short"
    with pytest.raises(ValueError, match="exact 40"):
        _validate_release_identity(release)


def test_existing_railway_source_config_has_health_and_restart_policy():
    config = json.loads(RAILWAY_CONFIG.read_text())
    assert config["build"]["dockerfilePath"] == "backend/Dockerfile"
    assert config["deploy"]["healthcheckPath"] == "/health"
    assert config["deploy"]["restartPolicyType"] == "on_failure"
    assert config["deploy"]["restartPolicyMaxRetries"] > 0


def test_public_url_contract_is_explicit_and_no_localhost_production_default():
    source = PUBLIC_URLS.read_text()
    assert 'PRODUCTION_APP_URL = "https://gravitre.app"' in source
    assert 'PRODUCTION_API_URL = "https://api.gravitre.app"' in source
    assert '"https://gravitre-saas-backend-production.up.railway.app"' in source


@pytest.mark.parametrize("previous", ["short", "", "g" * 40, "a" * 40, None])
def test_rejects_non_exact_or_same_rollback_identity(release, previous):
    release["rollback"]["previous_sha"] = previous
    with pytest.raises(ValueError, match="Rollback"):
        _validate_release_identity(release)


def test_rejects_unspecified_environment(release):
    del release["environment"]
    for service in release["services"].values():
        del service["environment"]
    with pytest.raises(ValueError, match="environment must be explicit"):
        _validate_release_identity(release)
