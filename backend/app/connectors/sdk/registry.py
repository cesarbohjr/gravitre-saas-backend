"""Partner SDK registry: catalog metadata, executors, scopes and readiness ownership."""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
import logging
import re
from threading import RLock
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.capability_ontology.registry import VendorCapabilityBinding

from app.connectors.sdk.handlers import ToolExecutor
from app.connectors.sdk.manifest import ConnectorManifest, WriteVerificationDefinition, parse_manifest
from app.services.agent_tool_permissions import ACTION_REQUIRED_SCOPES
from app.services.tool_types import (
    NormalizedResult, ToolAuthExpiredError, ToolContext, ToolPermissionDeniedError,
    ToolValidationError,
)

logger = logging.getLogger(__name__)

# Trusted package code supplies this callback. A manifest, tenant row or a
# model-generated argument cannot assert that an account is ready.
PartnerReadinessCheck = Callable[..., bool]
# Trusted package code (not the manifest, model, or user-supplied arguments)
# resolves the canonical non-secret account identity from authenticated
# connector credentials/provenance. Returning None earns no Objective credit.
PartnerMeasurementIdentity = Callable[[Any, str, dict[str, Any]], str | None]

_LOCK = RLock()
_PARTNER_EXECUTORS: dict[str, ToolExecutor] = {}
_PARTNER_MANIFESTS: dict[str, ConnectorManifest] = {}
_VENDOR_BY_ACTION: dict[str, str] = {}
_PUBLIC_ACTIONS: dict[str, Any] = {}
_PUBLIC_READINESS: dict[str, PartnerReadinessCheck | None] = {}
_PUBLIC_MEASUREMENT_IDENTITY: dict[str, PartnerMeasurementIdentity] = {}
_PLANNER_BINDINGS: dict[str, tuple[VendorCapabilityBinding, ...]] = {}
_OWNED_SCOPES: dict[str, list[str]] = {}
_OWNED_SCHEMAS: set[str] = set()
_REVISION = 0
_RESERVED = frozenset({"platform", "assistant", "browser", "browser_agent", "mcp", "email", "webhook"})


def _schema(action: Any) -> dict[str, Any]:
    schema = deepcopy(action.input_schema) or {"type": "object", "properties": {}, "additionalProperties": False}
    if schema.get("type") != "object" or not isinstance(schema.get("properties", {}), dict):
        raise ValueError(f"action {action.id!r} inputSchema must describe an object")
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    if not isinstance(required, list) or any(not isinstance(key, str) or key not in properties for key in required):
        raise ValueError(f"action {action.id!r} has invalid required inputSchema properties")
    return schema


def _public_catalog(manifest: ConnectorManifest) -> Any:
    from app.connectors.action_catalog.models import ActionSpec, VendorCatalogSpec
    from app.services.catalog_write_authority import action_name_indicates_write, catalog_scopes_indicate_mutation

    reads, writes = [], []
    vendor = manifest.vendor
    for action in manifest.actions:
        key = f"{vendor}.{action.id}"
        scopes = tuple(manifest.scopes_for_action(key))
        if any(not isinstance(scope, str) or not scope or
               not (scope.startswith(f"{vendor}:") or scope == key) for scope in scopes):
            raise ValueError(f"action {key!r} declares a scope outside its vendor")
        write = (action.kind != "read" or action.requires_approval or action.destructive
                 or catalog_scopes_indicate_mutation(scopes) or action_name_indicates_write(key))
        if write and any(scope not in {f"{vendor}:*", key} and
                         not catalog_scopes_indicate_mutation((scope,)) for scope in scopes):
            raise ValueError(f"write action {key!r} requires write-specific or exact-action scopes")
        spec = ActionSpec(
            id=key, name=action.name, description=action.description,
            tier="v2" if write else "v1", kind="write" if write else "read",
            scopes=scopes, idempotent=action.idempotent, destructive=action.destructive,
            requires_approval=write, input_schema=_schema(action),
            governance_classification="approval_required" if write else "read_only",
            risk_class="partner_write_requires_approval" if write else "",
        )
        (writes if write else reads).append(spec)
    return VendorCatalogSpec(
        vendor=vendor, display_name=manifest.name, category="Partner connectors",
        api_docs_url=manifest.homepage_url or "", v1=tuple(reads), v2=tuple(writes),
        v3=(), demo_workflows=(), shipped=bool(reads or writes),
    )


