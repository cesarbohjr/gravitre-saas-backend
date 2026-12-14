"""V7 physical Voice acceptance: draft labels from a recording, score reviewed labels.

V7 is measured on real devices, with live providers and a person speaking. The
source of truth is an independent recording (a separate recorder, not the
device under test) that captures both the person and the device's speaker.

Two steps:

    # 1. Draft labels from the recording (stereo: ch0 = person's mic, ch1 = mic at
    #    the device speaker). Every draft label carries "?" and must be reviewed.
    python scripts/voice_v7_physical.py propose rec.wav --out rec.labels.txt

    # 2. After review in Audacity (labels renamed B1/R1/P1, "?" removed), score.
    python scripts/voice_v7_physical.py score \
        --run ios-safari:ios.labels.txt --run desktop:desktop.labels.txt \
        --checklist checklist.json --build-sha <sha> --out v7-report.json

Matched parity arms (same gates, same minimum samples) use ASSISTANT:DEVICE:LABELS,
with ASSISTANT one of gravitre, chatgpt, claude, grok. DEVICE:LABELS still means a
Gravitre run. The V7 verdict is computed from Gravitre runs only; competitor
arms feed the side-by-side "parity" section, where an arm with no runs is
NOT_RUN and one with too few samples is INSUFFICIENT_SAMPLES, never parity:

    python scripts/voice_v7_physical.py score \
        --run gravitre:ios-safari:g-ios.txt --run chatgpt:ios-safari:c-ios.txt \
        --metadata runs.json --markdown parity.md --out report.json

Label format: Audacity label export, one "start<TAB>end<TAB>label" per line, in
seconds. The scored labels are point labels:

    B<k> user_onset     B<k> audible_stop    barge-in: person starts speaking over
                                             the assistant -> assistant audio stops
    R<k> user_end       R<k> first_audible   person stops -> first meaningful
                                             audible assistant speech
    P<k> request_end    P<k> plan_audible    plan-only request ends -> plan audible

Gates (Gravitre Voice audit, V7), per device class:
    barge-in            p95 <= 300 ms   (needs >= 20 trials)
    first audible       p50 <= 500 ms   (needs >= 5 trials)
    plan-only           p50 <= 5000 ms  (needs >= 5 trials)

The score is a measurement on human-reviewed labels, not a certificate.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import wave
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.turn_latency_trace import (
    PERCENTILE_MIN_SAMPLES,
    _percentile,
)

SCHEMA = "gravitre.voice-v7-physical.v1"

# metric -> (start label, end label, percentile, limit ms)
METRICS: dict[str, tuple[str, str, str, float]] = {
    "barge_in_stop": ("user_onset", "audible_stop", "p95", 300.0),
    "first_audible": ("user_end", "first_audible", "p50", 500.0),
    "plan_only": ("request_end", "plan_audible", "p50", 5000.0),
}
PREFIX_METRIC = {"B": "barge_in_stop", "R": "first_audible", "P": "plan_only"}
REQUIRED_DEVICES = ("ios-safari", "desktop")
ASSISTANTS = ("gravitre", "chatgpt", "claude", "grok")
COMPETITORS = ASSISTANTS[1:]
# Recorded per run so a comparison names exactly what was compared.
METADATA_FIELDS = ("product", "mode", "app_version", "date", "device", "network", "language")
CHECKLIST_ITEMS = (
    "five_consecutive_natural_exchanges",
    "ios_safari_20_minute_session",
    "desktop_20_minute_session",
    "correction",
    "approval",
    "reconnect",
    "acoustic_stressors",
)
# A plausible human labelling ceiling; anything longer is a mislabel, not a turn.
MAX_INTERVAL_MS = 60_000.0

LABEL_RE = re.compile(r"^([BRP])(\d+)\s+([a-z_]+)$")


class LabelError(ValueError):
    pass


# ---------------------------------------------------------------- propose


def _frame_db(samples: Any, rate: int, frame_ms: int) -> Any:
    import numpy as np

    n = max(1, int(rate * frame_ms / 1000))
    usable = (len(samples) // n) * n
    if usable == 0:
        return np.zeros(0)
    frames = samples[:usable].reshape(-1, n).astype(np.float64)
    rms = np.sqrt(np.mean(frames * frames, axis=1)) + 1e-9
    return 20.0 * np.log10(rms / 32768.0)


def _segments(active: Any, frame_s: float, hang_frames: int, min_frames: int) -> list[tuple[float, float]]:
    out: list[list[int]] = []
    for i, on in enumerate(active):
        if not on:
            continue
        if out and i - out[-1][1] <= hang_frames + 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return [
        (round(a * frame_s, 3), round((b + 1) * frame_s, 3))
        for a, b in out
        if b - a + 1 >= min_frames
    ]


def read_wav(path: Path) -> tuple[int, list[Any]]:
    import numpy as np

    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise LabelError("recording must be 16-bit PCM WAV")
        rate, channels = w.getframerate(), w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    if channels not in (1, 2):
        raise LabelError("recording must be mono or stereo")
    return rate, [data[c::channels] for c in range(channels)]


def propose(path: Path, *, frame_ms: int = 10, above_floor_db: float = 15.0,
            hang_ms: int = 200, min_ms: int = 120) -> list[tuple[float, float, str]]:
    """Draft labels. Speech regions per channel, then candidate trial points.

    Channel 0 is the person's mic, channel 1 the mic at the device speaker. A
    mono recording yields unattributed speech regions only. Every label carries
    "?": the scorer refuses unreviewed drafts.
    """
    import numpy as np

    rate, chans = read_wav(path)
    frame_s = frame_ms / 1000.0
    hang, min_frames = hang_ms // frame_ms, max(1, min_ms // frame_ms)
    regions: list[list[tuple[float, float]]] = []
    for ch in chans:
        db = _frame_db(ch, rate, frame_ms)
        if db.size == 0:
            regions.append([])
            continue
        floor = float(np.percentile(db, 10))
        regions.append(_segments(db > floor + above_floor_db, frame_s, hang, min_frames))

    labels: list[tuple[float, float, str]] = []
    if len(regions) == 1:
        labels += [(a, b, "speech?") for a, b in regions[0]]
        return sorted(labels)
    user, device = regions[0], regions[1]
    labels += [(a, b, "user? speech") for a, b in user]
    labels += [(a, b, "assistant? speech") for a, b in device]
    for ua, ub in user:
        talking = [(da, db_) for da, db_ in device if da < ua < db_]
        if talking:
            labels += [(ua, ua, "B? user_onset"), (talking[0][1], talking[0][1], "B? audible_stop")]
            continue
        nxt = [da for da, _ in device if da >= ub]
        if nxt:
            labels += [(ub, ub, "R? user_end"), (nxt[0], nxt[0], "R? first_audible")]
    return sorted(labels)


def write_labels(labels: list[tuple[float, float, str]], out: Path) -> None:
    out.write_text("".join(f"{a:.3f}\t{b:.3f}\t{t}\n" for a, b, t in labels))


# ---------------------------------------------------------------- score


def parse_labels(text: str, source: str = "labels") -> dict[str, list[float]]:
    """Reviewed labels -> {metric: [interval_ms, ...]}. Any defect is an error.

    A trial is never silently dropped: a missing or duplicated point, an
    unreviewed draft, an end before its start or an implausible interval fails
    the whole file, so a score always covers every labelled trial.
    """
    points: dict[tuple[str, int], dict[str, float]] = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            raise LabelError(f"{source}:{lineno}: expected start<TAB>end<TAB>label")
        name = parts[2].strip()
        if name.endswith("speech"):
            continue  # speech regions are context only; they are never scored
        if "?" in name:
            raise LabelError(f"{source}:{lineno}: unreviewed draft label {name!r}")
        m = LABEL_RE.match(name)
        if not m:
            raise LabelError(f"{source}:{lineno}: unknown label {name!r}")
        prefix, k, point = m.group(1), int(m.group(2)), m.group(3)
        metric = PREFIX_METRIC[prefix]
        start_name, end_name = METRICS[metric][:2]
        if point not in (start_name, end_name):
            raise LabelError(f"{source}:{lineno}: {prefix} trials use {start_name}/{end_name}, not {point!r}")
        trial = points.setdefault((prefix, k), {})
        if point in trial:
            raise LabelError(f"{source}:{lineno}: duplicate {prefix}{k} {point}")
        try:
            trial[point] = float(parts[0])
        except ValueError as exc:
            raise LabelError(f"{source}:{lineno}: bad time {parts[0]!r}") from exc

    out: dict[str, list[float]] = {m: [] for m in METRICS}
    for (prefix, k), trial in sorted(points.items()):
        metric = PREFIX_METRIC[prefix]
        start_name, end_name = METRICS[metric][:2]
        missing = [p for p in (start_name, end_name) if p not in trial]
        if missing:
            raise LabelError(f"{source}: {prefix}{k} is missing {', '.join(missing)}")
        ms = round((trial[end_name] - trial[start_name]) * 1000.0, 1)
        if ms < 0:
            raise LabelError(f"{source}: {prefix}{k} ends before it starts ({ms} ms)")
        if ms > MAX_INTERVAL_MS:
            raise LabelError(f"{source}: {prefix}{k} is {ms} ms, longer than any plausible turn")
        out[metric].append(ms)
    return out


def gate(values: list[float], pct_name: str, limit: float) -> dict[str, Any]:
    need = int(PERCENTILE_MIN_SAMPLES[pct_name])
    ordered = sorted(values)
    result: dict[str, Any] = {
        "n": len(ordered), "percentile": pct_name, "limit_ms": limit, "min_samples": need,
        "p50_ms": round(_percentile(ordered, 50), 1) if ordered else None,
        "p95_ms": round(_percentile(ordered, 95), 1) if len(ordered) >= PERCENTILE_MIN_SAMPLES["p95"] else None,
        "max_ms": ordered[-1] if ordered else None,
    }
    if len(ordered) < need:
        result.update(value_ms=None, verdict="INSUFFICIENT_SAMPLES")
    else:
        value = round(_percentile(ordered, float(pct_name[1:])), 1)
        result.update(value_ms=value, verdict="PASS" if value <= limit else "FAIL")
    return result


def _normalize_run(run: tuple[str, ...]) -> tuple[str, str, str]:
    if len(run) == 2:
        return ("gravitre", run[0], run[1])
    if len(run) == 3:
        assistant = run[0]
        if assistant not in ASSISTANTS:
            raise LabelError(f"unknown assistant {assistant!r}; use one of {', '.join(ASSISTANTS)}")
        return (assistant, run[1], run[2])
    raise LabelError("a run is (device, labels) or (assistant, device, labels)")


def _arm_cell(res: dict[str, Any] | None) -> dict[str, Any]:
    """One assistant's result for one device class and metric."""
    if res is None:
        return {"status": "NOT_RUN", "n": 0, "value_ms": None, "gate": None}
    if res["verdict"] == "INSUFFICIENT_SAMPLES":
        return {"status": "INSUFFICIENT_SAMPLES", "n": res["n"], "value_ms": None, "gate": None,
                "min_samples": res["min_samples"]}
    return {"status": "MEASURED", "n": res["n"], "value_ms": res["value_ms"], "gate": res["verdict"],
            "p50_ms": res["p50_ms"], "p95_ms": res["p95_ms"]}


