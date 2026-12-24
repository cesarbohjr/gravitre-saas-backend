"""Explicit Acceptance supervisor invocation; never selected by normal test discovery."""
from nexus_qa_hosted_checkpoints import requires_pg, run_manual_native_witness


@requires_pg
def test_manual_native_witness(monkeypatch):
    run_manual_native_witness(monkeypatch)
