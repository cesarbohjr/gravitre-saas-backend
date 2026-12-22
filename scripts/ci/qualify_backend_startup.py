"""CH-23. Run in a fresh network-isolated interpreter from backend/ with tests.offline_network_guard."""
import ast
from contextlib import suppress
from importlib import import_module
from importlib.util import spec_from_loader
from pathlib import Path
import subprocess
import sys

import pytest


# CH-02 removed only the duplicate completion. Analytics property helpers stay live.
RETIRED = "complete_google_analytics_oauth_connection"
RETIRED_MODULE = "app/connectors/google_analytics_oauth.py"


def is_retired_key(node):
    """Match only literal strings and their concatenation. Never execute application code."""
    if isinstance(node, ast.Constant):
        return node.value == RETIRED
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Add):
        return False
    parts = []
    pending = [node]
    while pending:
        part = pending.pop()
        if isinstance(part, ast.BinOp) and isinstance(part.op, ast.Add):
            pending.extend((part.right, part.left))
        elif isinstance(part, ast.Constant) and isinstance(part.value, str):
            parts.append(part.value)
        else:
            return False
    return "".join(parts) == RETIRED


def retired_references(source, path):
    for node in ast.walk(ast.parse(source, filename=path)):
        if path == RETIRED_MODULE and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            retired = node.name == RETIRED
        elif path == RETIRED_MODULE and isinstance(node, ast.Name):
            retired = node.id == RETIRED and isinstance(node.ctx, ast.Load)
        elif isinstance(node, ast.ImportFrom):
            retired = any(a.name == RETIRED for a in node.names)
        elif isinstance(node, ast.Attribute):
            retired = node.attr == RETIRED
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr":
            retired = len(node.args) >= 2 and is_retired_key(node.args[1])
        elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute):
            retired = node.value.attr == "__dict__" and is_retired_key(node.slice)
        else:
            continue
        if retired:
            yield f"{path}:{node.lineno}"


def test_no_import_of_retired_analytics_completion(record_testsuite_property):
    probes = (
        f"def later():\n    from .google_analytics_oauth import {RETIRED} as complete",
        f"from app.connectors import google_analytics_oauth as ga\nga.{RETIRED}()",
        f"getattr(module, '{RETIRED}')",
        "getattr(module, 'complete_google_' 'analytics_oauth_connection')",
        "getattr(module, 'complete_google_' + 'analytics_oauth_connection')",
        f"ga.__dict__['{RETIRED}']",
    )
    for probe in probes:
        assert list(retired_references(probe, "negative"))
    alias = f"complete = {RETIRED}"
    assert list(retired_references(alias, RETIRED_MODULE)) == [f"{RETIRED_MODULE}:1"]
    assert not list(retired_references(alias, "unrelated.py"))
    assert not list(retired_references(
        f"record['{RETIRED}']\ngetattr(ga, 'link_' + 'ga4_property')", RETIRED_MODULE))
    kinds = ("def", "async def")
    for kind in kinds:
        restored = f"{kind} {RETIRED}(): pass"
        assert list(retired_references(restored, RETIRED_MODULE)) == [f"{RETIRED_MODULE}:1"]
    assert not list(retired_references(
        f"# Removed {RETIRED}\ndef link_ga4_property(): pass", RETIRED_MODULE))
    assert not list(retired_references(
        "from app.connectors.google_analytics_oauth import link_ga4_property\n"
        "from app.connectors.google_vendor_oauth import complete_google_vendor_oauth_connection", "live"))
    paths = subprocess.check_output(["git", "ls-files", "-z", "--", "app/*.py"], text=True).strip("\0").split("\0")
    assert "app/routers/connector_oauth.py" in paths
    violations = []
    for name in paths:
        path = Path(name)
        assert path.is_file() and not path.is_symlink()
        source = path.read_text(encoding="utf-8")
        violations.extend(retired_references(source, name))
    assert not violations, violations
    record_testsuite_property("tracked_app_files", len(paths))
    record_testsuite_property("retired_reference_probes", len(probes) + 1)
    record_testsuite_property("restored_definition_probes", len(kinds))


class EncoderFence:
    """Allow availability probes. Record and stop actual imports even if the caller catches ImportError."""

    def __init__(self):
        self.loads = []

    def find_spec(self, fullname, path=None, target=None):
        if fullname == "sentence_transformers":
            return spec_from_loader(fullname, self, is_package=True)
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        self.loads.append(module.__name__)
        raise ModuleNotFoundError(module.__name__)

    def require_lazy(self):
        if self.loads:
            raise AssertionError("STA-150 cross-encoder dependency loaded before retrieval")


