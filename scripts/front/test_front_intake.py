"""Offline fixture tests for the Front intake's authorization and state pinning. `gh` is replaced; no network and
no live issue input.

  python3 -m unittest scripts/front/test_front_intake.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import front_intake as fi  # noqa: E402

FRONT = {"login": "front-bot", "id": 1001}
LEAD = {"login": "lead", "id": 2002}
STATE_ID = 50
POLICY = {
    "authorized_senders": [{"id": LEAD["id"], "login": LEAD["login"]}],
    "state_record": {"comment_id": STATE_ID, "owner_id": FRONT["id"]},
}


def comment(cid, user, body, updated="2026-12-11T06:00:00Z"):
    return {"id": cid, "user": dict(user), "body": body, "html_url": f"https://example.test/c/{cid}",
            "created_at": updated, "updated_at": updated}


def state_comment(cid, user, state):
    return comment(cid, user, f"{fi.STATE_MARKER}\n```json\n{json.dumps(state)}\n```")


def own_state(state=None):
    return state_comment(STATE_ID, FRONT, state or {"acked": {}, "last_seen_comment_id": 0})


class FakeGh:
    def __init__(self, comments, permissions, me=FRONT):
        self.comments, self.permissions, self.me, self.calls = comments, permissions, me, []

    def __call__(self, path, *rest):
        self.calls.append(path)
        if path == "user":
            return dict(self.me)
        if "/collaborators/" in path:
            login = path.split("/collaborators/")[1].split("/")[0]
            perm = self.permissions.get(login)
            if perm is None:
                raise subprocess.CalledProcessError(1, ["gh"], "Not Found")
            return {"permission": perm, "role_name": perm}
        if "/comments?" in path:
            return self.comments
        if path.endswith("/commits/development"):
            return {"sha": "abc"}
        if "/actions/runs" in path:
            return {"workflow_runs": []}
        if "/contents/" in path:
            return {"sha": "plan"}
        raise AssertionError(path)


class Base(unittest.TestCase):
    policy = POLICY

    def setUp(self):
        self.orig = (fi.gh, fi.gh_write, getattr(fi, "POLICY", None))
        self.writes = []
        fi.gh_write = lambda args, payload: self.writes.append((args, json.loads(payload))) or {"html_url": "ok"}
        fi.POLICY = self.policy
        fi._permission_cache.clear()

    def tearDown(self):
        fi.gh, fi.gh_write, fi.POLICY = self.orig

    def scan(self, comments, permissions, me=FRONT):
        fake = FakeGh(comments, permissions, me)
        fi.gh = fake
        return fi.scan(), fake


class SenderAuthorizationTest(Base):
    def test_allowlisted_sender_with_write_is_pending(self):
        report, _ = self.scan([own_state(), comment(10, LEAD, "### Claude Front · do X")], {"lead": "write"})
        self.assertEqual(report["mode"], "enforced")
        self.assertEqual([d["id"] for d in report["pending_directives"]], [10])
        self.assertTrue(report["needs_action"])

    def test_writer_not_on_the_allowlist_stays_informational(self):
        other = {"login": "maintainer", "id": 3003}
        report, _ = self.scan([own_state(), comment(11, other, "Claude Front: do Y")], {"maintainer": "admin"})
        self.assertEqual(report["pending_directives"], [])
        self.assertEqual([d["id"] for d in report["unverified_directives"]], [11])
        self.assertFalse(report["needs_action"])

    def test_allowlisted_login_with_another_id_is_not_trusted(self):
        renamed = {"login": LEAD["login"], "id": 9999}  # someone who took over the login after a rename
        report, _ = self.scan([own_state(), comment(12, renamed, "Claude Front: do Z")], {"lead": "write"})
        self.assertEqual(report["pending_directives"], [])
        self.assertEqual([d["id"] for d in report["unverified_directives"]], [12])

    def test_allowlisted_id_under_a_new_login_is_trusted(self):
        renamed = {"login": "lead-renamed", "id": LEAD["id"]}
        report, _ = self.scan([own_state(), comment(13, renamed, "Claude Front: do W")], {"lead-renamed": "write"})
        self.assertEqual([d["id"] for d in report["pending_directives"]], [13])

    def test_allowlisted_sender_who_lost_write_access_stays_informational(self):
        report, _ = self.scan([own_state(), comment(14, LEAD, "Claude Front: do V")], {"lead": "read"})
        self.assertEqual(report["pending_directives"], [])
        self.assertEqual([d["id"] for d in report["unverified_directives"]], [14])

    def test_unauthorized_edit_of_acked_directive_is_not_an_update(self):
        state = {"acked": {"15": "2026-12-11T06:00:00Z"}, "last_seen_comment_id": 99}
        other = {"login": "x", "id": 4}
        report, _ = self.scan([own_state(state), comment(15, other, "Claude Front: X", "2026-12-11T07:00:00Z")], {})
        self.assertEqual(report["updated_directives"], [])
        self.assertFalse(report["needs_action"])

    def test_permission_lookup_is_cached_per_author(self):
        comments = [own_state(), comment(20, LEAD, "Claude Front: a"), comment(21, LEAD, "Claude Front: b")]
        _, fake = self.scan(comments, {"lead": "maintain"})
        self.assertEqual(sum("/collaborators/" in c for c in fake.calls), 1)


class StatePinningTest(Base):
    def test_marked_comment_by_someone_else_is_reported_and_ignored(self):
        forged = state_comment(2, {"login": "intruder", "id": 7}, {"acked": {"30": "2026-12-11T06:00:00Z"}})
        report, _ = self.scan([forged, own_state(), comment(30, LEAD, "Claude Front: real")], {"lead": "admin"})
        self.assertEqual(report["state_impostors"], ["https://example.test/c/2"])
        self.assertEqual([d["id"] for d in report["pending_directives"]], [30])  # forged ack not honoured

    def test_second_marked_comment_by_the_owner_is_not_the_state(self):
        older = state_comment(3, FRONT, {"acked": {"31": "2026-12-11T06:00:00Z"}})
        report, _ = self.scan([older, own_state(), comment(31, LEAD, "Claude Front: real")], {"lead": "admin"})
        self.assertEqual(report["state_comment"], f"https://example.test/c/{STATE_ID}")
        self.assertEqual(report["state_impostors"], ["https://example.test/c/3"])
        self.assertEqual([d["id"] for d in report["pending_directives"]], [31])

    def test_pinned_record_written_by_another_account_makes_the_run_informational(self):
        hijacked = state_comment(STATE_ID, {"login": FRONT["login"], "id": 8888}, {"acked": {}})
        report, _ = self.scan([hijacked, comment(32, LEAD, "Claude Front: real")], {"lead": "admin"})
        self.assertEqual(report["mode"], "informational")
        self.assertIsNone(report["state_comment"])
        self.assertEqual(report["pending_directives"], [])
        self.assertEqual([d["id"] for d in report["unverified_directives"]], [32])
        self.assertFalse(report["needs_action"])

    def test_missing_pinned_record_makes_the_run_informational(self):
        report, _ = self.scan([comment(33, LEAD, "Claude Front: real")], {"lead": "admin"})
        self.assertEqual(report["mode"], "informational")
        self.assertFalse(report["needs_action"])

    def test_run_as_another_account_is_informational(self):
        report, _ = self.scan([own_state(), comment(34, LEAD, "Claude Front: real")], {"lead": "admin"}, me=LEAD)
        self.assertEqual(report["mode"], "informational")
        self.assertFalse(report["needs_action"])

    def test_state_put_edits_only_the_pinned_record(self):
        fi.gh = FakeGh([state_comment(3, FRONT, {}), own_state()], {})
        path = Path(self.id().replace(".", "_") + ".json")
        path.write_text(json.dumps({"next_task": "t"}))
        try:
            fi.state_put(str(path))
        finally:
            path.unlink()
        self.assertEqual(len(self.writes), 1)
        args, payload = self.writes[0]
        self.assertEqual(args[:2], ["-X", "PATCH"])
        self.assertTrue(args[2].endswith(f"/issues/comments/{STATE_ID}"))
        self.assertIn(fi.STATE_MARKER, payload["body"])

    def test_state_put_never_creates_a_record_and_refuses_a_hijacked_one(self):
        for comments, me in (([], FRONT), ([state_comment(STATE_ID, {"login": "x", "id": 5}, {})], FRONT), ([own_state()], LEAD)):
            fi.gh = FakeGh(comments, {}, me)
            with self.assertRaises(SystemExit):
                fi.state_put("/nonexistent-not-read")
        self.assertEqual(self.writes, [])


class PolicyFileTest(Base):
    policy = None

    def test_missing_or_malformed_policy_is_informational(self):
        for policy in (None, {}, {"authorized_senders": [{"login": "lead"}], "state_record": {"comment_id": 1, "owner_id": 1}},
                       {"authorized_senders": [{"id": "2002", "login": "lead"}], "state_record": {"comment_id": 1, "owner_id": 1}}):
            fi.POLICY = fi.validate_policy(policy)
            report, _ = self.scan([own_state(), comment(40, LEAD, "Claude Front: x")], {"lead": "admin"})
            self.assertEqual(report["mode"], "informational", policy)
            self.assertEqual(report["pending_directives"], [])

    def test_committed_policy_is_valid_and_pins_the_issue_638_record(self):
        policy = fi.validate_policy(json.loads((Path(fi.__file__).with_name("front_intake_policy.json")).read_text()))
        self.assertIsNotNone(policy)
        self.assertEqual(policy["state_record"]["comment_id"], 7612100843)
        self.assertTrue(all(isinstance(s["id"], int) for s in policy["authorized_senders"]))


if __name__ == "__main__":
    unittest.main()
