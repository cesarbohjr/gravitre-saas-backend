"""Blind human ratings for matched Voice parity clips (Gravitre, ChatGPT, Claude, Grok).

Raters score anonymised clips; they never see which assistant produced a clip.
The clip-to-assistant key is written to a separate file that the operator keeps
and raters do not receive.

    # 1. Operator: anonymise the private clip list. Writes the rater sheet, the
    #    private key, and (optionally) copies each clip to <clip_id>.<ext>.
    python scripts/voice_parity_blind.py assign --clips clips.csv \\
        --sheet rater-sheet.csv --key private-key.json --copy-to blind-clips/

    # 2. Raters fill in rater-sheet.csv (one copy per rater), 1-5, higher is better.

    # 3. Operator: score the returned sheets against the key.
    python scripts/voice_parity_blind.py score --key private-key.json \\
        --ratings rater-a.csv --ratings rater-b.csv --out blind-report.json

clips.csv columns: clip_file, assistant, scenario_id, device, language.
Rating columns: naturalness, prosody, listening_effort, each 1-5 where 5 is best
(for listening_effort, 5 means effortless). The report is a measurement on human
ratings, not a certificate; an assistant with no rated clips is NOT_RUN.
"""

from __future__ import annotations

import argparse
import csv
import json
import secrets
import shutil
import statistics
import sys
from pathlib import Path
from typing import Any

ASSISTANTS = ("gravitre", "chatgpt", "claude", "grok")
DIMENSIONS = ("naturalness", "prosody", "listening_effort")
SHEET_COLUMNS = ("clip_id", "scenario_id", "language", "rater", *DIMENSIONS, "notes")
CLIP_COLUMNS = ("clip_file", "assistant", "scenario_id", "device", "language")
SCHEMA = "gravitre.voice-parity-blind.v1"
# Fewer distinct raters than this and the arm is reported, but not comparable.
MIN_RATERS = 2


class BlindError(ValueError):
    pass


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


