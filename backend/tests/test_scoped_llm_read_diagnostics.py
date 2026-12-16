import unittest
from types import SimpleNamespace

from app.services.nexus_scoped_llm_reader import LLMReadScope, read_scoped_llm_choice
from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_PREFERENCE, MIN_SAMPLES_FOR_UCB


class TestScopedReadDiagnostics(unittest.IsolatedAsyncioTestCase):
    async def check(self, *, expected_state, rows=None, error=None, expected_choice="llm:standard"):
        calls = []

        def rpc(name, kwargs):
            calls.append((name, kwargs))
            if error:
                raise error
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=rows))

        with self.assertLogs("app.services.nexus_scoped_llm_reader", level="DEBUG") as logs:
            result = await read_scoped_llm_choice(
                SimpleNamespace(rpc=rpc), LLMReadScope("env-private", "staging", "v1"),
                org_id="org-private", segment_key="segment-private", default_key="llm:standard",
            )
        self.assertEqual(result, expected_choice)
        self.assertEqual(calls, [("read_nexus_scoped_llm_state", {
            "p_org_id": "org-private", "p_environment_id": "env-private", "p_environment": "staging",
            "p_consumer": "model-selector", "p_policy_version": "v1", "p_segment_key": "segment-private",
        })])
        self.assertIn("evidence_state=" + expected_state, "\n".join(logs.output))
        self.assertNotIn("private", "\n".join(logs.output))

    @staticmethod
    def sample(tier, wins, losses):
        return {"strategy_key": tier, "wins": wins, "losses": losses, "weight": 1}

    async def test_empty_is_healthy_and_default(self):
        await self.check(expected_state="empty", rows=[])

    async def test_invalid_payload_does_not_activate(self):
        await self.check(expected_state="invalid", rows=[{"unexpected": "private"}])

    async def test_alternative_without_enough_samples_keeps_default(self):
        await self.check(expected_state="insufficient", rows=[
            self.sample("llm:standard", MIN_SAMPLES_FOR_UCB, 0), self.sample("llm:fast", 1, 0),
        ])

    async def test_sufficient_exact_evidence_still_selects_best(self):
        n = MIN_SAMPLES_FOR_PREFERENCE + MIN_SAMPLES_FOR_UCB
        await self.check(expected_state="comparable", rows=[
            self.sample("llm:standard", 0, n), self.sample("llm:fast", n, 0),
        ], expected_choice="llm:fast")

    async def test_absent_function_and_transport_failure_are_distinct(self):
        absent = RuntimeError("private")
        absent.code = "PGRST202"
        await self.check(expected_state="schema_unavailable", error=absent)
        await self.check(expected_state="read_unavailable", error=TimeoutError("private"))
