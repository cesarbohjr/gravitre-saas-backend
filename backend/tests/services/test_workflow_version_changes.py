"""What a person is told publishing a version would change."""
import time

import pytest

from app.services.workflow_version_changes import version_changes


def _definition(*steps, edges=()):
    """As a save stores it: new step IDs each time, settings on the canvas and on the step."""
    nodes = [{"id": i, "name": name, "node_type": kind, "config": config, "position": {"x": len(i)}, "created_at": i} for i, name, kind, config in steps]
    return {"graph": {"nodes": nodes, "edges": [{"from_node_id": a, "to_node_id": b, **more} for a, b, more in edges]},
            "steps": [{"id": i, "name": name, "type": kind, "config": config} for i, name, kind, config in steps]}


FIND = ("a1", "Find the deal", "connector", {"action": "hubspot.deals.get", "params": {"deal_id": "7"}})
SEND = ("a2", "Change it", "connector", {"action": "hubspot.deals.update", "params": {"properties": {"amount": 5}}, "param_sources": {"deal_id": {"from_step": "a1", "path": ["id"]}}})


def _again(step, new, **config):
    return (new, step[1], step[2], {**step[3], **config})


def test_saving_the_same_steps_again_changes_nothing_though_every_id_is_new():
    sources = {"deal_id": {"from_step": "b1", "path": ["id"]}}
    old, new = _definition(FIND, SEND, edges=[("a1", "a2", {})]), _definition(_again(FIND, "b1"), _again(SEND, "b2", param_sources=sources), edges=[("b1", "b2", {})])
    assert version_changes(old, new) == {"added": [], "removed": [], "changed": [], "order_changed": False, "other": False, "same": True}


def test_what_the_database_keeps_about_a_step_is_not_a_change():
    kept = _definition(FIND)
    kept["graph"]["nodes"][0].update(order_index=0, status="needs_config", has_approval_gate=False, operator_id=None, updated_at="now")
    assert version_changes(kept, _definition(FIND))["same"] and version_changes(_definition(FIND), kept)["same"]
    kept["graph"]["nodes"][0]["has_approval_gate"] = True
    assert version_changes(kept, _definition(FIND))["changed"]


def test_each_change_is_named_with_what_it_was_and_will_be():
    gate = ("b3", "Ask first", "approval", {})
    new = _definition(gate, _again(SEND, "b2", params={"properties": {"amount": 9, "stage": None}}, param_sources={"deal_id": {"from_step": "b3", "path": ["id"]}}))
    found = version_changes(_definition(FIND, SEND), new)
    assert (found["added"], found["removed"], found["same"]) == (["Ask first"], ["Find the deal"], False)
    assert found["changed"] == [{"step": "Change it", "settings": [
        {"setting": "param_sources.deal_id.from_step", "from": "Find the deal", "to": "Ask first"},
        {"setting": "params.properties.amount", "from": "5", "to": "9"},
        {"setting": "params.properties.stage", "from": None, "to": "empty"}]}]


def test_a_new_order_or_condition_is_said_and_a_rename_keeps_its_step():
    old = _definition(FIND, SEND, edges=[("a1", "a2", {"condition": "yes"})])
    assert version_changes(old, _definition(FIND, SEND, edges=[("a1", "a2", {"condition": "no"})]))["order_changed"]
    assert version_changes(old, _definition(SEND, FIND, edges=[("a1", "a2", {"condition": "yes"})]))["order_changed"]
    renamed = version_changes(old, _definition(FIND, ("a2", "Update it", *SEND[2:]), edges=[("a1", "a2", {"condition": "yes"})]))
    assert renamed["changed"] == [{"step": "Update it", "settings": [{"setting": "name", "from": "Change it", "to": "Update it"}]}] and not renamed["order_changed"]


def test_a_secret_is_not_shown_a_long_value_is_cut_and_nothing_published_reads_as_all_new():
    old = _definition(("a1", "Call", "task", {"api_token": "one", "task": "x"}))
    found = version_changes(old, _definition(("a1", "Call", "task", {"api_token": "two", "task": "y" * 500})))["changed"][0]["settings"]
    assert found[0] == {"setting": "api_token", "from": "(hidden)", "to": "(hidden)"} and len(found[1]["to"]) == 161
    assert version_changes(None, old)["added"] == ["Call"] and version_changes(None, None)["same"]


def _with(**node):
    """One step whose change is on the canvas only, as an installed Play or the API can leave it."""
    saved = _definition(FIND)
    saved["graph"]["nodes"][0].update(node)
    return saved


