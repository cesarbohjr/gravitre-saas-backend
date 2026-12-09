"""Pin live processor composition: no non-Flux speculation or interim warming."""
import ast
import inspect
from app.services.pipecat_voice.pipeline import build_pipecat_voice_task


def test_live_speculation_is_flux_only_and_generation_only():
    tree = ast.parse(inspect.getsource(build_pipecat_voice_task))
    assignments = [
        n.value for n in ast.walk(tree)
        if isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "speculative" for t in n.targets
        )
    ]
    assert len(assignments) == 1
    expr = assignments[0]
    assert isinstance(expr, ast.IfExp)
    assert isinstance(expr.test, ast.Name) and expr.test.id == "use_flux"
    assert isinstance(expr.orelse, ast.Constant) and expr.orelse.value is None
    assert isinstance(expr.body, ast.Call)
    assert any(
        k.arg == "interim_cache_warming" and isinstance(k.value, ast.Constant) and k.value.value is False
        for k in expr.body.keywords
    )