def assign(
    clips: list[dict[str, str]], *, token=secrets.token_hex
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Clip list -> (rater sheet rows, private key). Rows are shuffled.

    The clip id is random, so neither it nor the row order says anything about
    the assistant; the sheet carries no file name, assistant or device.
    """
    missing = [c for c in CLIP_COLUMNS if clips and c not in clips[0]]
    if missing:
        raise BlindError(f"clips file is missing columns: {', '.join(missing)}")
    key: dict[str, dict[str, str]] = {}
    rows: list[dict[str, str]] = []
    for i, clip in enumerate(clips, 1):
        assistant = (clip.get("assistant") or "").strip().lower()
        if assistant not in ASSISTANTS:
            raise BlindError(
                f"clip row {i}: unknown assistant {clip.get('assistant')!r}"
            )
        clip_id = f"C{token(4)}"
        while clip_id in key:
            clip_id = f"C{token(4)}"
        key[clip_id] = {
            "assistant": assistant,
            **{c: clip.get(c, "") for c in CLIP_COLUMNS if c != "assistant"},
        }
        rows.append(
            {
                "clip_id": clip_id,
                "scenario_id": clip.get("scenario_id", ""),
                "language": clip.get("language", ""),
                "rater": "",
                **{d: "" for d in DIMENSIONS},
                "notes": "",
            }
        )
    secrets.SystemRandom().shuffle(rows)
    return rows, {"schema": SCHEMA, "private": True, "clips": key}


def check_sheet_is_blind(rows: list[dict[str, str]]) -> None:
    """Refuse a sheet that would reveal an assistant to raters."""
    cols = set(rows[0]) if rows else set()
    leaky = cols & {"assistant", "clip_file", "device", "arm", "product"}
    if leaky:
        raise BlindError(f"rater sheet must not carry {', '.join(sorted(leaky))}")
    for row in rows:
        for col, value in row.items():
            if col in DIMENSIONS or col in ("rater", "notes"):
                continue
            low = str(value or "").lower()
            for name in ASSISTANTS:
                if name in low:
                    raise BlindError(
                        f"rater sheet column {col!r} names an assistant ({name})"
                    )


def _rating(value: str, where: str) -> int:
    try:
        n = int(str(value).strip())
    except ValueError as exc:
        raise BlindError(f"{where}: rating {value!r} is not 1-5") from exc
    if not 1 <= n <= 5:
        raise BlindError(f"{where}: rating {n} is outside 1-5")
    return n


def score(
    key: dict[str, Any], sheets: list[tuple[str, list[dict[str, str]]]]
) -> dict[str, Any]:
    """Rated sheets + private key -> per-assistant summary. Any defect is an error."""
    clips = key.get("clips") or {}
    per_arm: dict[str, dict[str, list[int]]] = {
        a: {d: [] for d in DIMENSIONS} for a in ASSISTANTS
    }
    raters: dict[str, set[str]] = {a: set() for a in ASSISTANTS}
    seen: set[tuple[str, str]] = set()
    for source, rows in sheets:
        if rows and "assistant" in rows[0]:
            raise BlindError(
                f"{source}: a returned sheet carries an assistant column; it was not blind"
            )
        for i, row in enumerate(rows, 2):
            where = f"{source}:{i}"
            clip_id = (row.get("clip_id") or "").strip()
            rater = (row.get("rater") or "").strip()
            if clip_id not in clips:
                raise BlindError(f"{where}: unknown clip id {clip_id!r}")
            if not rater:
                raise BlindError(f"{where}: no rater named")
            if (rater.casefold(), clip_id) in seen:
                raise BlindError(f"{where}: rater {rater!r} rated {clip_id} twice")
            seen.add((rater.casefold(), clip_id))
            arm = clips[clip_id]["assistant"]
            for d in DIMENSIONS:
                per_arm[arm][d].append(_rating(row.get(d, ""), f"{where} {d}"))
            raters[arm].add(rater.casefold())

    arms: dict[str, Any] = {}
    for arm in ASSISTANTS:
        n = len(per_arm[arm][DIMENSIONS[0]])
        if n == 0:
            arms[arm] = {"status": "NOT_RUN", "ratings": 0, "raters": 0}
            continue
        arms[arm] = {
            "status": "RATED"
            if len(raters[arm]) >= MIN_RATERS
            else "INSUFFICIENT_RATERS",
            "ratings": n,
            "raters": len(raters[arm]),
            **{
                d: {
                    "mean": round(statistics.fmean(v), 2),
                    "median": statistics.median(v),
                }
                for d, v in per_arm[arm].items()
            },
        }
    gaps = [
        f"{a}: {arms[a]['status']}" for a in ASSISTANTS if arms[a]["status"] != "RATED"
    ]
    behind = [
        f"{d}: gravitre {arms['gravitre'][d]['mean']} < {c} {arms[c][d]['mean']}"
        for c in ASSISTANTS[1:]
        for d in DIMENSIONS
        if not gaps and arms["gravitre"][d]["mean"] < arms[c][d]["mean"]
    ]
    verdict = (
        "INCOMPLETE"
        if gaps
        else ("GRAVITRE_BEHIND_ON_SOME" if behind else "GRAVITRE_AT_OR_ABOVE_ON_ALL")
    )
    return {
        "schema": SCHEMA,
        "ratings_comparison": verdict,
        "arms": arms,
        "incomplete": gaps,
        "gravitre_behind": behind,
        "scale": "1-5, higher is better",
        "limits": {
            "human_ratings": True,
            "not_a_certificate": True,
            "min_raters_per_arm": MIN_RATERS,
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("assign", help="anonymise clips: rater sheet + private key")
    a.add_argument("--clips", type=Path, required=True)
    a.add_argument("--sheet", type=Path, required=True)
    a.add_argument("--key", type=Path, required=True)
    a.add_argument("--copy-to", type=Path)
    s = sub.add_parser(
        "score", help="score returned rater sheets against the private key"
    )
    s.add_argument("--key", type=Path, required=True)
    s.add_argument("--ratings", type=Path, action="append", required=True)
    s.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "assign":
            clips = _read_csv(args.clips)
            rows, key = assign(clips)
            check_sheet_is_blind(rows)
            with args.sheet.open("w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=SHEET_COLUMNS)
                w.writeheader()
                w.writerows(rows)
            args.key.write_text(json.dumps(key, indent=2) + "\n")
            if args.copy_to:
                args.copy_to.mkdir(parents=True, exist_ok=True)
                base = args.clips.parent
                for clip_id, entry in key["clips"].items():
                    src = base / entry["clip_file"]
                    shutil.copyfile(src, args.copy_to / f"{clip_id}{src.suffix}")
            print(
                f"{len(rows)} clips -> {args.sheet} (send to raters); key -> {args.key} "
                "(private: never send to raters)"
            )
            return 0
        key = json.loads(args.key.read_text())
        report = score(key, [(str(p), _read_csv(p)) for p in args.ratings])
    except BlindError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