def _metadata_for(metadata: list[dict[str, Any]], labels_name: str) -> dict[str, Any]:
    for entry in metadata:
        if Path(str(entry.get("labels", ""))).name == labels_name:
            return {f: entry.get(f) for f in METADATA_FIELDS}
    return {f: None for f in METADATA_FIELDS}


def parity_section(by_arm: dict[str, dict[str, dict[str, Any]]],
                   sources: list[dict[str, Any]]) -> dict[str, Any]:
    """Side-by-side arms per device class and metric. Never declares parity.

    A comparison is made only where Gravitre and the competitor are both
    MEASURED; anything else is NOT_COMPARABLE. The latency verdict is at most
    "GRAVITRE_AT_OR_BETTER_ON_ALL_MEASURED" and only when every competitor arm is
    measured on every required device and metric with complete run metadata;
    conversational parity additionally needs the blind ratings and the matched
    script, which this section does not cover.
    """
    devices = sorted(set(REQUIRED_DEVICES) | {d for arm in by_arm.values() for d in arm})
    tables: dict[str, dict[str, Any]] = {}
    incomplete: list[str] = []
    worse: list[str] = []
    for dev in devices:
        tables[dev] = {}
        for metric in METRICS:
            arms = {a: _arm_cell(by_arm.get(a, {}).get(dev, {}).get(metric)) for a in ASSISTANTS}
            g = arms["gravitre"]
            comparison: dict[str, str] = {}
            for comp in COMPETITORS:
                c = arms[comp]
                if g["status"] != "MEASURED" or c["status"] != "MEASURED":
                    comparison[comp] = "NOT_COMPARABLE"
                    if dev in REQUIRED_DEVICES:
                        incomplete.append(f"{dev} {metric}: gravitre {g['status']}, {comp} {c['status']}")
                elif g["value_ms"] <= c["value_ms"]:
                    comparison[comp] = "GRAVITRE_AT_OR_BETTER"
                else:
                    comparison[comp] = "GRAVITRE_WORSE"
                    worse.append(f"{dev} {metric}: gravitre {g['value_ms']} ms > {comp} {c['value_ms']} ms")
            tables[dev][metric] = {"percentile": METRICS[metric][2], "limit_ms": METRICS[metric][3],
                                   "arms": arms, "gravitre_vs": comparison}
    metadata_gaps = [
        f"{src['assistant']} {src['device']} {src['labels']}: missing {', '.join(missing)}"
        for src in sources
        if (missing := [f for f in METADATA_FIELDS if not src["metadata"].get(f)])
    ]
    if incomplete or metadata_gaps:
        verdict = "INCOMPLETE"
    elif worse:
        verdict = "GRAVITRE_WORSE_ON_SOME"
    else:
        verdict = "GRAVITRE_AT_OR_BETTER_ON_ALL_MEASURED"
    return {
        "latency_comparison": verdict,
        "tables": tables,
        "incomplete": sorted(set(incomplete)),
        "gravitre_worse": worse,
        "metadata_gaps": metadata_gaps,
        "not_parity_alone": (
            "Latency is one input. Conversational parity also needs blind human ratings "
            "(voice_parity_blind.py) on the matched script, for every arm."
        ),
    }


