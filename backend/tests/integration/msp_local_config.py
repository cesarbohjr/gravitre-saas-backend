"""Shared disposable-only configuration for MSP SQL, REST and Auth tests."""
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import urlsplit


def local_stack_requested():
    return bool(os.environ.get("MSP_LOCAL_CONFIG") or os.environ.get("MSP_TEST_PROJECT_DIR"))


def local_database_requested():
    return bool(os.environ.get("MSP_LOCAL_CONFIG") or os.environ.get("MSP_TEST_DATABASE_URL"))


def _validate_dsn(dsn):
    url = urlsplit(dsn)
    # Do not accept libpq parameters which can select a different host/service.
    if (url.scheme not in ("postgresql", "postgres")
            or (url.hostname, url.port, url.path) != ("127.0.0.1", 54322, "/postgres")
            or url.query or url.fragment):
        raise ValueError("MSP tests require disposable PostgreSQL at 127.0.0.1:54322/postgres")
    return dsn


def _registered_config():
    path = Path(os.environ["MSP_LOCAL_CONFIG"])
    if not path.is_absolute():
        raise ValueError("MSP_LOCAL_CONFIG must be an absolute disposable config path")
    config = json.loads(path.read_text())
    if not isinstance(config, dict):
        raise ValueError("Invalid disposable config")
    return config


def local_database_url():
    if os.environ.get("MSP_LOCAL_CONFIG"):
        return _validate_dsn(_registered_config()["DB_URL"])
    return _validate_dsn(os.environ.get("MSP_TEST_DATABASE_URL", ""))


def local_stack_config():
    if os.environ.get("MSP_LOCAL_CONFIG"):
        values = _registered_config()
        _validate_dsn(values["DB_URL"])
    else:
        # Retain the explicit historical local-project invocation; registered CI
        # supplies its own config and never needs Docker access from test code.
        directory = os.environ.get("MSP_TEST_PROJECT_DIR", "")
        if not directory.startswith("/"):
            raise ValueError("Disposable MSP_TEST_PROJECT_DIR is required")
        output = subprocess.run(
            ["supabase", "status", "-o", "env"], cwd=directory,
            capture_output=True, text=True, check=True,
        ).stdout
        values = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
        values = {k.strip(): v.strip().strip('"') for k, v in values.items()}
    if values.get("API_URL") != "http://127.0.0.1:54321" or not values.get("ANON_KEY"):
        raise ValueError("MSP tests require disposable local Supabase API and anon key")
    return values
