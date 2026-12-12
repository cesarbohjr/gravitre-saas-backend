"""DIAGNOSTIC ONLY (not a pass): strip runtime keys from approved-write invoke params; log scope result,
ToolValidationError and WriteIdempotencyUnavailable messages, and the durable handoff RPC verdict."""
import runpy, sys, json, traceback
sys.path.insert(0, ".")
from app.services import tool_types, tool_service, workflow_approval_scope as was, write_invoke_idempotency as wii
from app.services.catalog_write_authority import invoke_action_requires_write_approval
def _site(n): return " | ".join(f"{f.filename.split('backend/')[-1]}:{f.lineno}:{f.name}" for f in traceback.extract_stack()[-n-1:-1])
for cls, tag in ((tool_types.ToolValidationError, "DIAG_TVE"), (wii.WriteIdempotencyUnavailable, "DIAG_WIU")):
    def mk(orig, tag):
        def _i(self, *a, **k):
            print(tag, repr(a)[:300], "<-", _site(4), flush=True); orig(self, *a, **k)
        return _i
    cls.__init__ = mk(cls.__init__, tag)
_ob = was.block_invoke_by_approval_scope
def _wb(**kw):
    r = _ob(**kw); print("DIAG_SCOPE_RESULT", r, flush=True); return r
was.block_invoke_by_approval_scope = _wb
_op = tool_service.params_for_step
def _wp(step_type, config, parameters, **kw):
    out = _op(step_type, config, parameters, **kw); cfg = config or {}
    action = str(cfg.get("action") or cfg.get("tool_action") or "")
    bound = set((cfg.get("params") or {}).keys()) | set((cfg.get("param_sources") or {}).keys())
    if step_type == "invoke_tool" and parameters.get("approval_scope") and invoke_action_requires_write_approval(action):
        for k in ("upstream_outputs", "skipped_nodes"):
            if k not in bound: out.pop(k, None)
    return out
tool_service.params_for_step = _wp
import app.workflows.handlers as h
h.params_for_step = _wp
from supabase import Client  # noqa
import postgrest
_orpc = None
def patch_rpc():
    from supabase.client import SyncClient
    o = SyncClient.rpc
    def r(self, fn, params=None, *a, **k):
        q = o(self, fn, params, *a, **k)
        if fn == "stage_durable_core_handoff":
            ex = q.execute
            def e(*aa, **kk):
                res = ex(*aa, **kk); print("DIAG_RPC", fn, {k2: v for k2, v in (params or {}).items() if k2 in ("p_step_key", "p_action_key")}, "->", res.data, flush=True); return res
            q.execute = e
        return q
    SyncClient.rpc = r
try: patch_rpc()
except Exception as exc: print("DIAG_RPC_PATCH_FAILED", exc)
runpy.run_path(sys.argv[1], run_name="__main__")