def test_registered_startup_keeps_reranker_lazy(monkeypatch, record_testsuite_property):
    assert {"app.main", "app.rag.hybrid_rerank", "sentence_transformers"}.isdisjoint(sys.modules)
    # Knockout in this process, with the same finder as the real boot.
    fence = EncoderFence()
    monkeypatch.setattr(sys, "meta_path", [fence, *sys.meta_path])
    with suppress(ImportError):
        import_module("sentence_transformers")
    with pytest.raises(AssertionError, match="before retrieval"):
        fence.require_lazy()
    assert fence.loads == ["sentence_transformers"] and "sentence_transformers" not in sys.modules
    fence.loads.clear()

    from app.main import app
    from fastapi.testclient import TestClient

    fence.require_lazy()
    with TestClient(app) as client:
        assert client.get("/").json() == {"status": "running"}
        assert client.post("/api/rag/retrieve", json={"query": "fixture"}).status_code == 401
        # Inspect the modules actually loaded by registration, without importing a missing route here.
        callback = sys.modules["app.routers.connector_oauth"]
        shared = sys.modules["app.connectors.google_vendor_oauth"]
        assert callback.complete_google_vendor_oauth_connection is shared.complete_google_vendor_oauth_connection
        assert sys.modules["app.rag.hybrid_rerank"]._cross_encoder_model is None
        fence.require_lazy()
    fence.require_lazy()
    record_testsuite_property("encoder_loads_through_shutdown", len(fence.loads))
    check_ensemble_registration(record_testsuite_property)
    check_risk_registration(record_testsuite_property)
    check_query_clustering(record_testsuite_property)


def check_ensemble_registration(record):
    """Listing and constructing registered models must not load their ensemble estimators."""
    catalog = sys.modules["app.ml.model_catalog"]
    assert "sklearn.ensemble" not in sys.modules, "ensemble loaded during application startup"
    record("ensemble_at_shutdown", "absent")
    names = (
        "intent_classifier", "workflow_anomaly_detector", "workflow_duration_forecaster",
        "workflow_success_predictor", "churn_risk_scorer", "sla_breach_predictor", "deal_loss_scorer",
    )
    for name in names:
        assert catalog.get_model_instance(name) is not None
        assert "sklearn.ensemble" not in sys.modules, name
    record("ensemble_deferred_constructors", len(names))


def check_risk_registration(record):
    """Risk models need calibration only for a valid fit or an artifact restore."""
    import asyncio

    catalog = sys.modules["app.ml.model_catalog"]
    risk = sys.modules["app.ml.predictive_ops_models"]
    assert "sklearn.calibration" not in sys.modules, "calibration loaded during application startup"
    record("risk_calibration_at_shutdown", "absent")

    async def exercise():
        for name, cls, keys in (
            ("sla_breach_predictor", risk.SlaBreachPredictor, risk.SLA_FEATURE_KEYS),
            ("deal_loss_scorer", risk.DealLossScorer, risk.DEAL_FEATURE_KEYS),
        ):
            model = catalog.get_model_instance(name)
            assert type(model) is cls
            result = await model.predict_structured()
            assert result["status"] == "not_trained" and result["advisory_only"] is True
            with pytest.raises(ValueError, match=f"Need at least {cls.MIN_TRAINING_EXAMPLES} examples"):
                await model.train([dict.fromkeys(keys, 1.0)], [1])
            assert "sklearn.calibration" not in sys.modules
            assert "sklearn.ensemble" not in sys.modules
            record(f"{name}_before_fit", "deferred")

    asyncio.run(exercise())


def check_query_clustering(record):
    """Catalog registration must not import the clustering backend just to advertise a model."""
    import asyncio

    catalog = sys.modules["app.ml.model_catalog"]
    clusterer = catalog.get_model_instance("query_clusterer")
    assert type(clusterer) is sys.modules["app.ml.clustering"].QueryClusterer
    assert "sklearn.cluster" not in sys.modules
    record("clustering_backend_at_shutdown", "absent")

    async def exercise():
        with pytest.raises(ValueError, match="length mismatch"):
            await clusterer.train(embeddings=[[0.0]], normalized_queries=[])
        assert "sklearn.cluster" not in sys.modules

        vectors = [[float(i // 8), i % 8 * 0.01] for i in range(16)]
        queries = [f"sample-{i}" for i in range(len(vectors))]
        metrics = await clusterer.train(embeddings=vectors, normalized_queries=queries)
        assert isinstance(clusterer.model, sys.modules["sklearn.cluster"].HDBSCAN)
        assert metrics.custom_metrics["n_clusters"] == 2
        restored = catalog.get_model_instance("query_clusterer")
        restored.load(clusterer.save())
        assert restored.cluster_members() == clusterer.cluster_members()
        first, second = await restored.assign_clusters([[0., 0.], [1., 0.]], ["a", "b"])
        assert first["cluster_id"] >= 0 and second["cluster_id"] >= 0
        assert first["cluster_id"] != second["cluster_id"]
        record("restored_query_clusters", len(restored.cluster_members()))

    asyncio.run(exercise())
