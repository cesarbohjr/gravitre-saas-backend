"""Someone the company directory turns off loses the workspace, as if removed by an owner."""
from __future__ import annotations

import re

import pytest
from fastapi import HTTPException

from app.routers import scim
from app.services import company_sign_in

AUTH = {"org_id": "o"}


class Table:
    def __init__(self, rows):
        self.rows, self.tests, self.act = rows, [], None

    def select(self, *_a):
        return self

    limit = select

    def update(self, change):
        self.act = lambda found: [r.update(change) for r in found]
        return self

    def delete(self):
        self.act = lambda found: [self.rows.remove(r) for r in found]
        return self

    def eq(self, column, value):
        self.tests.append((column, value))
        return self

    def ilike(self, column, pattern):
        self.like = (column, re.compile(re.sub(r"(?<!\\)%", ".*", re.sub(r"(?<!\\)_", ".", pattern)).replace("\\", "") + "$", re.I))
        return self

    like = None

    def insert(self, row):
        self.rows.append(row)
        return self

    def execute(self):
        found = [r for r in self.rows if all(r.get(c) == v for c, v in self.tests)
                 and (not self.like or self.like[1].match(str(r.get(self.like[0]) or "")))]
        if self.act:
            self.act(found)
        return type("Answer", (), {"data": [dict(r) for r in found], "error": None})()


class Db(dict):
    def table(self, name):
        return Table(self[name])


@pytest.fixture
def db(monkeypatch):
    def person(n, org="o"):
        return {"id": f"u-{n}-{org}", "org_id": org, "auth_user_id": n, "email": f"{n}@example.com", "status": "active", "is_active": True}

    def member(n, role, org="o"):
        return {"id": f"m-{n}-{org}", "org_id": org, "user_id": n, "role": role}
    made = Db(users=[person("owner"), person("ann")],
              organization_members=[member("owner", "owner"), member("ann", "member"), member("ann", "member", "elsewhere")])
    made.audit, made.forgotten = [], []
    monkeypatch.setattr(scim, "get_supabase_client", lambda _s: made)
    monkeypatch.setattr(scim, "write_audit_event", lambda _c, **kw: made.audit.append((kw["action"], kw["metadata"]["removed_user_id"])))
    monkeypatch.setattr(scim, "invalidate_org_and_users", lambda org, users: made.forgotten.extend(users))
    monkeypatch.setattr(scim, "invalidate_org_state", lambda *_a: None)
    return made


def patch(value, path="active", op="replace"):
    asked = {"op": op, "value": value, **({"path": path} if path else {})}
    return lambda who: scim.patch_user(who, scim.SCIMPatchOp(schemas=[], Operations=[asked]), AUTH, None)


OFF = {"delete": lambda who: scim.delete_user(who, AUTH, None), "patch": patch(False), "patch_word": patch("False", op="Replace"),
       "patch_no_path": patch({"active": False}, None),
       "put": lambda who: scim.replace_user(who, scim.SCIMUser(userName="ann@example.com", active=False), AUTH, None)}


@pytest.mark.parametrize("how", OFF)
def test_turning_someone_off_ends_their_membership_here_only(db, how):
    OFF[how]("u-ann-o")
    assert [m["id"] for m in db["organization_members"]] == ["m-owner-o", "m-ann-elsewhere"]
    assert db["users"][1]["status"] == "disabled" and db.audit == [("org.member.removed", "ann")] and db.forgotten == ["ann"]
    OFF[how]("u-ann-o")  # The directory may say it again.
    assert len(db.audit) == 1


@pytest.mark.parametrize("how", OFF)
def test_someone_whose_directory_row_has_no_sign_in_is_found_by_email(db, how):
    """The usual case: the directory made the row here, and the person signed up in a workspace of their own."""
    db["users"][1]["auth_user_id"] = None
    db["users"] += [{**db["users"][1], "id": "u-ann-own", "org_id": "own", "auth_user_id": "ann", "email": "Ann@Example.com"},
                    {**db["users"][1], "id": "u-anx-own", "org_id": "own", "auth_user_id": "owner", "email": "anx@example.com"}]
    OFF[how]("u-ann-o")
    assert [m["id"] for m in db["organization_members"]] == ["m-owner-o", "m-ann-elsewhere"]
    assert db["users"][2]["status"] == "active" and db.audit == [("org.member.removed", "ann")]


def test_an_underscore_in_an_address_matches_nobody_else(db):
    db["users"][1].update(auth_user_id=None, email="a_n@example.com")
    db["users"].append({**db["users"][1], "id": "u-other", "org_id": "own", "auth_user_id": "ann", "email": "axn@example.com"})
    OFF["delete"]("u-ann-o")
    assert len(db["organization_members"]) == 3 and db.audit == []


