"""Review-draft generation calls a model only when the owner has switched it on."""
import asyncio
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.operators.generative_agent_coordinator import GenerativeAgentCoordinator
from app.services import model_router


def _run(settings, monkeypatch, *, response=None, error=None):
    calls: list[dict] = []

    class Router:
        def __init__(self, router_settings):
            assert router_settings is settings

        async def complete(self, task_type, prompt, **kwargs):
            calls.append({"task_type": task_type, "prompt": prompt, **kwargs})
            if error:
                raise error
            return response

    monkeypatch.setattr(model_router, "ModelRouter", Router)
    result = asyncio.run(GenerativeAgentCoordinator(settings).execute_generative_task(
        "org-1", "create_plan", {"goal": "Summarize pipeline health"}, department="sales"))
    return result, calls


def test_the_switch_is_off_by_default():
    assert Settings.model_fields["generative_review_draft_model_enabled"].default is False


@pytest.mark.parametrize("settings", [SimpleNamespace(), SimpleNamespace(generative_review_draft_model_enabled=False),
                                      SimpleNamespace(generative_review_draft_model_enabled="true")])
def test_off_returns_the_outline_and_makes_no_model_call(settings, monkeypatch):
    result, calls = _run(settings, monkeypatch, response=SimpleNamespace(content="a model draft"))

    assert calls == []
    assert result["draft"] == "Review-ready create plan outline for: Summarize pipeline health"
    assert result["status"] == "ok" and result["requiresHumanReview"] is True and result["approval_required"] is True


def test_on_calls_the_model_for_this_organization_and_returns_its_draft(monkeypatch):
    settings = SimpleNamespace(generative_review_draft_model_enabled=True)
    result, calls = _run(settings, monkeypatch, response=SimpleNamespace(content="  a model draft  "))

    assert [(call["task_type"], call["org_id"]) for call in calls] == [
        (model_router.TaskType.CONTENT_GENERATION, "org-1")]
    assert "Summarize pipeline health" in calls[0]["prompt"]
    assert result["draft"] == "a model draft"
    assert result["requiresHumanReview"] is True


def test_on_and_the_model_fails_falls_back_to_the_outline_without_raising(monkeypatch):
    settings = SimpleNamespace(generative_review_draft_model_enabled=True)
    result, calls = _run(settings, monkeypatch, error=RuntimeError("provider down"))

    assert len(calls) == 1
    assert result["draft"] == "Review-ready create plan outline for: Summarize pipeline health"
