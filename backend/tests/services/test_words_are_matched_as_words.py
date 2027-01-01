"""Departments, causes and memories follow the words of a question, not letters inside other words."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.contextual_understanding_service import ContextualUnderstandingService
from app.services.domain_intelligence_service import DomainIntelligenceService
from app.services.hybrid_memory_service import HybridMemoryService
from app.services.intelligence_agent_roster import _infer_department
from app.services.word_match import mentions, mentions_any


def test_a_keyword_is_a_word():
    for text, word in (("Three leads arrange capital in the barcode room", w) for w in ("hr", "ads", "arr", "api", "code")):
        assert not mentions(text, word)
    for text, word in (("Our HR team", "hr"), ("the APIs are down", "api"), ("ARR?", "arr"), ("it's running", "run"), ("forecasting", "forecast"),
                       ("FP&A review", "fp&a"), ("CI/CD broke", "ci/cd"), ("month end close", "month end"), ("deals", "deal"), ("redeploy it", "deploy"), ("remarketing", "marketing"), ("coders coded", "code"), ("coding", "code"), ("dealer", "deal")):
        assert mentions(text, word), (text, word)
    assert not mentions("Nobody reads what was posted or slated", "ads") and not mentions("posed or posted", "pos") and not mentions("soccer", "soc") and mentions("our SLAs", "sla") and not mentions("slated", "sla")
    assert not mentions("anything", " ")


@pytest.mark.parametrize(("question", "department"), [
    ("How many leads came in this week?", None),
    ("Arrange the seating for three people", None),
    ("What is the capital of France?", None),
    ("How are our ads doing?", "marketing"),
    ("What's our ARR?", "finance"),
    ("The API has a bug", "engineering"),
    ("Can you redeploy the billing service?", "engineering"),
    ("Who is debugging the login page?", "engineering"),
    ("Is the codebase tested?", "engineering"),
    ("Nobody reads the handbook", None),
    ("Who handles payroll?", "hr"),
])
def test_the_department_of_a_question(question, department):
    assert ContextualUnderstandingService._infer_department([], question) == department


def test_the_same_words_choose_the_domain():
    service = DomainIntelligenceService(SimpleNamespace())
    assert service._classify_by_rules("Arrange three chairs through the capital", {})["department"] is None
    assert service._classify_by_rules("Ask HR about time off", {})["department"] == "hr"


def test_an_agent_that_works_through_things_is_not_in_hr():
    assert _infer_department("Helper", None, "Works through three queues") == "Operations"
    assert _infer_department("Helper", "HR assistant", None) == "HR"


@pytest.mark.asyncio
async def test_deal_amounts_explain_only_questions_about_deals():
    from app.services import correlational_causal_context as causal

    looked = AsyncMock(return_value={"status": "ok", "metric_name": "deal_amount"})
    none = SimpleNamespace(load_admin_outcomes_snapshot=AsyncMock(return_value={}))
    with patch.object(causal.CausalImpactAnalyzer, "predict_structured", looked), patch.object(causal, "get_outcome_attribution_service", return_value=none):
        about_deals = await causal.load_causal_enrichment_context("org", "Why did our deals shrink?", SimpleNamespace())
        about_a_sync = await causal.load_causal_enrichment_context("org", "Why did the Salesforce sync fail?", SimpleNamespace())
        nobody = await causal.load_causal_enrichment_context("org", "Why is nobody dealing with these tickets?", SimpleNamespace())
        about_tickets = await causal.load_causal_enrichment_context("org", "Why did support tickets go up?", SimpleNamespace())
    assert about_deals["metric_name"] == "deal_amount"
    assert about_tickets["status"] == "correlational_insufficient_data" and "metric_name" not in about_tickets
    assert "metric_name" not in about_a_sync and "metric_name" not in nobody
    assert looked.await_count == 1


@pytest.mark.asyncio
async def test_memory_is_recalled_by_what_was_asked():
    """The first few rows used to come back, whatever they said."""
    rows = [{"id": str(n), "content": f"Meeting note {n} about the office plants"} for n in range(40)]
    rows[33]["content"] = "Renewals above 50,000 need the finance director"
    rows[35]["content"] = "Who approves renewals changed last year"
    query = MagicMock()
    for step in ("select", "eq", "or_", "order", "limit"):
        getattr(query, step).return_value = query
    query.execute.return_value = SimpleNamespace(data=rows)
    service = HybridMemoryService(SimpleNamespace(memory_source_lineage_enabled=False))
    found = await service._query_agent_memories("org", None, "Who approves renewals above 50,000?", 5, SimpleNamespace(table=lambda _name: query))
    assert {row["id"] for row in found[:2]} == {"33", "35"} and len(found) == 5
    query.order.assert_called_once_with("updated_at", desc=True)
    assert [row["id"] for row in found[2:]] == ["0", "1", "2"]  # In the order read where they say nothing.


@pytest.mark.parametrize(("question", "about_deals"), [
    ("Why did the deal with Acme fall through?", True), ("Why are our deals with Acme smaller?", True),
    ("Who will deal with the outage?", False), ("Why is nobody dealing with these tickets?", False),
])
def test_a_deal_with_someone_is_not_dealing_with_something(question, about_deals):
    from app.services.correlational_causal_context import _ABOUT_DEALS, _NOT_DEALS

    assert mentions_any(_NOT_DEALS.sub("", question.lower()), _ABOUT_DEALS) is about_deals
