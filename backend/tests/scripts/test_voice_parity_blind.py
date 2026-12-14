"""Blind parity ratings: raters never see the assistant; scoring is strict."""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "voice_parity_blind.py"
_spec = importlib.util.spec_from_file_location("voice_parity_blind", _SCRIPT)
assert _spec and _spec.loader
blind = importlib.util.module_from_spec(_spec)
sys.modules["voice_parity_blind"] = blind
_spec.loader.exec_module(blind)


def _clips(arms=blind.ASSISTANTS, per_arm: int = 2) -> list[dict[str, str]]:
    return [
        {
            "clip_file": f"{arm}-s{k}.wav",
            "assistant": arm,
            "scenario_id": f"S0{k}",
            "device": "desktop",
            "language": "en",
        }
        for arm in arms
        for k in range(1, per_arm + 1)
    ]


def _rate(rows, key, rater: str, score_for) -> list[dict[str, str]]:
    out = []
    for row in rows:
        arm = key["clips"][row["clip_id"]]["assistant"]
        v = str(score_for(arm))
        out.append(
            {
                **row,
                "rater": rater,
                "naturalness": v,
                "prosody": v,
                "listening_effort": v,
            }
        )
    return out


def test_sheet_is_blind_and_key_is_separate() -> None:
    rows, key = blind.assign(_clips())
    blind.check_sheet_is_blind(rows)
    assert set(rows[0]) == set(blind.SHEET_COLUMNS)
    flat = json.dumps(rows).lower()
    assert not any(arm in flat for arm in blind.ASSISTANTS)
    assert ".wav" not in flat
    assert key["private"] is True
    assert {e["assistant"] for e in key["clips"].values()} == set(blind.ASSISTANTS)
    assert {r["clip_id"] for r in rows} == set(key["clips"])


def test_a_leaky_sheet_is_refused() -> None:
    rows, _ = blind.assign(_clips())
    with pytest.raises(blind.BlindError, match="must not carry"):
        blind.check_sheet_is_blind([{**rows[0], "assistant": "grok"}])
    with pytest.raises(blind.BlindError, match="names an assistant"):
        blind.check_sheet_is_blind([{**rows[0], "scenario_id": "chatgpt-S01"}])


def test_scoring_per_arm_with_two_raters() -> None:
    rows, key = blind.assign(_clips())
    sheets = [
        ("a.csv", _rate(rows, key, "A", lambda arm: 4 if arm == "gravitre" else 3)),
        ("b.csv", _rate(rows, key, "B", lambda arm: 5 if arm == "gravitre" else 4)),
    ]
    report = blind.score(key, sheets)
    assert report["ratings_comparison"] == "GRAVITRE_AT_OR_ABOVE_ON_ALL"
    g = report["arms"]["gravitre"]
    assert (
        g["status"] == "RATED" and g["raters"] == 2 and g["naturalness"]["mean"] == 4.5
    )


def test_unrated_arm_is_not_run_and_single_rater_is_insufficient() -> None:
    rows, key = blind.assign(_clips(arms=("gravitre", "chatgpt", "claude")))
    report = blind.score(key, [("a.csv", _rate(rows, key, "A", lambda _: 4))])
    assert report["arms"]["grok"]["status"] == "NOT_RUN"
    assert report["arms"]["gravitre"]["status"] == "INSUFFICIENT_RATERS"
    assert report["ratings_comparison"] == "INCOMPLETE"


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda r: {**r, "naturalness": "6"}, "outside 1-5"),
        (lambda r: {**r, "prosody": "good"}, "not 1-5"),
        (lambda r: {**r, "clip_id": "Cnope"}, "unknown clip id"),
        (lambda r: {**r, "rater": ""}, "no rater"),
        (lambda r: {**r, "assistant": "gravitre"}, "not blind"),
    ],
)
def test_defective_sheets_fail(mutate, match: str) -> None:
    rows, key = blind.assign(_clips())
    rated = _rate(rows, key, "A", lambda _: 3)
    rated[0] = mutate(rated[0])
    if "assistant" in rated[0]:
        rated = [{**r, "assistant": "x"} for r in rated]
    with pytest.raises(blind.BlindError, match=match):
        blind.score(key, [("a.csv", rated)])


def test_a_rater_cannot_rate_a_clip_twice() -> None:
    rows, key = blind.assign(_clips())
    rated = _rate(rows, key, "A", lambda _: 3)
    with pytest.raises(blind.BlindError, match="twice"):
        blind.score(key, [("a.csv", rated), ("a2.csv", rated)])


def test_cli_assign_and_score_round_trip(tmp_path: Path) -> None:
    clips_csv = tmp_path / "clips.csv"
    with clips_csv.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=blind.CLIP_COLUMNS)
        w.writeheader()
        w.writerows(_clips())
    for clip in _clips():
        (tmp_path / clip["clip_file"]).write_bytes(b"RIFF")
    sheet, key_path, out = (
        tmp_path / "sheet.csv",
        tmp_path / "private" / "key.json",
        tmp_path / "r.json",
    )
    key_path.parent.mkdir()
    assert (
        blind.main(
            [
                "assign",
                "--clips",
                str(clips_csv),
                "--sheet",
                str(sheet),
                "--key",
                str(key_path),
                "--copy-to",
                str(tmp_path / "blind"),
            ]
        )
        == 0
    )
    copied = sorted(p.name for p in (tmp_path / "blind").iterdir())
    assert len(copied) == 8 and all(
        n.startswith("C") and n.endswith(".wav") for n in copied
    )
    assert not any(arm in sheet.read_text().lower() for arm in blind.ASSISTANTS)
    key = json.loads(key_path.read_text())
    rows = list(csv.DictReader(sheet.open()))
    for rater in ("A", "B"):
        rated = tmp_path / f"{rater}.csv"
        with rated.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=blind.SHEET_COLUMNS)
            w.writeheader()
            w.writerows(_rate(rows, key, rater, lambda _: 4))
    assert (
        blind.main(
            [
                "score",
                "--key",
                str(key_path),
                "--ratings",
                str(tmp_path / "A.csv"),
                "--ratings",
                str(tmp_path / "B.csv"),
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert (
        json.loads(out.read_text())["ratings_comparison"]
        == "GRAVITRE_AT_OR_ABOVE_ON_ALL"
    )


def test_templates_match_the_columns() -> None:
    base = _SCRIPT.parent
    assert (base / "voice_parity_rating_sheet.template.csv").read_text().strip().split(
        ","
    ) == list(blind.SHEET_COLUMNS)
    assert (base / "voice_parity_clips.template.csv").read_text().strip().split(
        ","
    ) == list(blind.CLIP_COLUMNS)
