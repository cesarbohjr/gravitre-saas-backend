"""Adapt only the isolated CREATE copy of the registered journey and paired wrapper."""
from pathlib import Path


def change(text, old, new):
    if text.count(old) != 1:
        raise ValueError("CREATE fixture seam changed: " + old[:48])
    return text.replace(old, new)


def pair(source):
    # Case P already selects its own kill site from S2_P_ARM. The pinned
    # driver rightly rejects also passing Case N's S2_KILL_MID_WRITE flag.
    source = change(source, 'control = graded.with_name(f"{graded.stem}-control{graded.suffix}")',
                    '''control = graded.parent / "p-control" / graded.name
    control.parent.mkdir(mode=0o700)''')
    source = change(source, '"S2_EVIDENCE": str(control),', '"S2_EVIDENCE": str(control), "S2_P_ARM": "approve",')
    source = change(source, '"S2_KILL_MID_WRITE": "1",', '"S2_P_ARM": "crash",')
    return change(source, '    if not control.exists():', '''    if rc:
        return rc
    if not control.exists():''')


def schedule(source):
    # Observe the original seven ticks intact. Before window close, take
    # one additional in-window cadence observation and its identical replay.
    source = change(source, '    async def tick(clock):', '''    from m1_create_journey import lifecycle, snapshot
    history = []
    async def observe_tick(clock):
        result = await run_product_tick(client=client, org_id=org_id, clock=clock, settings=settings)
        if arm == "crash":
            history.append(snapshot(client, org_id, objective_id, rows, fixture_state, result, clock))
        return result

    async def tick(clock):''')
    source = change(source, '        observed = await run_product_tick(client=client, org_id=org_id, clock=clock, settings=settings)',
                    '''        if arm == "crash" and len(history) == 5:
            from m1_unattended_observe import later_update_clocks
            for later in later_update_clocks(history[-1]["plan"], history[-1]["clock"], composer.REPLAN_EVERY)[:2]:
                if later >= clock:
                    raise ValueError("No in-window cadence before close")
                await observe_tick(later)
        observed = await observe_tick(clock)''')
    return change(source, '    return {"result": "measured", **checks, "adaptation": adaptation,',
                  '''    journey = lifecycle(history, before, actions[0], all(checks.values()), adaptation) if arm == "crash" else {}
    return {"result": "measured", **checks, "journey": journey, "adaptation": adaptation,''')



def prepare(driver):
    # Keep the two private review records apart just like the two safety probes.
    driver = change(driver, 'Path(os.environ["HOME"]) / "preapproval-review.json"',
                    'Path(os.environ["S2_EVIDENCE"]).with_suffix(".preapproval-review.json")')
    driver = change(driver, 'if w.get("method") == "PATCH"] if OBJECTIVE else []',
                    'if w.get("method") == "POST" and w.get("policy") == "allowed_create"] if OBJECTIVE else []')
    driver = change(driver, '        "calls": log,',
                    '''        **(globals().get("CREATE_DETAIL") or {}),
        "create_checks": globals().get("CREATE_CHECKS", {}),
        "calls": log,''')
    anchor = '    finish("Case P disposable signed-in arm", 0 if local_pass else 2)'
    return change(driver, anchor, '''    IDENTITY = _identity()
    GATED_RUN_OUTCOME = _final_outcome(run_id)
    if P_ARM == "crash" and KILL_MID_WRITE:
        from m1_create_journey import recovery
        control = json.loads(Path(os.environ["S2_CONTROL_EVIDENCE"]).read_text())
        WRITES, CREATE_CHECKS = recovery(
            result=P_RESULT, restart=RESTART, receipts=_receipt_rows(run_id), gate=seals[0] if len(seals)==1 else {},
            safety=SAFETY_EXTRA, probe_path=os.environ["S2_EVIDENCE"], control=control, identity=IDENTITY,
            outcome=GATED_RUN_OUTCOME, duplicates=_restart_duplicates(run_id, OBJECTIVE["submitted_at"]), record=rid)
        measurement = P_RESULT["measurement"]
        history = measurement.get("journey", {}) if isinstance(measurement, dict) else {}
        CREATE_CHECKS.update(history.get("checks", {}))
        CREATE_DETAIL = dict(history.get("detail", {}), control_run=(control.get("gated_run_outcome") or {}).get("run_id"))
        TICKS = history.get("ticks", [])
        for step, condition in zip(auto_acceptance.STEPS[5:], (
            "kill_after_dispatch", "original_receipt_recovered", "scheduled_measurement",
            "dated_replan", "linked_verdict", "shadow_admission", "later_scheduled_read",
        ), strict=True):
            _mark(step, CREATE_CHECKS.get(condition) is True, condition)
''' + anchor)


def install(path, driver):
    scheduler = path.with_name("s2_case_p_scheduler.py")
    wrapper = path.with_name("s2_restart_graded.py")
    for file, content in ((scheduler, schedule(scheduler.read_text())), (wrapper, pair(wrapper.read_text()))):
        compile(content, str(file), "exec")
        file.write_text(content)
    path.with_name("m1_create_journey.py").write_bytes(Path(__file__).with_name("journey.py").read_bytes())
    return prepare(driver)


def require(result, evidence, schema, module):
    report = result["registered_oracle"]
    if not schema["validate"](report) or report["first_unmet_step"] is not None:
        raise ValueError("Incomplete registered CREATE steps")
    for key, value in report["criteria"].items():
        if key == schema["SUPERSEDED"] or key.startswith("AUTO-3"):
            continue  # preserved in the artifact for independent review
        if value != "PASS":
            raise ValueError("Unmet registered criterion: " + key)
    if (not all(evidence["checks"].get(k) is True for k in module["CHECKS"] if k != "ranking_used")
            or evidence["checks"]["ranking_used"] is not False
            or not all(module["passed"](evidence["ticks"].get(phase, {}), module["TICK_KEYS"])
                       for phase in module["PHASES"])
            or evidence.get("control_digest") == evidence.get("run_digest")
            or not all(evidence.get(k) for k in ("control_digest", "run_digest", "candidate_digest", "verdict_refs_digest", "policy"))
            or evidence.get("verdict") != "inconclusive"):
        raise ValueError("Missing linked CREATE observations")


if __name__ == "__main__":
    import json
    import sys
    import runpy

    here = Path(__file__).resolve().parent
    folder = Path(sys.argv[1])
    require(json.loads((folder / "result.json").read_text()),
            json.loads((folder / "create-journey.json").read_text()),
            runpy.run_path(str(here.parent / "m1-unattended" / "registered_oracle.py")),
            runpy.run_path(str(here / "journey.py")))
    print("Case P G3-4 through G3-10 engineering checks passed. Independent review remains open.")