def score(runs: list[tuple[str, ...]], *, checklist: dict[str, Any] | None = None,
          build_sha: str | None = None, operator: str | None = None,
          metadata: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    by_arm: dict[str, dict[str, dict[str, list[float]]]] = {}
    sources: list[dict[str, Any]] = []
    for run in runs:
        assistant, device, path = _normalize_run(tuple(run))
        parsed = parse_labels(Path(path).read_text(), source=path)
        agg = by_arm.setdefault(assistant, {}).setdefault(device, {m: [] for m in METRICS})
        for metric, vals in parsed.items():
            agg[metric].extend(vals)
        name = Path(path).name
        sources.append({"assistant": assistant, "device": device, "labels": name,
                        "metadata": _metadata_for(metadata or [], name)})

    gated = {
        arm: {
            dev: {metric: gate(vals, METRICS[metric][2], METRICS[metric][3]) for metric, vals in agg.items()}
            for dev, agg in devs.items()
        }
        for arm, devs in by_arm.items()
    }
    devices = gated.get("gravitre", {})
    blockers: list[str] = []
    for dev in REQUIRED_DEVICES:
        if dev not in devices:
            blockers.append(f"no {dev} run")
            continue
        for metric, res in devices[dev].items():
            if res["verdict"] != "PASS":
                blockers.append(f"{dev} {metric}: {res['verdict']}")

    checklist = checklist or {}
    items = {name: bool(checklist.get(name) is True) for name in CHECKLIST_ITEMS}
    blockers += [f"checklist: {name} not done" for name, ok in items.items() if not ok]
    reviewer = str(checklist.get("independent_reviewer") or "").strip()
    if not reviewer:
        blockers.append("checklist: no independent reviewer")
    elif operator and reviewer.casefold() == operator.strip().casefold():
        blockers.append("checklist: the reviewer is the operator")

    latency_ok = not any(not b.startswith("checklist") for b in blockers)
    return {
        "schema": SCHEMA,
        "build_sha": build_sha,
        "operator": operator,
        "sources": sources,
        "devices": devices,
        "checklist": {**items, "independent_reviewer": reviewer or None,
                      "notes": checklist.get("notes")},
        "latency_gates": "PASS" if latency_ok else "NOT_MET",
        "v7": "PASS" if not blockers else "NOT_MET",
        "blockers": blockers,
        "parity": parity_section(gated, sources),
        "limits": {
            "human_labelled_points": True,
            "labelling_resolution_ms": "about 10-20 (reviewer placement on the waveform)",
            "not_a_certificate": True,
        },
    }


def _fmt_cell(cell: dict[str, Any]) -> str:
    if cell["status"] == "NOT_RUN":
        return "NOT RUN"
    if cell["status"] == "INSUFFICIENT_SAMPLES":
        return f"INSUFFICIENT (n={cell['n']}/{cell['min_samples']})"
    return f"{cell['value_ms']} ms {cell['gate']} (n={cell['n']})"


def render_markdown(report: dict[str, Any]) -> str:
    par = report["parity"]
    lines = [f"# Voice V7 and parity latency, build {report.get('build_sha') or 'unknown'}", "",
             f"V7 (Gravitre only): **{report['v7']}**. Latency comparison: **{par['latency_comparison']}**.",
             "Human-labelled measurement, not a certificate. NOT RUN and INSUFFICIENT are never parity.", ""]
    for dev, metrics in par["tables"].items():
        for metric, row in metrics.items():
            lines += [f"## {dev}: {metric} ({row['percentile']} <= {row['limit_ms']:g} ms)", "",
                      "| " + " | ".join(ASSISTANTS) + " |", "|" + "---|" * len(ASSISTANTS),
                      "| " + " | ".join(_fmt_cell(row["arms"][a]) for a in ASSISTANTS) + " |", "",
                      "Gravitre vs: " + ", ".join(f"{c} {v}" for c, v in row["gravitre_vs"].items()), ""]
    lines += ["## Runs", "", "| assistant | device | labels | " + " | ".join(METADATA_FIELDS) + " |",
              "|" + "---|" * (3 + len(METADATA_FIELDS))]
    for src in report["sources"]:
        meta = [str(src["metadata"].get(f) or "MISSING") for f in METADATA_FIELDS]
        lines.append(f"| {src['assistant']} | {src['device']} | {src['labels']} | " + " | ".join(meta) + " |")
    if par["metadata_gaps"]:
        lines += ["", "Metadata gaps: " + "; ".join(par["metadata_gaps"])]
    lines += ["", par["not_parity_alone"], ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- cli


def _parse_run(value: str) -> tuple[str, ...]:
    head, sep, rest = value.partition(":")
    if head in ASSISTANTS:
        device, sep2, path = rest.partition(":")
        if not sep or not sep2 or not device or not path:
            raise argparse.ArgumentTypeError("use ASSISTANT:DEVICE:LABELS, e.g. chatgpt:desktop:c.txt")
        return head, device, path
    if not sep or not head or not rest:
        raise argparse.ArgumentTypeError(
            "use DEVICE:LABELS (Gravitre) or ASSISTANT:DEVICE:LABELS, e.g. claude:ios-safari:c.txt")
    return head, rest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("propose", help="draft labels from a WAV recording")
    p.add_argument("wav", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--above-floor-db", type=float, default=15.0)
    s = sub.add_parser("score", help="score reviewed label files")
    s.add_argument("--run", type=_parse_run, action="append", required=True)
    s.add_argument("--checklist", type=Path)
    s.add_argument("--build-sha")
    s.add_argument("--operator")
    s.add_argument("--metadata", type=Path, help="JSON list of run metadata, keyed by labels file name")
    s.add_argument("--markdown", type=Path, help="write the side-by-side tables as markdown")
    s.add_argument("--out", type=Path)
    args = ap.parse_args(argv)

    try:
        if args.cmd == "propose":
            labels = propose(args.wav, above_floor_db=args.above_floor_db)
            write_labels(labels, args.out)
            print(f"{len(labels)} draft labels -> {args.out} (review every one; remove '?')")
            return 0
        checklist = json.loads(args.checklist.read_text()) if args.checklist else None
        metadata = json.loads(args.metadata.read_text()) if args.metadata else None
        if metadata is not None and not isinstance(metadata, list):
            raise LabelError("--metadata must be a JSON list of run entries")
        report = score(args.run, checklist=checklist, build_sha=args.build_sha, operator=args.operator,
                       metadata=metadata)
    except LabelError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2)
    if args.out:
        args.out.write_text(text + "\n")
    if args.markdown:
        args.markdown.write_text(render_markdown(report))
    print(text)
    return 0 if report["v7"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
