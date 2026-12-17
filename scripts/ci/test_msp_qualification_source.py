"""Offline controls for the registered MSP qualification identity gate."""
import os
from pathlib import Path
import subprocess

import pytest

GUARD = Path(__file__).with_name("msp-qualification-source.sh").resolve()


@pytest.fixture
def checkout(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()
    (tmp_path / "source.txt").write_text("known candidate")
    git("add", "source.txt")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "fixture")
    return tmp_path, git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")


def invoke(checkout, **overrides):
    path, commit, tree = checkout
    env = {"PATH": os.environ["PATH"], "RUNNER_ENVIRONMENT": "github-hosted",
           "GITHUB_REF": "refs/heads/qualification/m1-registered-evidence-20261213",
           "GITHUB_SHA": "f" * 40, "MSP_QUALIFICATION_CANDIDATE": commit, "MSP_QUALIFICATION_TREE": tree}
    env.update(overrides)
    return subprocess.run(["bash", "-c", 'source "$1"; verify_msp_qualification_source', "_", str(GUARD)],
                          cwd=path, env=env, capture_output=True, text=True)


def test_exact_evidence_pin_and_existing_development_path(checkout):
    assert invoke(checkout).returncode == 0
    assert invoke(checkout, GITHUB_REF="refs/heads/development", GITHUB_SHA=checkout[1]).returncode == 0
    assert invoke(checkout, GITHUB_REF="refs/heads/development", GITHUB_SHA=checkout[1],
                  MSP_QUALIFICATION_CANDIDATE="", MSP_QUALIFICATION_TREE="").returncode == 0


@pytest.mark.parametrize("overrides", [
    {"RUNNER_ENVIRONMENT": "self-hosted"},
    {"GITHUB_REF": "refs/heads/main"},
    {"GITHUB_REF": "refs/heads/development"},
    {"MSP_QUALIFICATION_CANDIDATE": "development"},
    {"MSP_QUALIFICATION_CANDIDATE": "a" * 40},
    {"MSP_QUALIFICATION_TREE": "b" * 40},
    {"MSP_QUALIFICATION_TREE": ""},
    {"MSP_QUALIFICATION_CANDIDATE": "", "MSP_QUALIFICATION_TREE": ""},
])
def test_mismatched_or_incomplete_evidence_is_refused(checkout, overrides):
    assert invoke(checkout, **overrides).returncode != 0


def test_modified_checkout_is_refused(checkout):
    (checkout[0] / "source.txt").write_text("drifted")
    assert invoke(checkout).returncode != 0
