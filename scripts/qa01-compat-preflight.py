#!/usr/bin/env python3
"""Fast, offline Core/Voice compatibility fence; not full QA or acceptance."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

# Keep node IDs explicit. Test selection must not silently narrow when a module
# is renamed, archived, skipped, or a new provider-dependent fixture appears.
CASES = (
    "tests/services/test_autonomous_worker_dispatch_boundary.py::test_worker_dispatch_preserves_autonomous_guard_to_handler_and_invoker",
    "tests/services/test_autonomous_worker_dispatch_boundary.py::test_revocation_at_shared_connector_invoke_boundary_blocks_retries",
    "tests/services/pipecat_voice/test_cognitive_llm_barge_in_and_seed.py::test_speculative_and_confirmed_turn_share_one_durable_load",
    "tests/services/pipecat_voice/test_cognitive_llm_barge_in_and_seed.py::test_seed_refresh_window_does_not_hide_later_text_turn",
    "tests/services/pipecat_voice/test_cognitive_llm_turn_trace.py::test_one_turn_reaches_the_trace_with_brain_marks_tier_and_turn_id",
    "tests/services/pipecat_voice/test_reconnect_and_approval_contract.py::test_cancelled_voice_approval_replay_cannot_claim_execution_or_completion",
    "tests/services/pipecat_voice/test_reconnect_and_approval_contract.py::test_uncertain_recovery_replay_never_promotes_to_success",
    "tests/services/pipecat_voice/test_voice_unsolicited_turns.py::test_gate_is_wired_ahead_of_every_transcript_reader_and_silence_is_never_answered",
)
BACKEND = Path(__file__).resolve().parent.parent / "backend"


def validate_report(report: Path) -> None:
    cases = list(ET.parse(report).getroot().iter("testcase"))
    expected = {(path.removesuffix(".py").replace("/", "."), name)
                for path, name in (node.split("::") for node in CASES)}
    actual = {(case.get("classname"), case.get("name")) for case in cases}
    if len(cases) != len(expected) or actual != expected:
        raise ValueError("compatibility preflight changed its exact case inventory")
    if any(c.find(tag) is not None for c in cases for tag in ("error", "failure", "skipped")):
        raise ValueError("compatibility preflight had an error, failure or skip")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit", type=Path, required=True)
    args = parser.parse_args()
    report = args.junit.resolve()
    # Use a dedicated path; never accept evidence from an earlier attempt.
    if report.exists():
        parser.error("use a new JUnit output path")
    report.parent.mkdir(parents=True, exist_ok=True)
    argv = [sys.executable, "-m", "pytest", "-p", "tests.offline_network", "-q",
            "--junitxml", str(report), *CASES]
    try:
        run = subprocess.run(argv, cwd=BACKEND, timeout=120, check=False)
        if run.returncode:
            return 1
        validate_report(report)
    except (ValueError, OSError, ET.ParseError, subprocess.TimeoutExpired) as exc:
        print(f"Preflight not verified: {exc}", file=sys.stderr)
        return 1
    print(f"Verified {len(CASES)} exact compatibility cases, zero skips")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