@pytest.mark.parametrize(("was", "will", "said"), [
    ({"metadata": {"agent_id": "x1"}}, {"metadata": {"agent_id": "x2"}}, ("agent_id", "x1", "x2")),
    ({"operator_id": "o1"}, {"operator_id": "o2"}, ("operator_id", "o1", "o2")),
    ({"metadata": {"select_members": {"from": "id"}}}, {"metadata": {"select_members": {"from": "name"}}}, ("select_members.from", "id", "name")),
    ({"metadata": {"onReject": "skip"}}, {"metadata": {}}, ("onReject", "skip", None)),
    ({"metadata": {"maxRetries": 1}}, {"metadata": {"maxRetries": True}}, ("maxRetries", "1", "Yes")),
    ({"config": {"action": "a", "params": {}}}, {"config": {"action": "a", "params": None}}, None),
    ({"config": {"amount": 5}}, {"config": {"amount": 9}}, ("amount", "5", "9")),
    ({"config": {"task": "x"}, "metadata": {"task": "x"}}, {"config": {"task": "x"}, "metadata": {"task": "y"}}, ("metadata.task", None, "y")),
])
def test_what_only_the_canvas_holds_is_compared_too(was, will, said):
    found = version_changes(_with(**was), _with(**will))
    assert found["same"] is (said is None and not found["other"])
    if said:
        assert found["changed"][0]["settings"] == [dict(zip(("setting", "from", "to"), said, strict=True))]


def test_branches_count_under_each_name_a_run_reads_them_by():
    old = _definition(FIND, SEND, edges=[("a1", "a2", {"branch": "yes"})])
    for key in ("branch", "source_handle", "sourceHandle"):
        assert version_changes(old, _definition(FIND, SEND, edges=[("a1", "a2", {key: "no"})]))["order_changed"]
        assert version_changes(old, _definition(FIND, SEND, edges=[("a1", "a2", {key: "yes"})]))["same"]


def test_what_differs_and_cant_be_shown_is_still_said():
    now, then = _definition(FIND), _definition(FIND)
    then["limits"] = {"steps": 3}
    assert version_changes(now, then) == {"added": [], "removed": [], "changed": [], "order_changed": False, "other": True, "same": False}


@pytest.mark.parametrize("config", [
    {"headers": {"X-Api-Key": "hush"}}, {"headers": {"Cookie": "a=hush"}}, {"private_key": "hush"}, {"credentials": {"user": "hush"}},
    {"headers": [{"name": "Authorization", "value": "Bearer hush"}]}, {"headers": [{"key": "X-Auth-Token", "value": "hush"}]},
    {"url": "https://hooks.slack.com/services/hush/hush"}, {"url": "https://api.example.com/v1?key=hush"}, {"url": "https://me:hush@example.com/v1"},
    {"task": "Call it with Bearer hush and go on"}, {"body": 'api_key: hush'}, {"body": '{"password": "hush"}'},
    {"body": "Authorization: Bearer hush"}, {"body": "Authorization: Basic hush"}, {"body": '{"Authorization": "Bearer hush"}'}, {"body": "X-Auth: hush"}, {"body": "Authorization: Token hush"}, {"tokens": ["hush"]},
    {"basic_auth": "hush"}, {"auth_header": "hush"}, {"x-auth": "hush"}, {"signing_key": "hush"}, {"refresh_tokens": ["hush"]}, {"jwt": "hush"},
    {"headers": [["X-Api-Key", "hush"]]}, {"headers": [{"header_name": "Cookie", "value": "hush"}]}, {"dsn": "postgres://me:hush@db/app"}, {"task": "use sk-hushhushhush now"}, {"auth": "hush"},
])
def test_nothing_that_signs_in_somewhere_is_shown(config):
    for pair in ((_with(config={}), _with(config=config)), (_with(config=config), _with(config={}))):
        found = version_changes(*pair)
        assert found["changed"] and "hush" not in str(found)


def test_what_looks_like_a_secret_and_isnt_is_shown_and_a_late_change_is_seen():
    found = version_changes(_with(config={"max_tokens": 100, "task": "a" * 300 + "one"}), _with(config={"max_tokens": 200, "task": "a" * 300 + "two"}))
    limit, task = found["changed"][0]["settings"]
    assert (limit["from"], limit["to"]) == ("100", "200") and task["from"].endswith("one") and task["to"].endswith("two") and task["to"].startswith("…")


def test_with_no_lines_drawn_the_order_kept_is_the_order_run():
    now, then = _definition(FIND, SEND), _definition(FIND, SEND)
    for definition, order in ((now, (0, 1)), (then, (1, 0))):
        for node, at in zip(definition["graph"]["nodes"], order, strict=True):
            node["order_index"] = at
    assert version_changes(now, then)["order_changed"] and version_changes(now, now)["same"]


def test_a_headers_name_is_shown_with_its_value():
    found = version_changes(_with(config={}), _with(config={"headers": [{"key": "Accept", "value": "text/plain"}]}))
    assert found["changed"][0]["settings"][0]["to"] == '[{"key": "Accept", "value": "text/plain"}]'


@pytest.mark.parametrize("value", ["a" * 250_000, "token" * 50_000, "a-" * 125_000, "https" * 50_000, "sk-" * 80_000, "key:" * 60_000, "bearer " * 35_000, "a.b+c" * 50_000, "1" * 250_000])
def test_a_long_value_without_a_break_does_not_hold_everyone_up(value):
    began = time.process_time()
    version_changes(_with(config={"task": value}), _with(config={"task": value + "b"}))
    assert time.process_time() - began < 2
