"""V7 physical scorer: draft labels from a two-mic recording, strict scoring."""
from __future__ import annotations

import importlib.util
import json
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "voice_v7_physical.py"
_spec = importlib.util.spec_from_file_location("voice_v7_physical", _SCRIPT)
assert _spec and _spec.loader
v7 = importlib.util.module_from_spec(_spec)
sys.modules["voice_v7_physical"] = v7
_spec.loader.exec_module(v7)

RATE = 16000
ALL_DONE = {name: True for name in v7.CHECKLIST_ITEMS} | {"independent_reviewer": "Reviewer B"}


def _tone(seconds: float, freq: float, amp: float) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return amp * np.sin(2 * np.pi * freq * t)


def _write_stereo(path: Path, user: np.ndarray, device: np.ndarray) -> None:
    rng = np.random.default_rng(7)
    n = max(len(user), len(device))
    chans = []
    for sig in (user, device):
        padded = np.zeros(n)
        padded[: len(sig)] = sig
        chans.append(padded + rng.normal(0, 20, n))  # room noise floor
    inter = np.stack(chans, axis=1).clip(-32767, 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(inter.tobytes())


def _place(total: float, spans: list[tuple[float, float]], freq: float) -> np.ndarray:
    out = np.zeros(int(total * RATE))
    for a, b in spans:
        seg = _tone(b - a, freq, 8000)
        out[int(a * RATE): int(a * RATE) + len(seg)] = seg
    return out


def test_propose_drafts_a_response_and_a_barge_in(tmp_path: Path) -> None:
    # Person speaks 1.0-2.0 s; assistant answers 2.4-5.0 s; person cuts in at
    # 4.0 s and the assistant stops at 4.25 s (it was meant to run to 5.0 s).
    user = _place(7.0, [(1.0, 2.0), (4.0, 5.5)], 220)
    device = _place(7.0, [(2.4, 4.25)], 600)
    wav = tmp_path / "rec.wav"
    _write_stereo(wav, user, device)

    labels = v7.propose(wav)
    points = {t: a for a, _, t in labels if t[0] in "BR"}
    assert points["R? user_end"] == pytest.approx(2.0, abs=0.03)
    assert points["R? first_audible"] == pytest.approx(2.4, abs=0.03)
    assert points["B? user_onset"] == pytest.approx(4.0, abs=0.03)
    assert points["B? audible_stop"] == pytest.approx(4.25, abs=0.03)
    assert all("?" in t for _, _, t in labels)


def test_unreviewed_draft_labels_are_refused(tmp_path: Path) -> None:
    with pytest.raises(v7.LabelError, match="unreviewed"):
        v7.parse_labels("2.000\t2.000\tR? user_end\n")


def test_draft_speech_regions_are_ignored_not_scored() -> None:
    text = "1.0\t2.0\tuser? speech\n2.0\t2.0\tR1 user_end\n2.4\t2.4\tR1 first_audible\n"
    assert v7.parse_labels(text)["first_audible"] == [400.0]


def _labels(prefix: str, start: str, end: str, values_ms: list[float]) -> str:
    rows, t = [], 10.0
    for k, ms in enumerate(values_ms, 1):
        rows.append(f"{t:.3f}\t{t:.3f}\t{prefix}{k} {start}")
        rows.append(f"{t + ms / 1000:.3f}\t{t + ms / 1000:.3f}\t{prefix}{k} {end}")
        t += 30
    return "\n".join(rows) + "\n"


def _device_file(tmp_path: Path, name: str, barge: list[float], first: list[float], plan: list[float]) -> str:
    path = tmp_path / f"{name}.txt"
    path.write_text(
        _labels("B", "user_onset", "audible_stop", barge)
        + _labels("R", "user_end", "first_audible", first)
        + _labels("P", "request_end", "plan_audible", plan)
    )
    return str(path)


def _passing(tmp_path: Path, name: str) -> str:
    return _device_file(tmp_path, name, [200] * 18 + [300, 300], [450] * 5, [4000] * 5)


def test_all_gates_and_checklist_pass(tmp_path: Path) -> None:
    report = v7.score(
        [("ios-safari", _passing(tmp_path, "ios")), ("desktop", _passing(tmp_path, "desk"))],
        checklist=ALL_DONE, build_sha="abc", operator="Operator A",
    )
    assert report["v7"] == "PASS", report["blockers"]
    barge = report["devices"]["ios-safari"]["barge_in_stop"]
    assert barge["value_ms"] == 300.0 and barge["verdict"] == "PASS"  # limit is inclusive


def test_a_slow_p95_fails_the_device(tmp_path: Path) -> None:
    slow = _device_file(tmp_path, "slow", [200] * 18 + [320, 340], [450] * 5, [4000] * 5)
    report = v7.score([("ios-safari", slow), ("desktop", _passing(tmp_path, "desk"))], checklist=ALL_DONE)
    assert report["devices"]["ios-safari"]["barge_in_stop"]["verdict"] == "FAIL"
    assert report["v7"] == "NOT_MET"
    assert "ios-safari barge_in_stop: FAIL" in report["blockers"]


def test_too_few_barge_ins_is_not_a_pass(tmp_path: Path) -> None:
    few = _device_file(tmp_path, "few", [100] * 19, [450] * 5, [4000] * 5)
    report = v7.score([("ios-safari", few), ("desktop", _passing(tmp_path, "desk"))], checklist=ALL_DONE)
    assert report["devices"]["ios-safari"]["barge_in_stop"]["verdict"] == "INSUFFICIENT_SAMPLES"
    assert report["latency_gates"] == "NOT_MET"


def test_both_device_classes_are_required(tmp_path: Path) -> None:
    report = v7.score([("desktop", _passing(tmp_path, "desk"))], checklist=ALL_DONE)
    assert "no ios-safari run" in report["blockers"]
    assert report["v7"] == "NOT_MET"


def test_latency_alone_is_not_v7(tmp_path: Path) -> None:
    runs = [("ios-safari", _passing(tmp_path, "ios")), ("desktop", _passing(tmp_path, "desk"))]
    report = v7.score(runs, checklist={**ALL_DONE, "reconnect": False})
    assert report["latency_gates"] == "PASS"
    assert report["v7"] == "NOT_MET"
    assert "checklist: reconnect not done" in report["blockers"]

    self_reviewed = v7.score(runs, checklist={**ALL_DONE, "independent_reviewer": "Operator A"},
                             operator="operator a")
    assert "checklist: the reviewer is the operator" in self_reviewed["blockers"]


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("1.0\t1.0\tB1 user_onset\n", "missing audible_stop"),
        ("1.0\t1.0\tB1 user_onset\n1.1\t1.1\tB1 user_onset\n", "duplicate"),
        ("2.0\t2.0\tR1 user_end\n1.5\t1.5\tR1 first_audible\n", "ends before"),
        ("1.0\t1.0\tR1 audible_stop\n", "R trials use"),
        ("1.0\t1.0\tR1 user_end\n99.0\t99.0\tR1 first_audible\n", "plausible"),
        ("1.0\t1.0\tZ1 thing\n", "unknown label"),
    ],
)
def test_defective_labels_fail_the_file(text: str, match: str) -> None:
    with pytest.raises(v7.LabelError, match=match):
        v7.parse_labels(text)


def test_cli_writes_report_and_exit_code(tmp_path: Path) -> None:
    out = tmp_path / "report.json"
    checklist = tmp_path / "checklist.json"
    checklist.write_text(json.dumps(ALL_DONE))
    rc = v7.main([
        "score", "--run", f"ios-safari:{_passing(tmp_path, 'ios')}",
        "--run", f"desktop:{_passing(tmp_path, 'desk')}",
        "--checklist", str(checklist), "--out", str(out),
    ])
    assert rc == 0
    assert json.loads(out.read_text())["schema"] == v7.SCHEMA
    assert v7.main(["score", "--run", f"desktop:{_passing(tmp_path, 'd2')}"]) == 1