def test_a_change_of_address_while_turning_off_still_finds_them(db):
    db["users"][1]["auth_user_id"] = None
    db["users"].append({**db["users"][1], "id": "u-ann-own", "org_id": "own", "auth_user_id": "ann"})
    asked = [{"op": "replace", "path": "userName", "value": "new@example.com"}, {"op": "replace", "path": "active", "value": False}]
    scim.patch_user("u-ann-o", scim.SCIMPatchOp(schemas=[], Operations=asked), AUTH, None)
    assert db.audit == [("org.member.removed", "ann")]


RENAME = {"patch": lambda new: patch(new, "userName")("u-ann-o"),
          "put": lambda new: scim.replace_user("u-ann-o", scim.SCIMUser(userName=new), AUTH, None)}


@pytest.mark.parametrize("rename", RENAME)
def test_someone_renamed_first_and_turned_off_later_is_still_found(db, rename):
    """Their entry here has no sign-in, and after the rename its email matches nobody."""
    db["users"][1]["auth_user_id"] = None
    db["users"].append({**db["users"][1], "id": "u-ann-own", "org_id": "own", "auth_user_id": "ann"})
    RENAME[rename]("ann.b@example.com")
    RENAME[rename]("ann.c@example.com")  # A second rename must not lose them again.
    assert len(db["organization_members"]) == 3 and db.audit == []
    OFF["delete"]("u-ann-o")
    assert [m["id"] for m in db["organization_members"]] == ["m-owner-o", "m-ann-elsewhere"] and db.audit == [("org.member.removed", "ann")]


@pytest.mark.parametrize("ann_has_her_own", [True, False])
def test_correcting_a_wrong_address_does_not_remove_that_person_later(db, ann_has_her_own):
    """The entry is Bob's and was given Ann's address by mistake. The directory has Ann in an entry of her own."""
    db["users"][1]["auth_user_id"] = None
    db["users"].append({**db["users"][1], "id": "u-ann-own", "org_id": "own", "auth_user_id": "ann"})
    RENAME["patch"]("bob@example.com")
    db["users"].append({**db["users"][1], "id": "u-ann-real", "email": "ann@example.com", "directory_auth_user_id": None, "provisioned_via": "scim",
                        "status": "active" if ann_has_her_own else "disabled"})
    OFF["delete"]("u-ann-o")
    assert ("m-ann-o" in [m["id"] for m in db["organization_members"]]) is ann_has_her_own


def test_their_own_profile_moving_into_this_workspace_does_not_keep_their_access(db):
    """When the workspace someone signed up in is deleted, their profile moves here. It isn't an entry of the directory."""
    db["users"][1]["auth_user_id"] = None
    db["users"].append({**db["users"][1], "id": "u-ann-own", "org_id": "own", "auth_user_id": "ann"})
    RENAME["patch"]("ann.b@example.com")
    db["users"][-1].update(org_id="o", status="active", provisioned_via="manual")
    OFF["delete"]("u-ann-o")
    assert "m-ann-o" not in [m["id"] for m in db["organization_members"]]


@pytest.mark.parametrize("rename", RENAME)
def test_a_rename_never_claims_someone_who_is_not_in_this_workspace(db, rename):
    db["users"][1]["auth_user_id"] = None
    db["users"].append({**db["users"][1], "id": "u-ann-own", "org_id": "own", "auth_user_id": "ann"})
    db["organization_members"] = [m for m in db["organization_members"] if m["id"] != "m-ann-o"]
    RENAME[rename]("ann.b@example.com")
    assert not db["users"][1].get("directory_auth_user_id")


def test_turning_them_on_again_does_not_restore_access(db):
    OFF["patch"]("u-ann-o")
    patch(True)("u-ann-o")
    assert db["users"][1]["status"] == "active" and len(db["organization_members"]) == 2


@pytest.mark.parametrize("how", OFF)
def test_the_only_owner_is_not_removed(db, how):
    with pytest.raises(HTTPException) as refused:
        OFF[how]("u-owner-o")
    assert refused.value.status_code == 400 and len(db["organization_members"]) == 3 and db["users"][0]["status"] == "active"


def test_a_change_of_name_keeps_access(db):
    patch("Ann B", "displayName")("u-ann-o")
    assert len(db["organization_members"]) == 3 and db.audit == []


def test_single_sign_on_refuses_someone_turned_off(db):
    OFF["delete"]("u-ann-o")
    with pytest.raises(company_sign_in.SignInRefused) as refused:
        company_sign_in._let_in(db, None, "o", {}, "ann@example.com", "")
    assert refused.value.reason == "turned_off"