def _validate_verification(manifest: ConnectorManifest, specs: dict[str, Any]) -> None:
    """Reject incomplete/unsafe proof declarations before publishing anything."""
    def valid_name(name: str) -> bool:
        return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name)) and name != "connector_id"

    def valid_path(path: str) -> bool:
        return bool(path) and all(valid_name(part) for part in path.split("."))

    vendor = manifest.vendor
    for action in manifest.actions:
        proof = action.write_verification
        if proof is None:
            continue
        write = specs[f"{vendor}.{action.id}"]
        read = specs.get(f"{vendor}.{proof.read_action}")
        if write.kind != "write" or write.destructive or read is None or read.kind != "read":
            raise ValueError("writeVerification requires a non-destructive write and same-package read")
        if (not valid_name(proof.record_id_param) or not valid_name(proof.read_id_param)
                or not valid_path(proof.record_path) or not valid_name(proof.record_id_field)
                or not proof.fields or any(not valid_name(a) or not valid_path(b) for a, b in proof.fields.items())
                or proof.record_id_param in proof.fields
                or proof.record_id_field in proof.fields.values()
                or len(set(proof.fields.values())) != len(proof.fields)):
            raise ValueError("invalid writeVerification record or assertion mapping")
        write_schema = write.input_schema
        read_schema = read.input_schema
        props = set(write_schema.get("properties", {})) - {"connector_id"}
        if (props != {proof.record_id_param, *proof.fields}
                or proof.record_id_param not in write_schema.get("required", [])
                or not set(proof.fields).intersection(write_schema.get("required", []))
                or write_schema.get("additionalProperties") is not False
                or proof.read_id_param not in read_schema.get("properties", {})
                or set(read_schema.get("required", [])) != {proof.read_id_param}):
            raise ValueError("writeVerification must cover the closed write schema and exact read ID")


def _validate_new_namespace(manifest: ConnectorManifest, registered: set[str], catalog: dict) -> None:
    from app.intelligence_packs.shared.auth_mode import canonical_connector_vendor
    from app.connectors.nango_registry import get_nango_connector_spec
    from app.connectors.action_catalog.native_actions import NATIVE_ACTION_SPECS

    vendor = manifest.vendor
    known_keys = registered | set(ACTION_REQUIRED_SCOPES) | set(NATIVE_ACTION_SPECS)
    if (vendor in _RESERVED or canonical_connector_vendor(vendor) != vendor or vendor in catalog
            or get_nango_connector_spec(vendor) is not None
            or any(key.partition(".")[0] == vendor for key in known_keys)):
        raise ValueError(f"connector namespace already owned: {vendor}")
    from app.services.tool_registry import _build_agent_tool_specs

    known_names = set(_build_agent_tool_specs())
    known_names.update(key.replace(".", "_") for key in known_keys)
    known_names.update(
        (action.id if action.id.startswith(f"{v}.") else f"{v}.{action.id}").replace(".", "_")
        for v, spec in catalog.items() for action in spec.all_actions()
    )
    for key in manifest.action_keys():
        name = key.replace(".", "_")
        if len(name) > 64 or not re.fullmatch(r"[a-z0-9_]+", name):
            raise ValueError(f"invalid chat tool name from {key!r}")
        if name in known_names:
            raise ValueError(f"chat tool name collision: {name}")
        known_names.add(name)


def _planner_bindings(manifest: ConnectorManifest, specs: dict[str, Any],
                      declarations: dict[str, str]) -> dict[str, VendorCapabilityBinding]:
    """Trusted bootstrap maps existing planner capabilities to package-local action IDs."""
    from app.capability_ontology.registry import CAPABILITY_REGISTRY, VendorCapabilityBinding

    actions = {action.id: action for action in manifest.actions}
    result = {}
    for key, local_id in declarations.items():
        definition = CAPABILITY_REGISTRY.get(key)
        action = actions.get(local_id)
        spec = specs.get(f"{manifest.vendor}.{local_id}")
        if (definition is None or definition.chat_tool or definition.fixed_parameters
                or action is None or spec is None or spec.destructive
                or spec.kind != definition.kind or action.kind != definition.kind
                or any(b.vendor == manifest.vendor for b in definition.bindings)):
            raise ValueError("invalid planner capability or package action")
        if spec.kind == "write" and not (spec.requires_approval and action.write_verification):
            raise ValueError("planner writes require approval and verified readback")
        result[key] = VendorCapabilityBinding(manifest.vendor, spec.id, spec.name, kind=spec.kind)
    return result


