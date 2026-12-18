"""Guard development push coverage for the Gate 4 audit's candidate inputs."""
import ast
import json
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

import yaml


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/m1-nexus-provenance.yml"


def test_provenance_push_covers_candidate_inputs():
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    push = workflow["on"]["push"]
    assert push["branches"] == ["development"]
    # These are simple positive exact paths and basename globs in fixed directories.
    rules = [PurePosixPath(rule) for rule in push["paths"]]
    manifest = json.loads((ROOT / "backend/app/ml/genome_coverage_manifest.json").read_text())
    paths = {"backend/app/ml/genome_coverage.py", "backend/app/ml/genome_coverage_manifest.json",
             "backend/tests/ml/test_genome_coverage_manifest.py", "backend/tests/ml/test_nexus_provenance_inputs.py"}
    module = ast.parse((ROOT / "backend/app/ml/genome_coverage.py").read_text())
    registry_reader = next(node for node in module.body if getattr(node, "name", "") == "live_registries")
    for node in ast.walk(registry_reader):
        if isinstance(node, ast.ImportFrom) and node.module.startswith("app."):
            paths.add("backend/" + node.module.replace(".", "/") + ".py")
    for cap in manifest["capabilities"]:
        for source in (cap["source"], cap["learner"]):
            if source:
                paths.add("backend/" + source.replace(".", "/") + ".py")
        paths.update("backend/" + path for path in cap["runtime_callers"] + cap["influence_evidence"])
    missing = [str(p) for p in map(PurePosixPath, paths)
               if not any(p.parent == rule.parent and fnmatchcase(p.name, rule.name) for rule in rules)]
    assert not missing, sorted(missing)
    commands = "\n".join(step.get("run", "") for step in workflow["jobs"]["attribution-and-provenance"]["steps"])
    assert "tests/ml/test_genome_coverage_manifest.py" in commands
    assert "tests/ml/test_nexus_provenance_inputs.py" in commands
