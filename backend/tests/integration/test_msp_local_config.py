"""Fail-closed target selection tests; no network calls."""
import json

import pytest

from msp_local_config import local_database_url, local_stack_config

LOCAL = {
    "DB_URL": "postgresql://postgres:disposable@127.0.0.1:54322/postgres",
    "API_URL": "http://127.0.0.1:54321",
    "ANON_KEY": "disposable-anon",
}


def registered(monkeypatch, tmp_path, **overrides):
    config = tmp_path / "local.json"
    config.write_text(json.dumps({**LOCAL, **overrides}))
    monkeypatch.setenv("MSP_LOCAL_CONFIG", str(config))
    # Registration must never fall back to a different environment or CLI.
    monkeypatch.setenv("MSP_TEST_PROJECT_DIR", "/not-the-registered-stack")
    monkeypatch.setenv("MSP_TEST_DATABASE_URL", "postgresql://remote.example/postgres")


def test_registered_config_is_the_single_local_authority(monkeypatch, tmp_path):
    registered(monkeypatch, tmp_path)
    assert local_database_url() == LOCAL["DB_URL"]
    assert local_stack_config() == LOCAL


@pytest.mark.parametrize("dsn", [
    "postgresql://remote.example:54322/postgres",
    "postgresql://127.0.0.1:5432/postgres",
    "postgresql://127.0.0.1:54322/production",
    "postgresql://127.0.0.1:54322/postgres?host=remote.example",
    "postgresql://127.0.0.1:54322/postgres?service=production",
])
def test_reject_non_disposable_database(monkeypatch, tmp_path, dsn):
    registered(monkeypatch, tmp_path, DB_URL=dsn)
    with pytest.raises(ValueError):
        local_database_url()
    with pytest.raises(ValueError):
        local_stack_config()


@pytest.mark.parametrize("base", [
    "https://remote.example",
    "http://127.0.0.1:54321@remote.example",
    "http://127.0.0.1:54321/other",
])
def test_reject_non_disposable_api(monkeypatch, tmp_path, base):
    registered(monkeypatch, tmp_path, API_URL=base)
    with pytest.raises(ValueError):
        local_stack_config()


def test_reject_relative_config(monkeypatch):
    monkeypatch.setenv("MSP_LOCAL_CONFIG", "local.json")
    with pytest.raises(ValueError):
        local_stack_config()