def partner_planner_bindings(capability_id: str) -> tuple[VendorCapabilityBinding, ...]:
    with _LOCK:
        return _PLANNER_BINDINGS.get(capability_id, ())


def register_partner_connector(
    manifest: ConnectorManifest,
    handlers: dict[str, ToolExecutor],
    *,
    readiness: PartnerReadinessCheck | None = None,
    measurement_identity: PartnerMeasurementIdentity | None = None,
    planner_bindings: dict[str, str] | None = None,
    internal_legacy: bool = False,
) -> None:
    """Register a trusted package atomically. A missing readiness callback blocks execution.

    New SDK packages own a fresh vendor namespace and enter the canonical catalog.
    Optional planner_bindings come from trusted server bootstrap only. Neither
    partner JSON nor a handler name may claim a capability. They grant no scopes.
    Optional measurement identity opts an existing-record write into the shared
    receipt path only when the matching recipe and independent provider read
    also prove the same scoped identity. Unknown identity leaves credit at zero.
    Only pre-existing, bundled server adapters with independent guards should use
    internal_legacy; this option is never populated from a partner manifest.
    """
    global _REVISION
    from app.connectors.action_catalog.registry import get_vendor_catalog
    from app.connectors.action_catalog.extensions import (
        ACTION_SCHEMA_EXTENSIONS, register_action_schemas, register_partner_catalog,
    )
    from app.services.tool_service import list_registered_actions

    # A caller cannot mutate the registered manifest after validation.
    manifest = parse_manifest(manifest.model_dump(by_alias=True))
    expected = {action.id for action in manifest.actions}
    missing = expected - handlers.keys()
    if missing:
        raise ValueError(f"manifest declares action {sorted(missing)[0]!r} but no handler was provided")
    if handlers.keys() - expected:
        raise ValueError("handler supplied for undeclared action")
    if any(not callable(handler) for handler in handlers.values()):
        raise ValueError("each action handler must be callable")
    if readiness is not None and not callable(readiness):
        raise ValueError("readiness must be a trusted callable")
    if measurement_identity is not None and not callable(measurement_identity):
        raise ValueError("measurement identity must be a trusted callable")
    if measurement_identity is not None and readiness is None:
        raise ValueError("measurement identity requires verified SDK readiness")
    if internal_legacy and (readiness is not None or measurement_identity is not None):
        raise ValueError("legacy internal registration cannot declare SDK readiness or measurement identity")

    declarations = dict(planner_bindings or {})
    if declarations and (internal_legacy or readiness is None):
        raise ValueError("planner bindings require a public package with readiness")
    vendor = manifest.vendor
    with _LOCK:
        if vendor in _PARTNER_MANIFESTS:
            raise ValueError(f"partner vendor already registered: {vendor}")
        if any(key in _PARTNER_EXECUTORS for key in manifest.action_keys()):
            raise ValueError("partner action already registered")
        registered = set(list_registered_actions())
        catalog = get_vendor_catalog()
        specs = {}
        if not internal_legacy:
            _validate_new_namespace(manifest, registered, catalog)
            vendor_spec = _public_catalog(manifest)
            specs = {spec.id: spec for spec in vendor_spec.all_actions()}
            _validate_verification(manifest, specs)

        bindings = _planner_bindings(manifest, specs, declarations) if declarations else {}
        if measurement_identity is None and any(b.kind == "write" for b in bindings.values()):
            raise ValueError("planner writes require a trusted measurement identity")

        # Prepare all metadata, executors and scopes before publication. Legacy
        # bundled fallbacks must never replace built-in permission/schema owners.
        executors = {}
        scopes = {}
        schemas = {}
        for action in manifest.actions:
            key = f"{vendor}.{action.id}"
            if internal_legacy:
                executors[key] = wrap_handler(manifest, action.id, handlers[action.id])
                if key not in ACTION_REQUIRED_SCOPES and key not in registered:
                    scopes[key] = manifest.scopes_for_action(key)
                if action.input_schema and key not in registered and key not in ACTION_SCHEMA_EXTENSIONS:
                    from app.connectors.action_catalog.registry import get_action_spec
                    if get_action_spec(key) is None:
                        schemas[key] = deepcopy(action.input_schema)
            else:
                spec = specs[key]
                executors[key] = _guarded_handler(manifest, action.id, handlers[action.id], spec, readiness)
                scopes[key] = list(spec.scopes)

        if internal_legacy:
            if schemas:
                register_action_schemas(schemas)
        else:
            # Publish the catalog before action keys. Readers of action keys
            # take _LOCK, so they cannot cache a partially registered package.
            register_partner_catalog(vendor_spec)
            _PUBLIC_ACTIONS.update(specs)
            _PUBLIC_READINESS[vendor] = readiness
            for capability, binding in bindings.items():
                _PLANNER_BINDINGS[capability] = (*_PLANNER_BINDINGS.get(capability, ()), binding)
            if measurement_identity is not None:
                _PUBLIC_MEASUREMENT_IDENTITY[vendor] = measurement_identity
        ACTION_REQUIRED_SCOPES.update(scopes)
        _OWNED_SCOPES.update(scopes)
        _OWNED_SCHEMAS.update(schemas)
        _PARTNER_EXECUTORS.update(executors)
        _VENDOR_BY_ACTION.update({key: vendor for key in executors})
        _PARTNER_MANIFESTS[vendor] = manifest
        _REVISION += 1
    logger.info("registered partner connector vendor=%s version=%s actions=%s",
                vendor, manifest.version, manifest.action_keys())


