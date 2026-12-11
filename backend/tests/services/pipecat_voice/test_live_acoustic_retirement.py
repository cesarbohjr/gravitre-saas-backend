"""Live voice must not instantiate the retired acoustic observation stage."""
import ast
import inspect

from app.services.pipecat_voice.pipeline import build_pipecat_voice_task


def test_live_builder_does_not_construct_acoustic_tap():
    tree = ast.parse(inspect.getsource(build_pipecat_voice_task))
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert not {"AcousticTapProcessor", "schedule_acoustic_analysis"} & (names | attributes)
