"""Supervisor for one already-authorized Acceptance dummy. No invitations."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from checkpoint_bridge import serve
from checkpoint_identity import ReservedIdentityReader


def run_witness(request, rest, subject, workspace, token, anon, admin):
    reader = ReservedIdentityReader(request, rest, subject=subject, workspace=workspace,
                                    bearer=token, anon=anon, admin=admin)
    source = Path(__file__).resolve().parents[2]
    script = Path(__file__).with_name("nexus_qa_hosted_worker.sh")
    # Network-isolated user cannot inspect the supervisor's processes or secret environment.
    with tempfile.TemporaryDirectory(prefix="nexus-", dir="/tmp") as d:
        os.chmod(d, 0o750)
        subprocess.run(["sudo", "chgrp", "nexuscheck", d], check=True)
        path = str(Path(d) / "w.sock")
        token_file = Path(d) / "token"
        token_file.write_text(token)
        os.chmod(token_file, 0o640)
        subprocess.run(["sudo", "chgrp", "nexuscheck", str(token_file)], check=True)
        server, thread = serve(path, reader)
        try:
            subprocess.run(["sudo", "chgrp", "nexuscheck", path], check=True)
            result = subprocess.run(["sudo", "unshare", "--net", "--", "bash", str(script),
                                     str(source), shutil.which("python"), path, str(token_file),
                                     subject, workspace], check=False, timeout=170,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)
            if result.returncode:
                # Do not publish pytest exceptions or any worker output containing credentials.
                flags = ("deps", "collect", "runtime", "passed")
                steps = [s for s in flags if f"NEXUS_STAGE:{s}\n" in result.stdout]
                print(f"Checkpoint worker did not pass: last stage={steps[-1] if steps else 'init'}", flush=True)
                raise RuntimeError("checkpoint worker refused")
            if "NEXUS_STAGE:passed\n" not in result.stdout:
                raise RuntimeError("checkpoint worker produced no verdict")
            print("Both checkpoint acknowledgments passed using fresh Acceptance identity and membership reads.", flush=True)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
