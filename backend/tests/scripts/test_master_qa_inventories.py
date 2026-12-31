"""ECO-006, ECO-007, DEC-011 and DEC-020: the written lists, and the rules that make them."""
import json
from pathlib import Path
from runpy import run_path

ROOT = Path(__file__).resolve().parents[3]
edges = run_path(str(ROOT / "backend/scripts/master_qa_edge_inventory.py"), run_name="edges")
KINDS = ("modules", "routes", "database_functions", "background_loops")


def _doc(name):
    return json.loads((ROOT / "docs/delivery" / name).read_text())


def test_callers_are_named_including_imports_inside_functions_and_relative_ones():
    used_by = edges["importers"]({
        "app.main": "from app.routers import runs\n",
        "app.routers.runs": "def go():\n    from ..services.pay import charge\n",
        "app.services.pay": "",
        "app.old": "import app.services.pay\n",
    })
    assert used_by["app.services.pay"] == {"app.routers.runs", "app.old"}
    assert edges["reached"]({"app.main"}, used_by) == {"app.main", "app.routers.runs", "app.services.pay"}  # not app.old


def test_modules_started_or_loaded_by_name_are_reachable():
    apps = {
        "app.main": "", "app.packs": "", "app.packs.sales": "", "app.packs.ops": "", "app.cache": "", "app.spare": "", "app.job": "",
        "app.registry": "import importlib, pkgutil\nP = 'app.packs'\nfor m in pkgutil.iter_modules(importlib.import_module(P).__path__): pass\n",
        "app.clear": "import importlib\nfor n in ('cache',): importlib.import_module(f'app.{n}')\n",
        "app.fed": "", "app.fed.__main__": "from app.fed import server\n", "app.fed.server": "", "app.native.worker": "", "app.native.gateway": "",
        "app.byhand": "if __name__ == '__main__':\n    pass\n",
    }
    used_by = edges["importers"](apps)
    assert used_by["app.packs.sales"] == used_by["app.packs.ops"] == {"app.registry"} and used_by["app.cache"] == {"app.clear"}
    assert not used_by["app.spare"]
    started = edges["entry_points"](apps, {
        "x/Dockerfile": 'CMD ["python", "-m", "app.fed"]', "x/Dockerfile.gateway": "COPY app/native/gateway.py /runner/",
        "x/n.service": "ExecStart=python -m uvicorn app.native.worker:build_app", "x/entrypoint.py": "from app import job\n"})
    assert started == {"app.fed", "app.fed.__main__", "app.native.worker", "app.native.gateway", "app.byhand", "app.job"}


def test_a_file_that_cannot_be_read_is_not_fatal():
    assert edges["imports"]("def broken(:\n", "x") == set()


def test_loops_started_from_main_through_another_file_are_found():
    found = edges["loops"]({
        "backend/app/main.py": "from app.a import start_a\nx = start_a()\ny = start_b()\nasyncio.create_task(warm())\n",
        "backend/app/a.py": "async def _loop():\n    pass\n\ndef start_a():\n    return asyncio.create_task(_loop())\n\ndef other():\n    asyncio.create_task(no())\n",
        "backend/app/b.py": "async def _loop():\n    pass\n\ndef start_b():\n    return asyncio.create_task(_loop())\n",
    })
    assert {(x["loop"], x["started_by"], x["defined_in"]) for x in found} == {
        ("warm", None, None), ("_loop", "start_a", "backend/app/a.py"), ("_loop", "start_b", "backend/app/b.py")}


def test_a_route_matches_only_paths_it_would_answer():
    shape, same, answers = edges["shape"], edges["same_route"], edges["answers"]
    route = shape("/api/runs/{run_id}/cancel")
    assert same(route, shape("/api/runs/${id}/cancel?why=${reason}"))
    assert not same(route, shape("/api/runs/${id}/retry"))
    assert not same(route, shape("/api/runs/${id}"))
    assert answers("/api/runs/{run_id}/cancel", "/api/runs/123/cancel") and not answers("/api/runs/{run_id}", "/api/runs/123/cancel")


def test_nothing_is_called_active_without_being_seen_and_nothing_reachable_is_called_inactive():
    label = edges["label"]
    assert [label(True, True), label(False, True), label(False, False)] == ["active", "unknown", "inactive"]


def test_the_caller_graph_covers_every_route_and_loop_and_classes_every_row():
    graph = _doc("eco-006-edge-inventory-2026-12-31.json")
    assert not graph["retirement_authorized"] and not graph["certifies_whole_finding"]
    done = {j["name"] for j in graph["journeys"] if j["finished"]}
    for kind in KINDS:
        assert graph[kind]
        for row in graph[kind]:
            assert row["class"] in {"active", "unknown", "inactive"}
            assert (row["class"] == "active") == bool(row["seen_in"]) and set(row["seen_in"]) <= done
    # Everything main.py starts with a start_ function is in the list.
    import re

    main = (ROOT / "backend/app/main.py").read_text()
    listed = {row["started_by"] for row in graph["background_loops"]} | {row["loop"] for row in graph["background_loops"]}
    defined = {n for f in (ROOT / "backend/app").rglob("*.py") for n in re.findall(r"^\s*(?:async )?def (start_\w+)\(", f.read_text(errors="ignore"), re.M)}
    assert set(re.findall(r"\b(start_\w+)\(", main)) & defined <= listed
    assert len(graph["routes"]) == len({(r["method"], r["path"]) for r in graph["routes"]})
    assert all(row["class"] != "inactive" for row in graph["routes"])  # Anyone with permission can call a route.


def test_every_workflow_has_an_owner_its_callers_and_a_cost_basis():
    rows = _doc("eco-007-workflow-inventory-2026-12-30.json")["workflows"]
    for row in rows:
        assert row["lane"] in {"Core", "Nexus", "Voice", "Front", "Integration"}
        assert isinstance(row["called_by"], list) and row["runner_cost"].startswith("none") and "outside_service_keys" in row
        assert (row["recent_minutes_median"] is None) == (row["recent_runs_measured"] == 0)
        assert (row["recent_minutes_median"] or 0) <= 360 * 5  # A hosted job stops at six hours.


def test_every_memory_store_says_who_uses_it_and_what_deletion_does():
    doc = _doc("dec-011-memory-stores-2026-12-31.json")
    names = [s["store"] for s in doc["stores"]]
    assert len(names) == len(set(names))
    # Stores the context code reads that an earlier list left out.
    assert {"org_intelligence_snapshots", "org_knowledge_nodes", "user_query_patterns", "operator_sessions", "rag_chunks",
            "intelligence_history_records", "domain_segment_learning_state", "knowledge_chunks", "search_history"} <= set(names)
    for store in doc["stores"]:
        assert store["lane"] and store["class"] and store["when_the_workspace_is_deleted"] != "not linked to the workspace"
