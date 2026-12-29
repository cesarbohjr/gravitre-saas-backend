"""What one API process keeps for a moment, the next one finds: a used sign-in link, and a canvas edit waiting for its answer."""
import json
import shutil
import socket
import subprocess
import sys
import time

import pytest

from app.config import get_settings
from app.connectors import oauth_state_store
from app.core import redis_client
from app.services import cache_service, meson_canvas_edit

ELSEWHERE = """
import json, sys
from app.connectors.oauth_state_store import consume_oauth_state_jti
from app.services import meson_canvas_edit as edits
consume_oauth_state_jti("used-elsewhere")
edits._keep_proposal({"org_id": "o1", "workflow_id": "w1", "proposal_id": "p1", "summary": "Add a check", "after": {"nodes": [{"id": "1"}], "edges": []}})
"""


@pytest.fixture
def shared(tmp_path, monkeypatch):
    if shutil.which("redis-server") is None:
        pytest.skip("needs redis-server")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = subprocess.Popen(["redis-server", "--port", str(port), "--bind", "127.0.0.1", "--save", "", "--appendonly", "no"], cwd=tmp_path, stdout=subprocess.DEVNULL)
    url = f"redis://127.0.0.1:{port}/0"
    monkeypatch.setenv("REDIS_URL", url)
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.1).close()
            break
        except OSError:
            time.sleep(0.05)
    get_settings.cache_clear()
    monkeypatch.setattr(cache_service, "_cache", None)
    yield redis_client.get_sync_redis(get_settings())
    server.kill()
    server.wait()
    get_settings.cache_clear()
    oauth_state_store.reset_oauth_state_store_for_tests()


def test_another_process_used_the_link_and_made_the_edit(shared, monkeypatch):
    subprocess.run([sys.executable, "-c", ELSEWHERE], check=True, timeout=90)

    with pytest.raises(ValueError, match="already used"):
        oauth_state_store.consume_oauth_state_jti("used-elsewhere")
    oauth_state_store.consume_oauth_state_jti("new")
    with pytest.raises(ValueError, match="already used"):
        oauth_state_store.consume_oauth_state_jti("new")
    assert 0 < shared.ttl("oauth:state-used:new") <= 900

    saved = []
    monkeypatch.setattr(meson_canvas_edit, "sync_builder_graph", lambda _c, **k: saved.append(k["nodes"]) or (k["nodes"], [], {}))
    apply = lambda org, workflow: meson_canvas_edit.apply_workflow_edit(  # noqa: E731
        client=None, org_id=org, workflow_id=workflow, environment_name="default", proposal_id="p1", created_by=None)
    for org, workflow in (("o2", "w1"), ("o1", "w2")):  # Someone else's workspace, and another workflow.
        with pytest.raises(ValueError, match="propose again"):
            apply(org, workflow)
    assert not saved
    assert apply("o1", "w1").applied and saved == [[{"id": "1"}]]
    listed = meson_canvas_edit.list_edit_proposals("o1", "w1")
    assert [(p["proposalId"], p["applied"]) for p in listed] == [("p1", True)]
    assert meson_canvas_edit.list_edit_proposals("o2", "w1") == []
    assert all(0 < shared.ttl(k) <= 7200 for k in shared.scan_iter("gie:canvas_edit:*"))
    assert json.dumps([k for k in shared.scan_iter("*")]).count("o1") == 0


def test_a_link_is_used_once_without_redis_too(monkeypatch):
    monkeypatch.setattr(redis_client, "get_sync_redis", lambda _s: None)
    oauth_state_store.reset_oauth_state_store_for_tests()
    oauth_state_store.consume_oauth_state_jti("alone")
    with pytest.raises(ValueError, match="already used"):
        oauth_state_store.consume_oauth_state_jti("alone")
    oauth_state_store.reset_oauth_state_store_for_tests()
