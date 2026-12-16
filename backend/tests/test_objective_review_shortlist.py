import unittest
from types import SimpleNamespace
from uuid import uuid4

from app.services.objective_review_shortlist import build_review_shortlist


class TestShortlist(unittest.TestCase):
    def setUp(self):
        self.rev = str(uuid4())
        self.target = SimpleNamespace(objective_id="goal", org_id="org", environment_id="env",
                                      plan_revision=self.rev, action_key="hubspot.deals.create")
        self.writes = {
            "create": [{"capability": "crm.deal.create", "approval": "always"}],
            "adjust": [{"capability": "crm.deal.update", "approval": "always"}],
        }
        self.rows = [
            self.row("create", "crm.deal.create", "hs.create_deal"),
            self.row("adjust", "crm.deal.update", "hubspot.deals.update"),
        ]
        self.saved = dict(id="goal", org_id="org", success_metrics={"contract": {"environmentId": "env"}},
                          plan=dict(id=self.rev, estimated_impact={"environmentId": "env"}, proposed_steps=self.rows))
        self.runnable = {"create", "adjust"}

    @staticmethod
    def row(key, capability, action):
        return dict(playKey=key, status="ready", capabilityActions={capability: action},
                    approvals=[{"capability": capability, "approval": "always"},
                               {"capability": "approve-" + key, "approval": "always"}])

    def grade(self):
        return build_review_shortlist(
            target=self.target, saved_goal=self.saved, selected_play="create", runnable_keys=self.runnable,
            play_writes=self.writes.get, option_type=SimpleNamespace,
            canonical_action=lambda key: {"hs.create_deal": "hubspot.deals.create",
                                          "hubspot.deals.update": "hubspot.deals.update"}.get(key),
            is_governed_write=lambda key: key.startswith("hubspot."),
        )

    def test_manifest_approval_nodes_are_not_additional_writes(self):
        options, picked = self.grade()
        self.assertEqual(len(options), 2)
        self.assertEqual(picked.action_key, self.target.action_key)
        self.assertEqual(picked.recommendation_id, self.grade()[1].recommendation_id)

    def test_second_policy_write_is_still_ambiguous(self):
        self.writes["create"].append({"capability": "crm.contact.update", "approval": "policy"})
        self.assertIsNone(self.grade())

    def test_no_padding_when_only_one_real_option_exists(self):
        self.runnable.remove("adjust")
        self.assertIsNone(self.grade())

    def test_missing_capability_binding_is_not_an_approval_node(self):
        self.rows[0]["capabilityActions"].clear()
        self.assertIsNone(self.grade())

    def test_wrong_concrete_action_does_not_match(self):
        self.target.action_key = "hubspot.deals.delete"
        self.assertIsNone(self.grade())

    def test_wrong_scope_and_revision_fail_closed(self):
        for field, bad in (("org_id", "other"), ("environment_id", "other"), ("plan_revision", str(uuid4()))):
            good = getattr(self.target, field)
            setattr(self.target, field, bad)
            self.assertIsNone(self.grade())
            setattr(self.target, field, good)

    def test_duplicate_play_or_duplicate_declared_approval_fails_closed(self):
        self.rows[0]["approvals"].append(self.rows[0]["approvals"][0])
        self.assertIsNone(self.grade())
        self.rows[0]["approvals"].pop()
        self.rows.append(self.rows[0])
        self.assertIsNone(self.grade())
