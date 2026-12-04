#!/usr/bin/env python3
"""Collect Tauri candidate installer evidence. This tool cannot release anything."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

BUNDLES = {
    "aarch64-apple-darwin": {"dmg": ".dmg"},
    "x86_64-apple-darwin": {"dmg": ".dmg"},
    "x86_64-pc-windows-msvc": {"msi": ".msi", "nsis": ".exe"},
    "x86_64-unknown-linux-gnu": {"appimage": ".AppImage", "deb": ".deb"},
}


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def collect(root, target, output, expected_sha):
    """Only accept the exact requested checkout and one installer per required format."""
    source = git(root, "rev-parse", "HEAD")
    if source != expected_sha or not re.fullmatch(r"[a-f0-9]{40}", source):
        raise ValueError("checked-out source does not match the requested SHA")
    if git(root, "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("candidate source contains modified tracked files")
    tree = git(root, "rev-parse", "HEAD^{tree}")
    desktop = root / "apps/desktop"
    config = json.loads((desktop / "src-tauri/tauri.conf.json").read_text(encoding="utf8"))
    package = json.loads((desktop / "package.json").read_text(encoding="utf8"))
    version = config.get("version")
    if version != package.get("version") or not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?", version):
        raise ValueError("Desktop package and Tauri versions do not agree")

    bundle = desktop / "src-tauri/target" / target / "release/bundle"
    installers = []
    for kind, suffix in BUNDLES[target].items():
        candidates = list((bundle / kind).glob("*" + suffix))
        if len(candidates) != 1 or candidates[0].is_symlink() or not candidates[0].is_file():
            raise ValueError(f"{target}: expected exactly one {kind} installer")
        installer = candidates[0]
        if not installer.stat().st_size:
            raise ValueError(f"{target}: empty {kind} installer")
        installers.append((kind, installer))

    output.mkdir(parents=True, exist_ok=False)
    files = []
    for kind, installer in installers:
        # Prefix with the format and retain the original filename for testers.
        dest = output / f"{kind}-{installer.name}"
        shutil.copyfile(installer, dest)
        with dest.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files.append({"kind": kind, "name": dest.name, "sizeBytes": dest.stat().st_size, "sha256": digest})
    manifest = {"schemaVersion": 1, "scope": "private_desktop_candidate", "sourceSha": source,
                "sourceTree": tree, "version": version, "target": target,
                "releaseSigningVerified": False, "installationVerified": False, "installers": files}
    (output / "desktop-candidate.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--target", choices=BUNDLES, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--source-sha", required=True)
    args = cli.parse_args()
    collect(Path(__file__).resolve().parents[1], args.target, args.output, args.source_sha)