def get_partner_executor(action: str) -> ToolExecutor | None:
    with _LOCK:
        return _PARTNER_EXECUTORS.get(action)


def get_public_partner_executor(action: str) -> ToolExecutor | None:
    """Public catalog-owned executors must win over org-private same-name bundles."""
    with _LOCK:
        return _PARTNER_EXECUTORS.get(action) if action in _PUBLIC_ACTIONS else None


def get_public_partner_action(action: str) -> Any | None:
    with _LOCK:
        spec = _PUBLIC_ACTIONS.get(action)
        return deepcopy(spec) if spec is not None else None


def get_public_partner_verification(action: str) -> WriteVerificationDefinition | None:
    with _LOCK:
        if action not in _PUBLIC_ACTIONS:
            return None
        vendor = _VENDOR_BY_ACTION[action]
        manifest = _PARTNER_MANIFESTS[vendor]
        definition = next(item for item in manifest.actions if f"{vendor}.{item.id}" == action)
        proof = definition.write_verification
        return proof.model_copy(deep=True) if proof is not None else None


def public_partner_has_readiness(action: str) -> bool | None:
    with _LOCK:
        if action not in _PUBLIC_ACTIONS:
            return None
        return _PUBLIC_READINESS.get(_VENDOR_BY_ACTION[action]) is not None


def list_partner_actions() -> list[str]:
    with _LOCK:
        return sorted(_PARTNER_EXECUTORS)


def partner_registry_revision() -> int:
    with _LOCK:
        return _REVISION


def get_partner_manifest(vendor: str) -> ConnectorManifest | None:
    with _LOCK:
        manifest = _PARTNER_MANIFESTS.get(vendor)
        return manifest.model_copy(deep=True) if manifest is not None else None


def _row_matches(row: Any, vendor: str, org_id: str, environment_name: str) -> bool:
    return (isinstance(row, dict) and bool(row.get("id")) and bool(org_id)
            and str(row.get("org_id") or "") == org_id
            and str(row.get("vendor") or row.get("type") or "") == vendor
            and row.get("environment") == environment_name
            and row.get("status") in {"active", "connected", "healthy", "syncing"})


