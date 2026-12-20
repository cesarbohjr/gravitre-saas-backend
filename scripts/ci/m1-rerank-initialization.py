"""CH-23: check the real hybrid reranker in a fresh, offline interpreter from backend/."""
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock


class BlockModelImports:
    """Record attempted loads even when the caller swallows ImportError."""

    def __init__(self):
        self.attempts = []

    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {"sentence_transformers", "transformers", "torch"}:
            self.attempts.append(fullname)
            raise ModuleNotFoundError(fullname)
        return None


def check():
    blocked = BlockModelImports()
    sys.meta_path.insert(0, blocked)
    # Only the Settings annotation is needed. No credentials or app startup.
    config = ModuleType("app.config")
    config.Settings = SimpleNamespace
    sys.modules["app.config"] = config
    sys.path.insert(0, str(Path.cwd()))
    from app.rag import hybrid_rerank as hybrid

    rows = [{"content": "ticket"}, {"content": "incident"}]
    enabled = SimpleNamespace(rag_cross_encoder_enabled=True, rag_cross_encoder_model="fixture")

    def rank(settings, candidates=rows):
        return hybrid.rerank_rows("ticket", candidates, top_k=1, settings=settings)

    assert rank(enabled, []) == ([], "none")
    for settings in (SimpleNamespace(rag_cross_encoder_enabled=False),
                     SimpleNamespace(rag_cross_encoder_enabled=True, rag_disable_cross_encoder=True)):
        result, method = rank(settings)
        assert method == "lexical_overlap" and result[0]["content"] == "ticket"
    if blocked.attempts:
        raise AssertionError(f"Premature model imports: {blocked.attempts}")

    # Positive detection control: the first eligible request must hit the
    # blocked import. Even with the exception handled, the attempt is visible.
    result, method = rank(enabled)
    assert method == "lexical_overlap" and result[0]["content"] == "ticket"
    assert blocked.attempts == ["sentence_transformers"]
    print("CH-23: no model imports at import, empty input or either off switch; blocked load observed on demand")

    # Leave the production loader and cache intact. Only the model is synthetic.
    fake = ModuleType("sentence_transformers")
    fake.CrossEncoder = Mock()
    predict = fake.CrossEncoder.return_value.predict
    predict.return_value = [0.1, 0.9]
    sys.modules[fake.__name__] = fake
    for _ in range(2):
        result, method = rank(enabled)
        assert method == "cross_encoder" and result[0]["content"] == "incident"
    fake.CrossEncoder.assert_called_once_with("fixture")
    assert predict.call_count == 2
    assert blocked.attempts == ["sentence_transformers"]
    print("CH-23: one synthetic model construction, two predictions")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    check()
