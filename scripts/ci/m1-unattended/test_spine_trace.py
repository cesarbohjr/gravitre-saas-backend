"""Observer/reducer regressions; synthetic inputs do not certify the product."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from uuid import UUID

import spine_trace as trace

ORG, OBJ, RUN, APPROVAL = [str(UUID(int=i)) for i in range(1, 5)]
DIGEST = hashlib.sha256(b"same code file").hexdigest()


def rows(vendor):
    write, reads = trace.ACTIONS[vendor]
    out = []
    for stage in trace.SITES:
        out.append(dict(stage=stage, org=trace.ident(ORG), objective=trace.ident(OBJ),
                        run=trace.ident(APPROVAL if stage == "run_approval" and vendor == "hubspot" else RUN),
                        source=DIGEST, action=write if stage in ("write_authority", "write_invoke", "committed_receipt")
                         else sorted(reads)[0] if stage == "independent_read" else None))
    return out


def raw(vendor):
    if vendor == "freshservice":
        return {"sla_scope": {"objective_id": OBJ},
                "run": {"id": RUN, "org_id": ORG, "objective_id": OBJ}}
    return {"steps":{"G3-1_submit_objective":{"reason":f"objective {OBJ} saved"}},
            "gated_run_outcome":{"run_id":RUN},"research":{"approved_run":{"id":APPROVAL}}}


class SpineTraceTests(unittest.TestCase):
    def test_registered_ids_and_shared_stages(self):
        for scenario, vendor in (("s1-clean","freshservice"), ("s2-dated","hubspot")):
            report = trace.summarize(scenario, raw(vendor), rows(vendor))
            self.assertTrue(report["all_stages"])
            self.assertEqual(set(report["checks"]), set(trace.SITES))
            self.assertNotIn(OBJ, json.dumps(report))
            self.assertNotIn(trace.ident(RUN), json.dumps(report))

    def test_clean_run_requires_original_goal_and_organization(self):
        records = rows("freshservice")
        self.assertTrue(trace.summarize("s1-clean", raw("freshservice"), records)["all_stages"])
        for field in ("org_id", "objective_id"):
            for value in (None, "unknown", APPROVAL):
                with self.subTest(field=field, value=value):
                    evidence = raw("freshservice")
                    evidence["run"][field] = value
                    with self.assertRaises(ValueError):
                        trace.summarize("s1-clean", evidence, records)

    def test_no_cross_run_scope_provider_or_unrelated_plan(self):
        for stage, field, bad in (
            ("write_invoke","run",trace.ident(APPROVAL)),
            ("committed_receipt","action","freshservice.tickets.update_status"),
            ("plan","objective",trace.ident(APPROVAL)),
            ("measurement","org",trace.ident(APPROVAL)),
            ("run_approval","run",trace.ident(RUN)),
            ("independent_read","action","freshservice.tickets.get"),
        ):
            with self.subTest(stage=stage, field=field):
                records=rows("hubspot")
                next(r for r in records if r["stage"]==stage)[field]=bad
                report=trace.summarize("s2-dated",raw("hubspot"),records)
                self.assertFalse(report["all_stages"])
                self.assertFalse(report["checks"][stage])

    def test_strict_trace_schema(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"trace-1.jsonl"
            path.write_text(json.dumps(rows("hubspot")[0])+"\n")
            self.assertEqual(len(trace._read_trace(root)),1)
            path.write_text('{"error":true}\n')
            with self.assertRaises(ValueError):
                trace._read_trace(root)

    def test_live_interpreter_observer_records_allowlisted_call_sites_only(self):
        # Real interpreter profile and child environment, synthetic code sites.
        # This validates the observer itself, not application behavior.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); backend=root/"backend"; hook=root/"hook"; private=root/"private"
            hook.mkdir(); private.mkdir()
            (hook/"sitecustomize.py").write_bytes(Path(trace.__file__).read_bytes())
            service=backend/"app/services"; service.mkdir(parents=True)
            (service/"canvas_write_gate.py").write_text(
                "def require_approved_authority_run(*, client, org_id, run_id, authority_ref):\n"
                "    return {'id': run_id} if run_id == authority_ref else None\n")
            (service/"tool_service.py").write_text(
                "from app.services.canvas_write_gate import require_approved_authority_run\n"
                "def invoke_tool(ctx, action, params=None):\n"
                "    return require_approved_authority_run(client=None, org_id=ctx.org_id, "
                "run_id=ctx.run_id, authority_ref=ctx.run_id)\n")
            code=("from types import SimpleNamespace\nfrom app.services.tool_service import invoke_tool\n"
                  f"ctx=SimpleNamespace(org_id={ORG!r},run_id={RUN!r})\n"
                  "invoke_tool(ctx,'hubspot.deals.update',{'secret':'never-log-this'})\n"
                  "invoke_tool(ctx,'unregistered.write',{})\n")
            env={**os.environ,"PYTHONPATH":f"{hook}:{backend}","M1_SPINE_BACKEND":str(backend),
                 "M1_SPINE_TRACE_DIR":str(private)}
            proc=subprocess.run([sys.executable,"-c",code],env=env,capture_output=True,text=True,timeout=10)
            self.assertEqual(proc.returncode,0,proc.stderr)
            observed=trace._read_trace(private)
            self.assertEqual({r["stage"] for r in observed},{"write_invoke","write_authority"})
            self.assertTrue(all(r["run"]==trace.ident(RUN) and r["org"]==trace.ident(ORG) for r in observed))
            raw_trace="".join(x.read_text() for x in private.glob("trace-*.jsonl"))
            self.assertNotIn("never-log-this",raw_trace)
            self.assertNotIn(RUN,raw_trace)

    def test_restarted_worker_composes_immutable_redirect_and_observer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            backend=root/"backend"; fixture=root/"fixture"; hook=root/"hook"; private=root/"private"
            fixture.mkdir(); hook.mkdir(); private.mkdir()
            original = (
                '"""HARNESS ONLY: activates the S2 HubSpot redirect in any Python process started with this folder on\n'
                'PYTHONPATH and S2_HUBSPOT_FIXTURE set (e.g. the worker the restart case kills and restarts)."""\n'
                'import os\n\nif os.environ.get("S2_HUBSPOT_FIXTURE"):\n'
                '    import s2_hubspot_redirect\n\n    s2_hubspot_redirect.install()\n'
            ).encode()
            startup=fixture/"sitecustomize.py"; startup.write_bytes(original)
            (fixture/"s2_hubspot_redirect.py").write_text(
                "import os\ndef install():\n    os.environ['FIXTURE_REDIRECT_INSTALLED']='yes'\n")
            (hook/"sitecustomize.py").write_bytes(Path(trace.__file__).read_bytes())
            service=backend/"app/services"; service.mkdir(parents=True)
            (service/"canvas_write_gate.py").write_text(
                "def require_approved_authority_run(*, client, org_id, run_id, authority_ref):\n"
                "    return {'id': run_id} if run_id == authority_ref else None\n")
            (service/"tool_service.py").write_text(
                "from app.services.canvas_write_gate import require_approved_authority_run\n"
                "def invoke_tool(ctx, action, params=None):\n"
                "    return require_approved_authority_run(client=None, org_id=ctx.org_id, "
                "run_id=ctx.run_id, authority_ref=ctx.run_id)\n")
            trace.attach_fixture_startup(fixture,hook)
            self.assertTrue(startup.read_bytes().startswith(original))
            self.assertEqual((hook/"m1_spine_observer.py").read_bytes(),Path(trace.__file__).read_bytes())
            with self.assertRaises(ValueError):
                trace.attach_fixture_startup(fixture,hook)
            code=("import os\nfrom types import SimpleNamespace\n"
                  "from app.services.tool_service import invoke_tool\n"
                  "assert os.environ.get('FIXTURE_REDIRECT_INSTALLED') == 'yes'\n"
                  f"ctx=SimpleNamespace(org_id={ORG!r},run_id={RUN!r})\n"
                  "invoke_tool(ctx,'hubspot.deals.update',{'secret':'never-log-this'})\n"
                  # The actual crash arm kills a child before the response;
                  # records must already exist without interpreter shutdown.
                  "os._exit(0)\n")
            env={**os.environ,"PYTHONPATH":f"{fixture}:{backend}:{hook}:{backend}",
                 "S2_HUBSPOT_FIXTURE":"http://127.0.0.1:12345",
                 "M1_SPINE_BACKEND":str(backend),"M1_SPINE_TRACE_DIR":str(private)}
            proc=subprocess.run([sys.executable,"-c",code],env=env,capture_output=True,text=True,timeout=10)
            self.assertEqual(proc.returncode,0,proc.stderr)
            observed=trace._read_trace(private)
            self.assertEqual({r["stage"] for r in observed},{"write_invoke","write_authority"})
            self.assertTrue(all(r["run"]==trace.ident(RUN) and r["org"]==trace.ident(ORG) for r in observed))
            self.assertNotIn("never-log-this","".join(x.read_text() for x in private.glob("trace-*.jsonl")))

    def test_compare_same_pin_exact_digest_and_fail_closed(self):
        repo = Path(__file__).resolve().parents[3]
        pin, tree = subprocess.check_output(
            ["git", "log", "-1", "--format=%H %T"], cwd=repo, text=True).split()
        sources = {stage: hashlib.sha256((repo / "backend" / path).read_bytes()).hexdigest()
                   for stage, (path, _) in trace.SITES.items()}
        pair=dict.fromkeys(("registered_journeys_same_pin", "dated_unattended_nonconnector_autonomy_same_pin",
                             "actions_run_exact", "distinct_disposable_stacks", "dated_disposable_stack_proof"), True)
        with tempfile.TemporaryDirectory() as root:
            for name, scenario, vendor in (("m1-signed-in-clean","s1-clean","freshservice"),
                                           ("m1-unattended-update-dated","s2-dated","hubspot")):
                d=Path(root)/name; d.mkdir()
                result=trace.summarize(scenario,raw(vendor),rows(vendor))
                result.update(schema=1,scenario=scenario,candidate=pin,tree=tree,source_digests=sources.copy())
                (d/"spine-proof.json").write_text(json.dumps(result))
            good=trace.compare(root,pair,pin,tree)
            self.assertTrue(good["shared_runtime_path_observed"])
            self.assertFalse(good["auto3_certified"])
            self.assertFalse(good["same_engine_certified"])
            self.assertFalse(trace.compare(root,{**pair,"distinct_disposable_stacks":False},pin,tree)["shared_runtime_path_observed"])
            self.assertFalse(trace.compare(root,pair,pin,"c"*40)["shared_runtime_path_observed"])
            # Both reports can agree and still belong to the wrong source.
            paths = list(Path(root).glob("*/spine-proof.json"))
            for path in paths:
                other = json.loads(path.read_text())
                other["source_digests"]["plan"] = sources["write_invoke"]
                path.write_text(json.dumps(other))
            bad = trace.compare(root, pair, pin, tree)
            self.assertFalse(bad["shared_runtime_path_observed"])
            self.assertFalse(bad["shared_source_stage_checks"]["plan"])
            self.assertTrue(bad["shared_source_stage_checks"]["strategy"])
            for path in paths:
                other = json.loads(path.read_text())
                other["source_digests"] = sources
                path.write_text(json.dumps(other))
            result["source_digests"]["write_invoke"]="f"*64
            (d/"spine-proof.json").write_text(json.dumps(result))
            self.assertFalse(trace.compare(root,pair,pin,tree)["shared_runtime_path_observed"])


    def test_invalid_or_unavailable_source_pin(self):
        for pin, tree in [("HEAD", "b"*40), ("0"*40, "b"*40)]:
            with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                trace.pinned_sources(pin, tree)
        pin = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        with self.assertRaises(ValueError):
            trace.pinned_sources(pin, "0"*40)


if __name__ == "__main__":
    unittest.main()
