"""Training API: datasets, jobs, and custom instructions."""
from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from supabase import create_client
from app.core.db import shared_service_client

from app.auth.dependencies import get_current_user, get_org_context, require_admin
from app.config import Settings, get_settings
from app.core.supabase_response import response_error
from app.services.agent_finetune_service import assign_trained_model_to_agent, list_deployable_fine_tuned_models
from app.services.handoff_service import get_agent
from app.services.external_dataset_providers import (
    inspect_external_dataset,
    list_external_dataset_providers,
    search_external_datasets,
)
from app.services.dataset_target_validation import require_dataset_target
from app.services.training_service import (
    invalidate_instruction_cache,
    is_schema_unavailable_error,
    list_custom_instructions,
    list_training_datasets,
    list_training_jobs,
    list_workflow_agents as list_training_workflow_agents,
)
from app.workflows.audit import write_audit_event
from app.workers.queue import enqueue_training_job
from app.workers.training_worker import create_training_worker

router = APIRouter(prefix="/api/training", tags=["training"])


class DatasetCreateRequest(BaseModel):
    name: str = Field(..., min_length=1)
    type: str = Field(..., pattern="^(examples|documents|feedback)$")
    description: str | None = None


class DatasetRecordsRequest(BaseModel):
    records: list[dict]


class DatasetBindingCreateRequest(BaseModel):
    purpose: str = Field(
        ...,
        pattern="^(reference|benchmark|runtime_retrieval|rag|evaluation|testing|fine_tuning|training|synthetic|agent_benchmarking)$",
    )
    target_type: str = Field(
        ...,
        alias="targetType",
        pattern="^(agent|model|department|evaluation|play|workflow)$",
    )
    target_id: str = Field(..., alias="targetId", min_length=1)
    metadata: dict = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class ExternalDatasetReferenceCreateRequest(BaseModel):
    provider: str = Field(..., min_length=1)
    dataset_id: str = Field(..., alias="datasetId", min_length=1)
    purpose: str = Field(
        ...,
        pattern="^(reference|benchmark|runtime_retrieval|rag|evaluation|testing|fine_tuning|training|synthetic|agent_benchmarking)$",
    )
    target_type: str = Field(
        ...,
        alias="targetType",
        pattern="^(agent|model|department|evaluation|play|workflow)$",
    )
    target_id: str = Field(..., alias="targetId", min_length=1)
    access_mode: str = Field(
        default="reference",
        alias="accessMode",
        pattern="^(reference|sample|index)$",
    )
    metadata: dict = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class DocumentImportRequest(BaseModel):
    documents: list[dict] = Field(default_factory=list)


class JobCreateRequest(BaseModel):
    dataset_id: str
    model_base: str


InstructionKind = Literal["guidance", "guardrail"]
InstructionDepartment = Literal[
    "sales",
    "marketing",
    "customer_success",
    "operations",
    "finance",
    "engineering",
    "security",
    "general",
]


class InstructionCreateRequest(BaseModel):
    name: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1)
    agent_id: str | None = None
    # Guidance shapes how agents work; a guardrail is a hard limit agents must not cross.
    kind: InstructionKind = "guidance"
    # Roster department id. Ignored when agent_id is set (the agent is more specific).
    department: InstructionDepartment | None = None
    is_active: bool = True


class InstructionUpdateRequest(BaseModel):
    name: str | None = None
    content: str | None = None
    agent_id: str | None = None
    is_active: bool | None = None
    kind: InstructionKind | None = None
    department: InstructionDepartment | None = None


_SCOPE_COLUMNS_MISSING = (
    "Guardrails and department instructions need a database update that has not been applied yet."
)


def _scope_columns_missing(error: object) -> bool:
    text = str(error or "").lower()
    return ("kind" in text or "department" in text) and (
        "does not exist" in text or "schema cache" in text or "pgrst204" in text or "42703" in text
    )


class AgentFineTunedModelRequest(BaseModel):
    trained_model_id: str | None = Field(default=None, alias="trainedModelId")

    model_config = {"populate_by_name": True}


