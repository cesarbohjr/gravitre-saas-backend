"""Module-scoped bench fixture body shared by the dialogue/boundary tests.

``harness`` sets its provider-free env defaults once, at first import. A test
module that restores the environment afterwards would leave later bench
modules without them, so this re-applies the same defaults for the duration of
one module and restores the previous environment and Settings cache after.
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

BENCH_ENV = {
    "APP_ENV": "dev",
    "SUPABASE_URL": "https://test.supabase.co",
    "SUPABASE_ANON_KEY": "anon-test",
    "SUPABASE_SERVICE_ROLE_KEY": "service-role-test",
    "SUPABASE_JWT_SECRET": "jwt-secret-test",
    "OPENAI_API_KEY": "sk-test-openai",
    "AI_MODERATION_ENABLED": "false",
    "GRAVITRE_DROP_BACKGROUND_TASKS": "1",
}


def bench_module() -> Iterator[dict[str, Any]]:
    saved_env = {key: os.environ.get(key) for key in BENCH_ENV}
    for key, value in BENCH_ENV.items():
        if not os.environ.get(key):
            os.environ[key] = value
    from app.config import get_settings

    get_settings.cache_clear()
    from tests.e2e.voice_scenarios import harness, scenarios

    try:
        yield {"harness": harness, "scenarios": scenarios, "settings": harness.build_settings()}
    finally:
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
