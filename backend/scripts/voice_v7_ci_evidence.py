"""CI intake for the existing V7 scorer; never synthesize or certify acoustic evidence.

An owner-operated hardware rig captures the two sessions outside the CI process.
Only reviewed point labels and capture metadata are admitted. Recordings stay
on the rig; their digests are recorded for independent review, not reconstructed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile

import voice_v7_physical as physical

HEX40 = re.compile(r"[0-9a-f]{40}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
PACKET_SCHEMA = "gravitre.voice-v7-capture.v1"
MAX_PACKET_FILE = 256_000
DEVICE_LABELS = {"ios-safari": "ios.labels.txt", "desktop": "desktop.labels.txt"}
DEVICE_BROWSERS = {"ios-safari": {"Safari"}, "desktop": {"Safari", "Chrome"}}


class EvidenceError(ValueError):
    """Only fixed diagnostic codes may leave the rig."""


def need(ok: bool, code: str) -> None:
    if not ok:
        raise EvidenceError(code)


def load_file(root: Path, name: str) -> bytes:
    p = root / name
    need(p.is_file() and not p.is_symlink(), "packet_file_missing_or_symlink")
    need(0 < p.stat().st_size <= MAX_PACKET_FILE, "packet_file_size")
    return p.read_bytes()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def valid_sha(value, pattern) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def evaluate(root: Path, *, candidate: str, tree: str) -> dict:
    need(valid_sha(candidate, HEX40) and valid_sha(tree, HEX40), "invalid_git_pin")
    need(root.is_dir() and not root.is_symlink(), "packet_directory_missing_or_symlink")
    manifest_bytes = load_file(root, "capture-manifest.json")
    checklist_bytes = load_file(root, "checklist.json")
    manifest = json.loads(manifest_bytes)
    checklist = json.loads(checklist_bytes)
    need(isinstance(manifest, dict) and isinstance(checklist, dict), "invalid_packet_json")
    need(manifest.get("schema") == PACKET_SCHEMA, "wrong_capture_schema")
    need(manifest.get("candidate") == candidate and manifest.get("tree") == tree, "capture_pin_mismatch")
    need(manifest.get("capture_kind") == "independent_acoustic_recording", "not_acoustic_capture")
    operator = manifest.get("operator")
    reviewer = checklist.get("independent_reviewer")
    need(isinstance(operator, str) and bool(operator.strip()) and isinstance(reviewer, str)
         and bool(reviewer.strip()) and operator.strip().casefold() != reviewer.strip().casefold(),
         "operator_or_distinct_reviewer_missing")
    devices = manifest.get("devices")
    need(isinstance(devices, dict) and set(devices) == set(DEVICE_LABELS), "required_device_classes_missing")
    verified_label_bytes, recordings, labels = {}, {}, {}
    for device, filename in DEVICE_LABELS.items():
        info = devices[device]
        need(isinstance(info, dict), "invalid_device_metadata")
        need(info.get("health_sha") == candidate, "device_health_pin_mismatch")
        need(info.get("browser") in DEVICE_BROWSERS[device], "unexpected_device_browser")
        need(isinstance(info.get("device_model"), str) and bool(info["device_model"].strip()), "device_model_missing")
        need(info.get("independent_recorder") is True and info.get("speaker_audible") is True,
             "physical_recording_declaration_missing")
        need(info.get("sample_width_bits") == 16 and type(info.get("sample_rate_hz")) is int
             and info["sample_rate_hz"] >= 16000, "recording_format_invalid")
        duration = info.get("recording_duration_seconds")
        need(type(duration) in (int, float) and 1200 <= duration <= 14400, "physical_session_duration_invalid")
        rec_hash = info.get("recording_sha256")
        need(valid_sha(rec_hash, HEX64), "recording_digest_missing")
        label_bytes = load_file(root, filename)
        label_hash = digest(label_bytes)
        need(info.get("labels_sha256") == label_hash, "label_digest_mismatch")
        # Reject out-of-recording labels before giving the real scorer the
        # exact same immutable bytes. The scorer owns all trial/percentile rules.
        for line in label_bytes.decode("utf-8").splitlines():
            if not line.strip():
                continue
            columns = line.split("\t")
            if len(columns) >= 2:
                need(all(0 <= float(v) <= duration for v in columns[:2]), "label_outside_recording")
        recordings[device], labels[device] = rec_hash, label_hash
        verified_label_bytes[device] = label_bytes
    need(len(set(recordings.values())) == 2, "recording_reused_across_devices")
    need(len(set(labels.values())) == 2, "labels_reused_across_devices")

    # The production scorer remains the only threshold oracle.
    with tempfile.TemporaryDirectory(prefix="voice-v7-reviewed-") as tmp:
        runs = []
        for device, filename in DEVICE_LABELS.items():
            path = Path(tmp) / filename
            path.write_bytes(verified_label_bytes[device])
            runs.append((device, str(path)))
        result = physical.score(runs, checklist=checklist, build_sha=candidate, operator=operator)
    # No recordings, raw labels, identity names, provider payloads or notes in
    # this report. The operator/reviewer retain the original private packet.
    return {
        "candidate": candidate, "tree": tree,
        "capture_manifest_sha256": digest(manifest_bytes),
        "checklist_sha256": digest(checklist_bytes), "labels_sha256": labels,
        "recording_sha256": recordings, "measurements": result["devices"],
        "declared_independent_reviewer_distinct": True,
        "latency_gates": result["latency_gates"], "v7_score": result["v7"],
        "independent_acceptance_required": True, "physical_certified": False,
        "m1_certified": False,
        "scope": "CI arithmetic and provenance intake; physical provenance and independent reviewer must be verified",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--tree", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = evaluate(args.packet, candidate=args.candidate, tree=args.tree)
    except (ValueError, TypeError, KeyError, OSError, UnicodeError) as exc:
        report = {"candidate": args.candidate, "tree": args.tree,
                  "blocker": str(exc) if isinstance(exc, EvidenceError) else "invalid_or_unavailable_packet",
                  "v7_score": "NOT_RUN", "physical_certified": False,
                  "m1_certified": False}
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return 0 if report.get("v7_score") == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
