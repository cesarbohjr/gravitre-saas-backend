"""Local preparation contract. The helper must not touch a worktree or launch CI."""
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest

spec = importlib.util.spec_from_file_location("bundle", Path(__file__).with_name("m1-qualification-bundle.py"))
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)
ROOT = Path(__file__).resolve().parents[2]


def candidate(tmp_path):
    repo = tmp_path / "candidate"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "--allow-empty", "-qm", "fixture"], check=True)
    return repo, bundle.git(repo, "rev-parse", "HEAD"), bundle.git(repo, "rev-parse", "HEAD^{tree}")


def test_one_tree_all_pins_and_no_worktree_changes(tmp_path):
    repo, commit, tree = candidate(tmp_path)
    out = tmp_path / "prepared"
    before = bundle.git(ROOT, "status", "--porcelain")
    result = bundle.build(ROOT, repo, commit, tree, out)
    assert result["status"] == "PREPARED_NOT_RUN" and not result["launchAuthorized"]
    assert len(result["files"]) == len(bundle.LANES) + 3
    for path in result["files"]:
        body = (out / path).read_text()
        assert commit in body and tree in body
    assert "m1-backend-regression-shard-v2.py" in (out / ".github/workflows/m1-backend-sharded-health.yml").read_text()
    assert json.loads((out / "manifest.json").read_text()) == result
    assert bundle.git(ROOT, "status", "--porcelain") == before


def test_fail_closed_on_bad_tree_or_worktree_output(tmp_path):
    repo, commit, tree = candidate(tmp_path)
    with pytest.raises(ValueError, match="mismatch"):
        bundle.build(ROOT, repo, commit, "f" * 40, tmp_path / "out")
    with pytest.raises(ValueError, match="worktree"):
        bundle.build(ROOT, repo, commit, tree, repo / "out")
    assert not (tmp_path / "out").exists()
    with pytest.raises(ValueError, match="one static"):
        bundle.replace_pin("", "M1_TREE", tree)
