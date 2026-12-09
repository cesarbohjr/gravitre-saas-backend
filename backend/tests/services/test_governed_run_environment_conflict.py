from postgrest.exceptions import APIError

from app.core.errors import governed_run_environment_conflict


def _error(code, details):
    return APIError({"code": code, "details": details,
                     "message": "internal data must not be returned", "hint": None})


def test_exact_environment_failure_maps_to_safe_workspace_conflict():
    mapped = governed_run_environment_conflict(
        _error("23514", "GRAVITRE_GOVERNED_RUN_ENVIRONMENT_UNAVAILABLE")
    )
    assert mapped is not None and mapped.status_code == 409
    assert mapped.detail["code"] == "GOVERNED_RUN_ENVIRONMENT_UNAVAILABLE"
    assert "selected environment" in mapped.detail["error"]
    assert "internal data" not in mapped.detail["error"]


def test_unrelated_integrity_and_transport_failures_are_not_swallowed():
    assert governed_run_environment_conflict(_error("23514", "other constraint")) is None
    assert governed_run_environment_conflict(_error("42501", "GRAVITRE_GOVERNED_RUN_ENVIRONMENT_UNAVAILABLE")) is None
    assert governed_run_environment_conflict(RuntimeError("database unavailable")) is None


def test_canonical_http_response_keeps_machine_readable_reason():
    import asyncio
    import json

    from app.core.errors import http_exception_handler

    mapped = governed_run_environment_conflict(
        _error("23514", "GRAVITRE_GOVERNED_RUN_ENVIRONMENT_UNAVAILABLE")
    )
    assert mapped is not None
    response = asyncio.run(http_exception_handler(None, mapped))
    body = json.loads(response.body)
    assert response.status_code == 409
    assert body["details"]["reason"] == "GOVERNED_RUN_ENVIRONMENT_UNAVAILABLE"
    assert "internal data" not in body["error"]