def public_partner_measurement_identity(client: Any, org_id: str, row: Any) -> str | None:
    """Resolve a scoped SDK account using the trusted registered package.

    The callback must verify the provider account against authenticated
    credentials/connection provenance, not just echo a configurable value.
    It must return a stable canonical non-secret slug. No readiness, no
    registration, malformed or unverifiable identity all earn zero credit.
    The independent measurement READ must separately attest this same account.
    """
    if (client is None or not isinstance(row, dict) or not isinstance(org_id, str)
            or not org_id or org_id != org_id.strip()):
        return None
    vendor = str(row.get("vendor") or row.get("type") or "")
    if (row.get("vendor") not in (None, "", vendor) or row.get("type") not in (None, "", vendor)
            or not isinstance(row.get("id"), str) or not row["id"] or row["id"] != row["id"].strip()
            or not isinstance(row.get("environment"), str) or not row["environment"]
            or row["environment"] != row["environment"].strip()
            or not _row_matches(row, vendor, org_id, row["environment"])):
        return None
    with _LOCK:
        callback = _PUBLIC_MEASUREMENT_IDENTITY.get(vendor)
        ready = _PUBLIC_READINESS.get(vendor)
    if callback is None or ready is None:
        return None
    try:
        identity = callback(client, org_id, deepcopy(row))
    except Exception:
        return None
    if (type(identity) is not str or not re.fullmatch(r"[a-z0-9_-]{1,128}", identity)):
        return None
    with _LOCK:
        if _PUBLIC_MEASUREMENT_IDENTITY.get(vendor) is not callback or _PUBLIC_READINESS.get(vendor) is not ready:
            return None
    return identity


def public_partner_readiness(
    client: Any, org_id: str, row: dict, settings: Any, *,
    environment_name: str, force_live: bool, action_key: str | None = None,
) -> dict[str, Any] | None:
    """Canonical SDK readiness branch. None means this is not an SDK-owned vendor."""
    vendor = str(row.get("vendor") or row.get("type") or "")
    with _LOCK:
        if vendor not in _PUBLIC_READINESS:
            return None
        callback = _PUBLIC_READINESS[vendor]
        specs = [spec for key, spec in _PUBLIC_ACTIONS.items()
                 if _VENDOR_BY_ACTION.get(key) == vendor and (action_key is None or key == action_key)]
    reason = None
    if not specs:
        reason = "unsupported_action"
    elif callback is None:
        reason = "partner_readiness_unconfigured"
    elif not _row_matches(row, vendor, org_id, environment_name):
        reason = "connector_not_connected"
    else:
        try:
            # Vendor-level discovery is conservative: every advertised action must
            # have verified authorization; action-specific dispatch checks again.
            if not all(callback(client, org_id, deepcopy(row), settings, environment_name=environment_name,
                                force_live=force_live, action_key=spec.id) is True for spec in specs):
                reason = "partner_authorization_unverified"
        except PermissionError:
            raise
        except Exception:
            reason = "partner_authorization_unverified"
    available = reason is None
    return {"available": available, "configured": callback is not None, "reason": reason,
            "read_available": available and any(spec.kind == "read" for spec in specs),
            "write_available": available and any(spec.kind == "write" for spec in specs)}


def clear_partner_registry() -> None:
    """Test-only cleanup: remove only SDK-owned scopes/catalog entries/schemas."""
    global _REVISION
    from app.connectors.action_catalog.extensions import unregister_action_schemas, unregister_partner_catalog

    with _LOCK:
        for vendor in list(_PUBLIC_READINESS):
            unregister_partner_catalog(vendor)
        if _OWNED_SCHEMAS:
            unregister_action_schemas(_OWNED_SCHEMAS)
        for key, scopes in _OWNED_SCOPES.items():
            if ACTION_REQUIRED_SCOPES.get(key) == scopes:
                ACTION_REQUIRED_SCOPES.pop(key, None)
        _PARTNER_EXECUTORS.clear()
        _PARTNER_MANIFESTS.clear()
        _VENDOR_BY_ACTION.clear()
        _PUBLIC_ACTIONS.clear()
        _PUBLIC_READINESS.clear()
        _PLANNER_BINDINGS.clear()
        _PUBLIC_MEASUREMENT_IDENTITY.clear()
        _OWNED_SCOPES.clear()
        _OWNED_SCHEMAS.clear()
        _REVISION += 1