def _is_missing_table_error(error: Exception | None) -> bool:
    return is_schema_unavailable_error(error)


def _raise_if_response_error(response: Any, *, not_found: str | None = None) -> None:
    error = response_error(response)
    if error and _is_missing_table_error(error):
        if not_found:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Training storage is not provisioned. Apply database migrations.",
        )
    if error:
        raise HTTPException(status_code=500, detail=str(error))


_SECRET_METADATA_MARKERS = (
    "token",
    "api_key",
    "apikey",
    "client_secret",
    "password",
    "authorization",
    "credential",
)


def _external_dataset_metadata_is_safe(value: Any) -> bool:
    """External reference metadata must never become a credential store."""
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key or "").strip().lower().replace("-", "_")
            if any(marker in normalized for marker in _SECRET_METADATA_MARKERS):
                return False
            if not _external_dataset_metadata_is_safe(nested):
                return False
        return True
    if isinstance(value, (list, tuple)):
        return all(_external_dataset_metadata_is_safe(item) for item in value)
    if isinstance(value, str):
        lowered = value.lower()
        return not any(
            marker in lowered
            for marker in (
                "token=",
                "api_key=",
                "apikey=",
                "client_secret=",
                "authorization=",
                "bearer ",
            )
        )
    return True


def _require_safe_external_dataset_metadata(metadata: dict[str, Any]) -> None:
    if not _external_dataset_metadata_is_safe(metadata):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="External dataset reference metadata must not contain credentials or secrets.",
        )


