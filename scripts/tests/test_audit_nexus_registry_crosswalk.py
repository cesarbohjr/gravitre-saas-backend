import importlib.util
from pathlib import Path
import ast
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "audit-nexus-registry-crosswalk.py"
spec = importlib.util.spec_from_file_location("audit_nexus_registry_crosswalk", SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class StaticCrosswalkTests(unittest.TestCase):
    def test_catalog_unpacks_fail_loudly(self):
        root = ast.parse("ENTRIES = {'known': {}, **other}")
        with self.assertRaisesRegex(ValueError, "dynamic or duplicate"):
            audit.literal_entries(root, "ENTRIES")

    def test_duplicate_declarations_do_not_disappear(self):
        with self.assertRaisesRegex(ValueError, "dynamic or duplicate"):
            audit.literal_entries(ast.parse("ENTRIES = {'one': {}, 'one': {}}"), "ENTRIES")

    def test_annotated_dictionary_and_model_status(self):
        node, = audit.literal_entries(
            ast.parse("ENTRIES: dict = {'a': {'status': ModelStatus.PLANNED}}"),
            "ENTRIES",
        ).values()
        self.assertEqual(audit.value(audit.metadata(node)["status"]), "ModelStatus.PLANNED")

    def test_import_and_symbol_call_are_separate(self):
        nodes = {
            "backend/app/library.py": ast.parse("def read(): return 1"),
            "backend/app/caller.py": ast.parse("from .library import read as operation\nif False: operation()"),
            "backend/app/import_only.py": ast.parse("import app.library"),
        }
        hits = audit.references(nodes)["app.library"]
        self.assertEqual(hits, {
            ("backend/app/caller.py", 1, "module_import"),
            ("backend/app/caller.py", 2, "imported_symbol_call_hint"),
            ("backend/app/import_only.py", 1, "module_import"),
        })
        # The unreachable call remains explicitly a hint, never runtime proof.

    def test_package_relative_submodule_is_not_parent(self):
        nodes = {
            "backend/app/library/__init__.py": ast.parse(""),
            "backend/app/library/tool.py": ast.parse("value = 1"),
            "backend/app/caller.py": ast.parse("from .library import tool\n"),
        }
        refs = audit.references(nodes)
        self.assertNotIn("app.library", refs)
        self.assertEqual(refs["app.library.tool"], {("backend/app/caller.py", 1, "module_import")})

    def test_self_import_does_not_create_a_caller(self):
        nodes = {"backend/app/library.py": ast.parse("from app.library import fn\nfn()")}
        self.assertEqual(dict(audit.references(nodes)), {})

    def test_missing_target_does_not_fabricate_file(self):
        nodes = {"backend/app/caller.py": ast.parse("from app.future import magic\nmagic()")}
        self.assertEqual(dict(audit.references(nodes)), {})


class HistoricalSeedTests(unittest.TestCase):
    def test_portable_copy_uses_blob_pin_before_parsing(self):
        data = b'{"exact": true}\n'
        digest = subprocess.check_output(["git", "hash-object", "--stdin"], input=data).decode().strip()
        with tempfile.TemporaryDirectory() as directory:
            seed = Path(directory) / "seed.json"
            seed.write_bytes(data)
            with patch.object(audit, "PHASE_A_BLOB", digest):
                self.assertEqual(audit.load_historical_seed(seed), {"exact": True})
                seed.write_bytes(b'{"exact": false}\n')
                with self.assertRaisesRegex(ValueError, "blob mismatch"):
                    audit.load_historical_seed(seed)

    def test_repo_seed_is_also_validated(self):
        with patch.object(audit.subprocess, "check_output", side_effect=[b'{"valid": true}', b"mismatch\n"]):
            with self.assertRaisesRegex(ValueError, "blob mismatch"):
                audit.load_historical_seed()

    def test_unavailable_seed_names_exact_portable_prerequisite(self):
        with patch.object(audit.subprocess, "check_output", side_effect=subprocess.CalledProcessError(128, "git")):
            with self.assertRaisesRegex(ValueError, "--phase-a-seed") as error:
                audit.load_historical_seed()
            self.assertIn(audit.PHASE_A_BLOB, str(error.exception))


if __name__ == "__main__":
    unittest.main()