def wrap_handler(manifest: ConnectorManifest, action_id: str, handler: ToolExecutor) -> ToolExecutor:
    """Enforce normalized result identity for every SDK registration path."""
    action_key = f"{manifest.vendor}.{action_id}"

    def _wrapped(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
        result = handler(ctx, params)
        if not isinstance(result, NormalizedResult) or result.action != action_key:
            raise ToolValidationError(f"handler must return a normalized result for {action_key!r}")
        return result
    return _wrapped


def resolve_public_partner_connector(ctx: ToolContext, action: str, params: dict[str, Any]) -> dict:
    """Resolve and pin an SDK account before approval scope and durable dispatch."""
    from app.connectors.repository import get_connector, get_connector_by_type

    vendor = action.split(".", 1)[0]
    if get_public_partner_action(action) is None or ctx.client is None or not ctx.org_id:
        raise ToolAuthExpiredError("Partner connector is not available")
    if ctx.connector_id and params.get("connector_id") and str(params["connector_id"]) != str(ctx.connector_id):
        raise ToolPermissionDeniedError("Partner action cannot override the bound connector")
    requested = params.get("connector_id") or ctx.connector_id
    if requested:
        row = get_connector(ctx.client, ctx.org_id, str(requested), environment_name=ctx.environment_name)
    else:
        row = get_connector_by_type(ctx.client, ctx.org_id, vendor, environment_name=ctx.environment_name)
    if (not _row_matches(row, vendor, ctx.org_id, ctx.environment_name)
            or (requested and str(row["id"]) != str(requested))):
        raise ToolAuthExpiredError("Partner connector is not available in this tenant/environment")
    return row


def _guarded_handler(
    manifest: ConnectorManifest, action_id: str, handler: ToolExecutor,
    spec: Any, readiness: PartnerReadinessCheck | None,
) -> ToolExecutor:
    action = spec.id
    vendor = manifest.vendor
    wrapped = wrap_handler(manifest, action_id, handler)

    def _invoke(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
        from app.connectors.rate_limit import enforce_rate_limit
        from app.services.agent_tool_permissions import assert_agent_tool_permission
        from app.services.write_authority import current_write_authority

        if get_public_partner_executor(action) is not _invoke:
            raise ToolAuthExpiredError("Partner registration changed before execution")
        # Registration is not approval. New SDK writes are never shadow-authorized.
        if spec.requires_approval:
            authority = current_write_authority()
            if authority is None or authority.kind not in {"human", "run"} or not authority.ref:
                raise ToolPermissionDeniedError("Partner write requires explicit approved authority")
            if authority.kind == "run":
                from app.services.canvas_write_gate import require_approved_authority_run
                if not ctx.run_id:
                    raise ToolPermissionDeniedError("Partner write requires an approved run")
                require_approved_authority_run(client=ctx.client, org_id=ctx.org_id,
                                              run_id=ctx.run_id, authority_ref=authority.ref)
        if readiness is None or ctx.client is None or not ctx.org_id:
            raise ToolAuthExpiredError("Partner connector readiness is not verified")
        row = resolve_public_partner_connector(ctx, action, params)
        cid = str(row["id"])
        bound = replace(ctx, connector_id=cid)
        # Recheck against the resolved connector before provider readiness I/O.
        assert_agent_tool_permission(bound, action, cid, vendor)
        verdict = public_partner_readiness(ctx.client, ctx.org_id, row, ctx.settings,
                                           environment_name=ctx.environment_name,
                                           force_live=True, action_key=action)
        if not verdict or not verdict["available"]:
            raise ToolAuthExpiredError("Partner connector authorization or scope is not verified")
        enforce_rate_limit(ctx.client, ctx.org_id, vendor, vendor, cid)
        if get_public_partner_executor(action) is not _invoke:
            raise ToolAuthExpiredError("Partner registration changed before execution")
        result = wrapped(bound, {**params, "connector_id": cid})
        if result.connector_id is not None and str(result.connector_id) != cid:
            raise ToolValidationError("Partner result connector identity mismatch")
        return replace(result, connector_id=cid)

    return _invoke
