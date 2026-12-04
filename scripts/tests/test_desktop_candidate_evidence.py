import hashlib
import json
from pathlib import Path
from runpy import run_path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
C = run_path(str(ROOT / "scripts/desktop-candidate-evidence.py"))
TARGET = "x86_64-pc-windows-msvc"


class DesktopCandidateEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "evidence"
        desktop = self.root / "apps/desktop"
        self.tauri = desktop / "src-tauri"
        self.tauri.mkdir(parents=True)
        (desktop / "package.json").write_text('{"version":"0.4.1"}\n')
        (self.tauri / "tauri.conf.json").write_text('{"version":"0.4.1"}\n')
        self.git("init", "-q")
        self.git("add", "apps")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
        self.sha = self.git("rev-parse", "HEAD")
        self.bundle = self.tauri / "target" / TARGET / "release/bundle"

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    def file(self, kind, name, data):
        folder = self.bundle / kind
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / name
        dest.write_bytes(data)
        return dest

    def test_hashes_exact_source_and_all_required_formats(self):
        self.file("msi", "Gravitre.msi", b"msi")
        self.file("nsis", "Gravitre.exe", b"nsis")
        C["collect"](self.root, TARGET, self.out, self.sha)
        data = json.loads((self.out / "desktop-candidate.json").read_text())
        self.assertEqual(data["sourceSha"], self.sha)
        self.assertEqual(data["sourceTree"], self.git("rev-parse", "HEAD^{tree}"))
        self.assertFalse(data["releaseSigningVerified"])
        self.assertFalse(data["installationVerified"])
        self.assertEqual({x["kind"] for x in data["installers"]}, {"msi", "nsis"})
        self.assertEqual(data["scope"], "build_evidence_only")
        self.assertEqual([p.name for p in self.out.iterdir()], ["desktop-candidate.json"])
        for rec in data["installers"]:
            built = self.bundle / rec["kind"] / rec["name"]
            self.assertEqual(hashlib.sha256(built.read_bytes()).hexdigest(), rec["sha256"])

    def test_missing_or_duplicate_installers_fail_without_evidence(self):
        self.file("msi", "One.msi", b"msi")
        with self.assertRaisesRegex(ValueError, "one nsis"):
            C["collect"](self.root, TARGET, self.out, self.sha)
        self.file("msi", "Two.msi", b"msi")
        with self.assertRaisesRegex(ValueError, "one msi"):
            C["collect"](self.root, TARGET, self.out, self.sha)
        self.assertFalse(self.out.exists())

    def test_wrong_source_dirty_tree_and_zero_byte_package_are_rejected(self):
        self.file("msi", "Gravitre.msi", b"")
        with self.assertRaisesRegex(ValueError, "requested SHA"):
            C["collect"](self.root, TARGET, self.out, "0" * 40)
        with self.assertRaisesRegex(ValueError, "empty msi"):
            C["collect"](self.root, TARGET, self.out, self.sha)
        (self.tauri / "tauri.conf.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "modified tracked files"):
            C["collect"](self.root, TARGET, self.out, self.sha)


if __name__ == "__main__":
    unittest.main()
