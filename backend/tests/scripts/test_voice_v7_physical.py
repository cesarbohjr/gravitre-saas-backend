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


# ---------------------------------------------------------------- parity arms


def _all_arms(tmp_path: Path, *, skip: tuple[str, ...] = (), slow: str | None = None) -> list[tuple[str, str, str]]:
    runs = []
    for arm in v7.ASSISTANTS:
        if arm in skip:
            continue
        for dev in v7.REQUIRED_DEVICES:
            barge = [320] * 20 if arm == slow else [200] * 18 + [300, 300]
            runs.append((arm, dev, _device_file(tmp_path, f"{arm}-{dev}", barge, [450] * 5, [4000] * 5)))
    return runs


def _full_metadata(runs: list[tuple[str, str, str]]) -> list[dict[str, str]]:
    return [{"labels": Path(p).name, **{f: "x" for f in v7.METADATA_FIELDS}} for _, _, p in runs]


def test_run_argument_accepts_assistant_and_legacy_forms() -> None:
    assert v7._parse_run("chatgpt:ios-safari:c.txt") == ("chatgpt", "ios-safari", "c.txt")
    assert v7._parse_run("desktop:d.txt") == ("desktop", "d.txt")
    with pytest.raises(Exception, match="ASSISTANT:DEVICE:LABELS"):
        v7._parse_run("grok:only.txt")
    with pytest.raises(v7.LabelError, match="unknown assistant"):
        v7._normalize_run(("gemini", "desktop", "g.txt"))


def test_legacy_runs_are_gravitre_and_v7_ignores_competitor_arms(tmp_path: Path) -> None:
    legacy = [("ios-safari", _passing(tmp_path, "ios")), ("desktop", _passing(tmp_path, "desk"))]
    slow_comp = _device_file(tmp_path, "grok-slow", [900] * 20, [2000] * 5, [9000] * 5)
    report = v7.score([*legacy, ("grok", "desktop", slow_comp)], checklist=ALL_DONE)
    assert report["v7"] == "PASS", report["blockers"]
    assert report["sources"][0]["assistant"] == "gravitre"
    assert report["parity"]["tables"]["desktop"]["barge_in_stop"]["arms"]["grok"]["gate"] == "FAIL"


def test_missing_competitor_arm_is_not_run_never_parity(tmp_path: Path) -> None:
    runs = _all_arms(tmp_path, skip=("grok",))
    report = v7.score(runs, checklist=ALL_DONE, metadata=_full_metadata(runs))
    par = report["parity"]
    cell = par["tables"]["ios-safari"]["first_audible"]
    assert cell["arms"]["grok"]["status"] == "NOT_RUN"
    assert cell["gravitre_vs"]["grok"] == "NOT_COMPARABLE"
    assert par["latency_comparison"] == "INCOMPLETE"
    verdicts = [par["latency_comparison"]] + [
        v for row in par["tables"].values() for cell in row.values() for v in cell["gravitre_vs"].values()
    ]
    assert not any("PARITY" in v for v in verdicts)


def test_too_few_samples_in_a_competitor_arm_is_insufficient(tmp_path: Path) -> None:
    runs = _all_arms(tmp_path, skip=("claude",))
    few = _device_file(tmp_path, "claude-few", [200] * 19, [450] * 5, [4000] * 5)
    runs += [("claude", "ios-safari", few), ("claude", "desktop", _passing(tmp_path, "claude-desk"))]
    report = v7.score(runs, checklist=ALL_DONE, metadata=_full_metadata(runs))
    cell = report["parity"]["tables"]["ios-safari"]["barge_in_stop"]
    assert cell["arms"]["claude"]["status"] == "INSUFFICIENT_SAMPLES"
    assert cell["gravitre_vs"]["claude"] == "NOT_COMPARABLE"
    assert report["parity"]["latency_comparison"] == "INCOMPLETE"


def test_complete_arms_compare_with_the_same_gate(tmp_path: Path) -> None:
    runs = _all_arms(tmp_path)
    report = v7.score(runs, checklist=ALL_DONE, metadata=_full_metadata(runs))
    assert report["parity"]["latency_comparison"] == "GRAVITRE_AT_OR_BETTER_ON_ALL_MEASURED"
    # same gate, same minimum: every arm's p95 barge-in uses p95 with >= 20 samples
    for arm in v7.ASSISTANTS:
        assert report["parity"]["tables"]["desktop"]["barge_in_stop"]["arms"][arm]["n"] == 20

    faster_comp = _all_arms(tmp_path, slow="gravitre")
    worse = v7.score(faster_comp, checklist=ALL_DONE, metadata=_full_metadata(faster_comp))
    assert worse["parity"]["latency_comparison"] == "GRAVITRE_WORSE_ON_SOME"


def test_missing_run_metadata_keeps_the_comparison_incomplete(tmp_path: Path) -> None:
    runs = _all_arms(tmp_path)
    meta = _full_metadata(runs)
    meta[3]["app_version"] = ""
    report = v7.score(runs, checklist=ALL_DONE, metadata=meta)
    assert report["parity"]["latency_comparison"] == "INCOMPLETE"
    assert any("app_version" in gap for gap in report["parity"]["metadata_gaps"])


def test_cli_writes_markdown_tables(tmp_path: Path) -> None:
    runs = _all_arms(tmp_path, skip=("chatgpt",))
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps(_full_metadata(runs)))
    md = tmp_path / "parity.md"
    args = ["score", "--metadata", str(meta), "--markdown", str(md)]
    for arm, dev, path in runs:
        args += ["--run", f"{arm}:{dev}:{path}"]
    assert v7.main(args) == 1  # checklist missing -> V7 not met
    text = md.read_text()
    assert "## ios-safari: barge_in_stop" in text
    assert "| gravitre | chatgpt | claude | grok |" in text
    assert "NOT RUN" in text


def test_matched_script_covers_required_scenarios_for_every_arm() -> None:
    script = json.loads((_SCRIPT.parent / "voice_parity_matched_script.json").read_text())
    assert script["arms"] == list(v7.ASSISTANTS)
    kinds = {s["kind"] for s in script["scenarios"]}
    assert {"barge_in", "backchannel", "correction", "multilingual", "plan_only", "first_audible", "reconnect"} <= kinds
    by_prefix = {s["label_prefix"]: s for s in script["scenarios"] if "label_prefix" in s}
    assert by_prefix["B"]["min_trials_per_device"] >= 20
    assert by_prefix["R"]["min_trials_per_device"] >= 5
    assert all(s["prompts"] for s in script["scenarios"])
