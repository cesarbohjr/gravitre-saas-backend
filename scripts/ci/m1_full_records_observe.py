"""Record what a disposable CRM journey did, without changing it.

``attach`` adds imports to the prepared scratch fixture. At run time the module logs
every product API request (time, signed-in user, method, path, status) and every
scheduler tick, and saves the provider request log and the planted-truth manifest.
Bodies and tokens are never recorded.
"""
import base64
import json
import os
import sys
import time
from pathlib import Path


def _append(name, row):
    with (Path(os.environ["HOME"]) / f"raw-{name}.jsonl").open("a") as out:
        out.write(json.dumps({"at": time.time(), "pid": os.getpid(),
                              "evidence": _label(os.environ.get("S2_EVIDENCE", "")), **row}, default=str) + "\n")


def _label(evidence):
    path = Path(evidence)
    return path.stem if path.parent == Path(os.environ["HOME"]) else f"{path.parent.name}-{path.stem}"


def _user(header):
    try:
        body = header.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))).get("sub")
    except (IndexError, ValueError, AttributeError):
        return None


def log_requests(client_class):
    send = client_class.send

    def logged(self, request, **kwargs):
        started, status = time.time(), None
        try:
            response = send(self, request, **kwargs)
            status = response.status_code
            return response
        finally:
            _append("requests", {"started_at": started, "user_id": _user(request.headers.get("authorization")),
                                 "method": request.method, "path": request.url.path, "status": status})

    client_class.send = logged


def log_ticks(tick):
    async def logged(**kwargs):
        result, error = None, None
        try:
            result = await tick(**kwargs)
            return result
        except BaseException as exc:
            error = type(exc).__name__
            raise
        finally:
            _append("ticks", {"clock": kwargs["clock"].isoformat(), "result": result, "error": error})

    return logged


def save(evidence_path, evidence, snapshot, manifest):
    label = _label(str(evidence_path))
    row = {"provider": snapshot, "planted_truth": manifest}
    if label != Path(evidence_path).stem:
        row["evidence"] = evidence  # a control kept in its own folder is not exported otherwise
    (Path(os.environ["HOME"]) / f"raw-{label}.json").write_text(json.dumps(row, default=str))


def _once(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"Observation point changed in {path.name}")
    path.write_text(text.replace(old, new))


def attach(fixture):
    client = "from fastapi.testclient import TestClient"
    for name in ("s2_unattended.py", "s2_child.py"):
        _once(fixture / name, client, client + "; import m1_full_records_observe as observed; observed.log_requests(TestClient)")
    write = "    out.write_text(json.dumps(evidence, indent=2, default=str))"
    _once(fixture / "s2_unattended.py", write,
          write + '\n    observed.save(out, evidence, snap, ds.manifest(AS_OF, "acme"))')
    tick = fixture / "m1_scheduler_tick.py"
    tick.write_text(tick.read_text() + "\n\nfrom m1_full_records_observe import log_ticks\n"
                                       "run_product_tick = log_ticks(run_product_tick)\n")
    (fixture / Path(__file__).name).write_text(Path(__file__).read_text())


if __name__ == "__main__":
    attach(Path(sys.argv[1]))