@router.get("/external-datasets/providers")
def list_external_dataset_provider_routes(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    providers = list_external_dataset_providers()
    return {
        "providers": providers,
        "count": len(providers),
        "mutation": False,
        "materialization": "explicit_only",
    }


@router.get("/external-datasets/search")
def search_external_dataset_routes(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    provider: str = Query(..., min_length=1),
    q: str = Query(..., min_length=1),
    limit: int = Query(default=20, ge=1, le=50),
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    try:
        rows = search_external_datasets(provider, q, limit=limit)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # provider/network errors stay explicit
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Dataset provider search failed: {exc}",
        ) from exc
    return {
        "provider": provider,
        "query": q,
        "datasets": rows,
        "count": len(rows),
        "mutation": False,
    }


@router.get("/external-datasets/inspect")
def inspect_external_dataset_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    provider: str = Query(..., min_length=1),
    dataset_id: str = Query(..., alias="datasetId", min_length=1),
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    try:
        dataset = inspect_external_dataset(provider, dataset_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Dataset provider inspection failed: {exc}",
        ) from exc
    return {
        "provider": provider,
        "dataset": dataset,
        "mutation": False,
        "materialized": False,
    }


@router.get("/external-datasets/references")
def list_external_dataset_references(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    target_type: str | None = Query(default=None, alias="targetType"),
    target_id: str | None = Query(default=None, alias="targetId"),
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    query = (
        client.table("external_dataset_references")
        .select(
            "id, provider, external_dataset_id, purpose, target_type, target_id, "
            "access_mode, provider_metadata, created_at"
        )
        .eq("org_id", org_id)
        .order("created_at", desc=True)
    )
    if target_type:
        query = query.eq("target_type", target_type)
    if target_id:
        query = query.eq("target_id", target_id)
    rows = query.execute().data or []
    return {"references": list(rows), "count": len(rows)}


@router.post("/external-datasets/references", status_code=status.HTTP_201_CREATED)
def create_external_dataset_reference(
    body: ExternalDatasetReferenceCreateRequest,
    admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin

    _require_safe_external_dataset_metadata(body.metadata)

    try:
        dataset = inspect_external_dataset(body.provider, body.dataset_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Dataset provider inspection failed: {exc}",
        ) from exc

    client = shared_service_client(settings, create_client)
    try:
        require_dataset_target(
            client,
            org_id,
            target_type=body.target_type,
            target_id=body.target_id.strip(),
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    row = {
        "org_id": org_id,
        "provider": body.provider.strip().lower(),
        "external_dataset_id": body.dataset_id.strip(),
        "purpose": body.purpose,
        "target_type": body.target_type,
        "target_id": body.target_id.strip(),
        "access_mode": body.access_mode,
        "provider_metadata": {
            **body.metadata,
            "reference_url": dataset.get("reference_url"),
            "private": bool(dataset.get("private")),
            "gated": bool(dataset.get("gated")),
            "materialized": False,
        },
        "created_by": user.get("user_id"),
    }
    response = (
        client.table("external_dataset_references")
        .upsert(
            row,
            on_conflict="org_id,provider,external_dataset_id,purpose,target_type,target_id",
        )
        .execute()
    )
    _raise_if_response_error(response)
    result = dict((response.data or [row])[0])
    result["materialized"] = False
    return result


@router.delete("/external-datasets/references/{reference_id}")
def delete_external_dataset_reference(
    reference_id: str,
    admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = admin
    client = shared_service_client(settings, create_client)
    response = (
        client.table("external_dataset_references")
        .delete()
        .eq("org_id", org_id)
        .eq("id", reference_id)
        .execute()
    )
    _raise_if_response_error(response)
    return {"ok": True}


@router.get("/datasets")
def list_datasets(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    try:
        return {"datasets": list_training_datasets(client, org_id)}
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/datasets/{dataset_id}")
def get_dataset(
    dataset_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    response = (
        client.table("training_datasets")
        .select("id, name, description, type, status, record_count, created_by, created_at, updated_at")
        .eq("org_id", org_id)
        .eq("id", dataset_id)
        .limit(1)
        .execute()
    )
    if _is_missing_table_error(response_error(response)):
        raise HTTPException(status_code=404, detail="Dataset not found")
    _raise_if_response_error(response)
    if not response.data:
        raise HTTPException(status_code=404, detail="Dataset not found")
    return dict(response.data[0])


@router.post("/datasets", status_code=status.HTTP_201_CREATED)
def create_dataset(
    body: DatasetCreateRequest,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    # Bug fix (2026-09-12): postgrest-py's SyncQueryRequestBuilder (returned
    # by .insert()) has no .select()/.limit() method — chaining them raised
    # an uncaught AttributeError on every call. .insert() already returns the
    # full row by default (returning=representation).
    response = (
        client.table("training_datasets")
        .insert(
            {
                "org_id": org_id,
                "name": body.name.strip(),
                "description": body.description,
                "type": body.type,
                "status": "ready",
                "record_count": 0,
                "created_by": user["user_id"],
            }
        )
        .execute()
    )
    _raise_if_response_error(response)
    return dict((response.data or [{}])[0])


@router.get("/datasets/{dataset_id}/bindings")
def list_dataset_bindings(
    dataset_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    rows = (
        client.table("training_dataset_bindings")
        .select("id, dataset_id, purpose, target_type, target_id, metadata, created_at")
        .eq("org_id", org_id)
        .eq("dataset_id", dataset_id)
        .order("created_at", desc=False)
        .execute()
        .data
        or []
    )
    return {"bindings": list(rows), "count": len(rows)}


@router.post("/datasets/{dataset_id}/bindings", status_code=status.HTTP_201_CREATED)
def create_dataset_binding(
    dataset_id: str,
    body: DatasetBindingCreateRequest,
    admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin
    client = shared_service_client(settings, create_client)

    dataset = (
        client.table("training_datasets")
        .select("id")
        .eq("org_id", org_id)
        .eq("id", dataset_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    try:
        require_dataset_target(
            client,
            org_id,
            target_type=body.target_type,
            target_id=body.target_id.strip(),
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    row = {
        "org_id": org_id,
        "dataset_id": dataset_id,
        "purpose": body.purpose,
        "target_type": body.target_type,
        "target_id": body.target_id.strip(),
        "metadata": body.metadata,
        "created_by": user.get("user_id"),
    }
    response = (
        client.table("training_dataset_bindings")
        .upsert(
            row,
            on_conflict="org_id,dataset_id,purpose,target_type,target_id",
        )
        .execute()
    )
    _raise_if_response_error(response)
    return dict((response.data or [row])[0])


@router.delete("/datasets/{dataset_id}/bindings/{binding_id}")
def delete_dataset_binding(
    dataset_id: str,
    binding_id: str,
    admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = admin
    client = shared_service_client(settings, create_client)
    response = (
        client.table("training_dataset_bindings")
        .delete()
        .eq("org_id", org_id)
        .eq("dataset_id", dataset_id)
        .eq("id", binding_id)
        .execute()
    )
    _raise_if_response_error(response)
    return {"ok": True}


@router.delete("/datasets/{dataset_id}")
def delete_dataset(
    dataset_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    response = (
        client.table("training_datasets")
        .delete()
        .eq("org_id", org_id)
        .eq("id", dataset_id)
        .execute()
    )
    if _is_missing_table_error(response_error(response)):
        return {"ok": True}
    _raise_if_response_error(response)
    return {"ok": True}


@router.post("/datasets/{dataset_id}/records")
def upload_dataset_records(
    dataset_id: str,
    body: DatasetRecordsRequest,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    if not body.records:
        return {"added": 0}
    client = shared_service_client(settings, create_client)
    rows = []
    for record in body.records:
        rows.append(
            {
                "org_id": org_id,
                "dataset_id": dataset_id,
                "input": str(record.get("input") or ""),
                "expected_output": str(record.get("expected_output") or ""),
                "metadata": record.get("metadata") or {},
                "created_by": user["user_id"],
            }
        )
    inserted = client.table("training_records").insert(rows).execute()
    inserted_error = response_error(inserted)
    if inserted_error:
        if _is_missing_table_error(inserted_error):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Training storage is not provisioned. Apply database migrations.",
            )
        raise HTTPException(status_code=500, detail=str(inserted_error))

    update_dataset = (
        client.rpc(
            "increment_training_dataset_record_count",
            {"p_dataset_id": dataset_id, "p_org_id": org_id, "p_increment": len(rows)},
        )
        .execute()
    )
    update_error = response_error(update_dataset)
    if update_error and "function" in str(update_error).lower():
        # Fallback when RPC is not installed yet.
        dataset_resp = (
            client.table("training_datasets")
            .select("record_count")
            .eq("org_id", org_id)
            .eq("id", dataset_id)
            .limit(1)
            .execute()
        )
        current = int((dataset_resp.data or [{}])[0].get("record_count") or 0)
        client.table("training_datasets").update(
            {"record_count": current + len(rows), "status": "ready"}
        ).eq("org_id", org_id).eq("id", dataset_id).execute()
    return {"added": len(rows)}


def _bump_dataset_record_count(client: Any, *, org_id: str, dataset_id: str, increment: int) -> None:
    if increment <= 0:
        return
    update_dataset = (
        client.rpc(
            "increment_training_dataset_record_count",
            {"p_dataset_id": dataset_id, "p_org_id": org_id, "p_increment": increment},
        ).execute()
    )
    update_error = response_error(update_dataset)
    if update_error and "function" in str(update_error).lower():
        dataset_resp = (
            client.table("training_datasets")
            .select("record_count")
            .eq("org_id", org_id)
            .eq("id", dataset_id)
            .limit(1)
            .execute()
        )
        current = int((dataset_resp.data or [{}])[0].get("record_count") or 0)
        client.table("training_datasets").update(
            {"record_count": current + increment, "status": "ready"}
        ).eq("org_id", org_id).eq("id", dataset_id).execute()


@router.post("/datasets/{dataset_id}/import-documents")
def import_documents(
    dataset_id: str,
    body: DocumentImportRequest,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Turn pasted/uploaded document text into training records for document datasets."""
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    if not body.documents:
        return {"added": 0}
    client = shared_service_client(settings, create_client)
    dataset_resp = (
        client.table("training_datasets")
        .select("id, type")
        .eq("org_id", org_id)
        .eq("id", dataset_id)
        .limit(1)
        .execute()
    )
    _raise_if_response_error(dataset_resp)
    if not dataset_resp.data:
        raise HTTPException(status_code=404, detail="Dataset not found")
    dataset_type = str((dataset_resp.data[0] or {}).get("type") or "")
    if dataset_type != "documents":
        raise HTTPException(
            status_code=400,
            detail="Document import only works on datasets with type 'documents'.",
        )

    rows: list[dict[str, Any]] = []
    for doc in body.documents:
        content = str(doc.get("content") or "").strip()
        if not content:
            continue
        title = str(doc.get("title") or "Document").strip() or "Document"
        rows.append(
            {
                "org_id": org_id,
                "dataset_id": dataset_id,
                "input": f"Document: {title}\n\n{content[:12000]}",
                "expected_output": (
                    "Use this document as an authoritative reference when answering related questions. "
                    "Cite the document title and stay faithful to its facts."
                ),
                "metadata": {"source": "document_import", "title": title},
                "created_by": user["user_id"],
            }
        )
    if not rows:
        return {"added": 0}
    inserted = client.table("training_records").insert(rows).execute()
    inserted_error = response_error(inserted)
    if inserted_error:
        if _is_missing_table_error(inserted_error):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Training storage is not provisioned. Apply database migrations.",
            )
        raise HTTPException(status_code=500, detail=str(inserted_error))
    _bump_dataset_record_count(client, org_id=org_id, dataset_id=dataset_id, increment=len(rows))
    return {"added": len(rows)}


@router.post("/datasets/{dataset_id}/import-feedback")
def import_feedback(
    dataset_id: str,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: int = 50,
) -> dict:
    """Import recent chat feedback into a feedback training dataset."""
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    dataset_resp = (
        client.table("training_datasets")
        .select("id, type")
        .eq("org_id", org_id)
        .eq("id", dataset_id)
        .limit(1)
        .execute()
    )
    _raise_if_response_error(dataset_resp)
    if not dataset_resp.data:
        raise HTTPException(status_code=404, detail="Dataset not found")
    dataset_type = str((dataset_resp.data[0] or {}).get("type") or "")
    if dataset_type != "feedback":
        raise HTTPException(
            status_code=400,
            detail="Feedback import only works on datasets with type 'feedback'.",
        )

    feedback_resp = (
        client.table("message_feedback")
        .select("message_id, feedback, reason, corrected_answer, created_at")
        .eq("org_id", org_id)
        .order("created_at", desc=True)
        .limit(max(1, min(limit, 100)))
        .execute()
    )
    feedback_error = response_error(feedback_resp)
    if feedback_error and _is_missing_table_error(feedback_error):
        return {"added": 0, "available": 0}
    if feedback_error:
        raise HTTPException(status_code=500, detail=str(feedback_error))
    feedback_rows = list(feedback_resp.data or [])
    if not feedback_rows:
        return {"added": 0, "available": 0}

    message_ids = [str(r.get("message_id") or "") for r in feedback_rows if r.get("message_id")]
    messages_by_id: dict[str, dict[str, Any]] = {}
    if message_ids:
        msg_resp = (
            client.table("conversation_messages")
            .select("id, role, content, conversation_id, created_at")
            .in_("id", message_ids[:100])
            .execute()
        )
        if not response_error(msg_resp):
            messages_by_id = {str(m["id"]): dict(m) for m in (msg_resp.data or []) if m.get("id")}

    # Prefetch prior user turns so feedback on assistant replies becomes real Q/A pairs.
    conversation_ids = sorted(
        {
            str(m.get("conversation_id") or "")
            for m in messages_by_id.values()
            if m.get("conversation_id")
        }
    )
    prior_user_by_conversation: dict[str, list[dict[str, Any]]] = {}
    for conversation_id in conversation_ids[:40]:
        prior_resp = (
            client.table("conversation_messages")
            .select("id, role, content, created_at")
            .eq("conversation_id", conversation_id)
            .eq("role", "user")
            .order("created_at", desc=False)
            .limit(200)
            .execute()
        )
        if not response_error(prior_resp):
            prior_user_by_conversation[conversation_id] = list(prior_resp.data or [])

    def _prior_user_content(msg: dict[str, Any]) -> str:
        conversation_id = str(msg.get("conversation_id") or "")
        created_at = str(msg.get("created_at") or "")
        candidates = prior_user_by_conversation.get(conversation_id) or []
        prior = ""
        for candidate in candidates:
            cand_at = str(candidate.get("created_at") or "")
            if created_at and cand_at and cand_at > created_at:
                break
            content = str(candidate.get("content") or "").strip()
            if content:
                prior = content
        return prior

    rows: list[dict[str, Any]] = []
    for fb in feedback_rows:
        mid = str(fb.get("message_id") or "")
        msg = messages_by_id.get(mid) or {}
        content = str(msg.get("content") or "").strip()
        if not content:
            continue
        role = str(msg.get("role") or "").strip().lower()
        rating = str(fb.get("feedback") or "").strip().lower()
        reason = str(fb.get("reason") or "").strip()
        corrected = str(fb.get("corrected_answer") or "").strip()
        prior_user = _prior_user_content(msg) if role == "assistant" else ""
        is_positive = rating in {"helpful", "up", "positive", "good"}
        if role == "assistant" and prior_user:
            train_input = prior_user
            if corrected:
                expected = corrected
            elif is_positive:
                expected = content
                if reason:
                    expected = f"{content}\n\n(User note: {reason})"
            else:
                expected = (
                    "Provide a clearer, more accurate, or more actionable answer than the previous reply."
                )
                if reason:
                    expected = f"{expected} User feedback: {reason}"
        else:
            train_input = content
            if corrected:
                expected = corrected
            elif is_positive:
                expected = "Keep this style and substance for similar requests."
                if reason:
                    expected = f"{expected} User note: {reason}"
            else:
                expected = (
                    "Avoid this response pattern. Prefer a clearer, more accurate, or more actionable answer."
                )
                if reason:
                    expected = f"{expected} User feedback: {reason}"
        rows.append(
            {
                "org_id": org_id,
                "dataset_id": dataset_id,
                "input": train_input[:8000],
                "expected_output": expected[:4000],
                "metadata": {
                    "source": "message_feedback",
                    "feedback": rating or "unknown",
                    "message_id": mid,
                    "message_role": role or "unknown",
                },
                "created_by": user["user_id"],
            }
        )
    if not rows:
        return {"added": 0, "available": len(feedback_rows)}
    inserted = client.table("training_records").insert(rows).execute()
    inserted_error = response_error(inserted)
    if inserted_error:
        if _is_missing_table_error(inserted_error):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Training storage is not provisioned. Apply database migrations.",
            )
        raise HTTPException(status_code=500, detail=str(inserted_error))
    _bump_dataset_record_count(client, org_id=org_id, dataset_id=dataset_id, increment=len(rows))
    return {"added": len(rows), "available": len(feedback_rows)}


@router.get("/jobs")
def list_jobs(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    try:
        return {"jobs": list_training_jobs(client, org_id)}
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/jobs/{job_id}")
def get_job(
    job_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    response = (
        client.table("training_jobs")
        .select("id, dataset_id, model_base, status, progress, metrics, started_at, completed_at, error, created_at")
        .eq("org_id", org_id)
        .eq("id", job_id)
        .limit(1)
        .execute()
    )
    if _is_missing_table_error(response_error(response)):
        raise HTTPException(status_code=404, detail="Job not found")
    _raise_if_response_error(response)
    if not response.data:
        raise HTTPException(status_code=404, detail="Job not found")
    return dict(response.data[0])


@router.post("/jobs", status_code=status.HTTP_201_CREATED)
async def create_job(
    body: JobCreateRequest,
    background_tasks: BackgroundTasks,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    # Bug fix (2026-09-12): postgrest-py's SyncQueryRequestBuilder (returned
    # by .insert()) has no .select()/.limit() method — chaining them raised
    # an uncaught AttributeError on every call. .insert() already returns the
    # full row by default (returning=representation).
    response = (
        client.table("training_jobs")
        .insert(
            {
                "org_id": org_id,
                "dataset_id": body.dataset_id,
                "model_base": body.model_base,
                "status": "queued",
                "progress": 0,
                "metrics": {},
                "created_by": user["user_id"],
            }
        )
        .execute()
    )
    _raise_if_response_error(response)
    job = dict((response.data or [{}])[0])
    job_id = str(job.get("id") or "")
    if job_id:
        await enqueue_training_job(job_id)
        # Also run in-process so jobs do not sit in queued when the Redis poller is idle.
        worker = create_training_worker()
        background_tasks.add_task(worker.process_job, job_id)
    return job


@router.post("/jobs/{job_id}/cancel")
def cancel_job(
    job_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    # Bug fix: .update() returns SyncFilterRequestBuilder, which has no
    # .select()/.limit() — chaining them raised AttributeError -> HTTP 500.
    # .update() already returns the full updated row(s) by default.
    client = shared_service_client(settings, create_client)
    response = (
        client.table("training_jobs")
        .update({"status": "failed", "error": "Cancelled by user"})
        .eq("org_id", org_id)
        .eq("id", job_id)
        .execute()
    )
    if _is_missing_table_error(response_error(response)):
        raise HTTPException(status_code=404, detail="Job not found")
    _raise_if_response_error(response)
    if not response.data:
        raise HTTPException(status_code=404, detail="Job not found")
    return dict(response.data[0])


@router.get("/instructions")
def list_instructions(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    try:
        return {"instructions": list_custom_instructions(client, org_id)}
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/instructions/{instruction_id}")
def get_instruction(
    instruction_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    response = (
        client.table("custom_instructions")
        .select("*")
        .eq("org_id", org_id)
        .eq("id", instruction_id)
        .limit(1)
        .execute()
    )
    if _is_missing_table_error(response_error(response)):
        raise HTTPException(status_code=404, detail="Instruction not found")
    _raise_if_response_error(response)
    if not response.data:
        raise HTTPException(status_code=404, detail="Instruction not found")
    return dict(response.data[0])


def _note_instruction(client: object, org_id: str, user: dict, change: str, row: dict, fields: list[str] | None = None) -> None:
    """Who changed what an agent is told. The text itself stays out of the record."""
    write_audit_event(
        client, org_id=org_id, actor_id=user["user_id"], action=f"agent.instruction.{change}", resource_type="custom_instruction",
        resource_id=str(row.get("id") or ""),
        metadata={"name": row.get("name"), "agent_id": row.get("agent_id"), "department": row.get("department"), "kind": row.get("kind") or "guidance",
                  **({"fields": fields} if fields else {})},
    )


@router.post("/instructions", status_code=status.HTTP_201_CREATED)
def create_instruction(
    body: InstructionCreateRequest,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    # Bug fix (2026-09-12): postgrest-py's SyncQueryRequestBuilder (returned
    # by .insert()) has no .select()/.limit() method — chaining them raised
    # an uncaught AttributeError on every call. .insert() already returns the
    # full row by default (returning=representation).
    row = {
        "org_id": org_id,
        "agent_id": body.agent_id,
        "name": body.name.strip(),
        "content": body.content,
        "is_active": body.is_active,
        "created_by": user["user_id"],
        "kind": body.kind,
        "department": None if body.agent_id else body.department,
    }
    legacy_ok = row["kind"] == "guidance" and not row["department"]

    def _insert(payload: dict) -> object:
        return client.table("custom_instructions").insert(payload).execute()

    try:
        response = _insert(row)
        error = response_error(response)
    except Exception as exc:  # noqa: BLE001
        if not _scope_columns_missing(exc):
            raise
        response, error = None, exc
    if error is not None and _scope_columns_missing(error):
        if not legacy_ok:
            raise HTTPException(status_code=409, detail=_SCOPE_COLUMNS_MISSING)
        response = _insert({k: v for k, v in row.items() if k not in ("kind", "department")})
    invalidate_instruction_cache(org_id)
    _raise_if_response_error(response)
    created = dict((response.data or [{}])[0])
    created.setdefault("kind", "guidance")
    created.setdefault("department", None)
    _note_instruction(client, org_id, user, "added", created)
    return created


@router.patch("/instructions/{instruction_id}")
def update_instruction(
    instruction_id: str,
    body: InstructionUpdateRequest,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    if "department" in body.model_fields_set and body.department is None:
        payload["department"] = None
    if "agent_id" in body.model_fields_set and body.agent_id is None:
        payload["agent_id"] = None
    if payload.get("agent_id"):
        payload["department"] = None
    if not payload:
        raise HTTPException(status_code=400, detail="No updates provided")
    # Bug fix: .update() returns SyncFilterRequestBuilder, which has no
    # .select()/.limit() — chaining them raised AttributeError -> HTTP 500.
    # .update() already returns the full updated row(s) by default.
    client = shared_service_client(settings, create_client)
    response = (
        client.table("custom_instructions")
        .update(payload)
        .eq("org_id", org_id)
        .eq("id", instruction_id)
        .execute()
    )
    invalidate_instruction_cache(org_id)
    if _scope_columns_missing(response_error(response)):
        raise HTTPException(status_code=409, detail=_SCOPE_COLUMNS_MISSING)
    if _is_missing_table_error(response_error(response)):
        raise HTTPException(status_code=404, detail="Instruction not found")
    _raise_if_response_error(response)
    if not response.data:
        raise HTTPException(status_code=404, detail="Instruction not found")
    _note_instruction(client, org_id, user, "changed", dict(response.data[0]), sorted(payload))
    return dict(response.data[0])


@router.delete("/instructions/{instruction_id}")
def delete_instruction(
    instruction_id: str,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    response = (
        client.table("custom_instructions")
        .delete()
        .eq("org_id", org_id)
        .eq("id", instruction_id)
        .execute()
    )
    invalidate_instruction_cache(org_id)
    if _is_missing_table_error(response_error(response)):
        return {"ok": True}
    _raise_if_response_error(response)
    for row in response.data or []:
        _note_instruction(client, org_id, user, "removed", dict(row))
    return {"ok": True}


@router.get("/workflow-agents")
def list_workflow_agents(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Workflow agents from agents table (STA-99 assignment targets)."""
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    try:
        return {"agents": list_training_workflow_agents(client, org_id)}
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/fine-tuned-models")
def list_fine_tuned_models_for_agents(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """List deployable fine-tuned LLM models (STA-99)."""
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    try:
        return {"models": list_deployable_fine_tuned_models(client, org_id)}
    except Exception as exc:  # noqa: BLE001
        if is_schema_unavailable_error(exc):
            return {"models": []}
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/agents/{agent_id}/fine-tuned-model")
def get_agent_fine_tuned_model_assignment(
    agent_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    agent = get_agent(client, org_id, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return {
        "agentId": agent_id,
        "trainedModelId": agent.get("trained_model_id"),
        "baseModel": agent.get("model"),
    }


@router.put("/agents/{agent_id}/fine-tuned-model")
def assign_agent_fine_tuned_model(
    agent_id: str,
    body: AgentFineTunedModelRequest,
    admin_ctx: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin_ctx
    client = shared_service_client(settings, create_client)
    agent = assign_trained_model_to_agent(
        client,
        org_id=org_id,
        agent_id=agent_id,
        trained_model_id=body.trained_model_id,
        actor_id=user["user_id"],
    )
    return {"agentId": agent_id, "trainedModelId": agent.get("trained_model_id")}
