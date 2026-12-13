"""ML Models API: model registry, training, and inference."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.dependencies import get_current_user, get_org_context
from app.middleware.entitlements import require_tier
from app.ml.base import ModelStatus, ModelType
from app.ml.inference import get_inference_service
from app.ml.registry import get_model_registry
from app.workers.training_worker import create_training_worker

router = APIRouter(
    prefix="/api/ml",
    tags=["ml-models"],
)

_CONTROL_TIER = [Depends(require_tier("control"))]
_COMMAND_TIER = [Depends(require_tier("command"))]


class ModelCreateRequest(BaseModel):
    name: str = Field(..., min_length=1)
    model_type: str = Field(..., pattern="^(classifier|fine_tuned_llm|anomaly_detector|forecaster)$")
    description: str | None = None
    dataset_id: str | None = None
    base_model: str | None = None
    task_type: str | None = None


class PredictRequest(BaseModel):
    inputs: list[dict[str, Any]]
    version: int | None = None
    return_probabilities: bool = False


class DeployRequest(BaseModel):
    version: int | None = None


@router.get("/models", dependencies=_CONTROL_TIER)
async def list_models(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    model_type: str | None = None,
    status: str | None = None,
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    registry = get_model_registry()
    mt = ModelType(model_type) if model_type else None
    ms = ModelStatus(status) if status else None
    models = await registry.list_models(org_id, model_type=mt, status=ms)
    return {
        "models": [
            {
                "id": m.id,
                "name": m.name,
                "description": m.description,
                "model_type": m.model_type.value,
                "status": m.status.value,
                "current_version": m.current_version,
                "deployed_version": m.deployed_version,
                "dataset_id": m.dataset_id,
                "base_model": m.base_model,
                "created_at": m.created_at.isoformat(),
                "updated_at": m.updated_at.isoformat(),
            }
            for m in models
        ]
    }


@router.get("/models/{model_id}", dependencies=_CONTROL_TIER)
async def get_model(
    model_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    registry = get_model_registry()
    model = await registry.get_model(model_id)
    if not model or model.org_id != org_id:
        raise HTTPException(status_code=404, detail="Model not found")
    return {
        "id": model.id,
        "name": model.name,
        "description": model.description,
        "model_type": model.model_type.value,
        "status": model.status.value,
        "current_version": model.current_version,
        "deployed_version": model.deployed_version,
        "dataset_id": model.dataset_id,
        "base_model": model.base_model,
        "task_type": model.task_type,
        "created_at": model.created_at.isoformat(),
        "updated_at": model.updated_at.isoformat(),
        "versions": [
            {
                "version": v.version,
                "metrics": v.metrics.model_dump(),
                "artifact_size_bytes": v.artifact_size_bytes,
                "created_at": v.created_at.isoformat(),
            }
            for v in model.versions
        ],
    }


@router.post("/models", status_code=status.HTTP_201_CREATED, dependencies=_CONTROL_TIER)
async def create_model(
    body: ModelCreateRequest,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    registry = get_model_registry()
    try:
        model = await registry.create_model(
            org_id=org_id,
            name=body.name,
            model_type=ModelType(body.model_type),
            description=body.description,
            dataset_id=body.dataset_id,
            base_model=body.base_model,
            task_type=body.task_type,
            created_by=user.get("user_id"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Could not register model: {exc}",
        ) from exc
    return {"id": model.id, "name": model.name, "model_type": model.model_type.value, "status": model.status.value}


@router.post("/models/{model_id}/deploy", dependencies=_COMMAND_TIER)
async def deploy_model(
    model_id: str,
    body: DeployRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    registry = get_model_registry()
    model = await registry.get_model(model_id)
    if not model or model.org_id != org_id:
        raise HTTPException(status_code=404, detail="Model not found")
    try:
        deployed = await registry.deploy_version(model_id, body.version)
        if not deployed:
            raise HTTPException(status_code=409, detail="Model champion changed concurrently; reload before deployment")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True, "deployed_version": body.version or model.current_version}


@router.post("/models/{model_id}/predict", dependencies=_COMMAND_TIER)
async def predict(
    model_id: str,
    body: PredictRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    inference = get_inference_service()
    result = await inference.predict(
        org_id=org_id,
        model_id=model_id,
        inputs=body.inputs,
        version=body.version,
        return_probabilities=body.return_probabilities,
    )
    return {
        "model_id": result.model_id,
        "version": result.version,
        "predictions": result.predictions,
        "probabilities": result.probabilities,
        "latency_ms": result.latency_ms,
    }


@router.post("/train/start", dependencies=_COMMAND_TIER)
def start_training(
    job_id: str,
    background_tasks: BackgroundTasks,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    # The worker reads the job with the service role by id alone, so ownership is
    # checked here: a job from another organization is indistinguishable from none.
    from app.config import get_settings
    from app.workflows.repository import get_supabase_client

    owned = (
        get_supabase_client(get_settings()).table("training_jobs").select("id")
        .eq("id", job_id).eq("org_id", org_id).limit(1).execute()
    )
    if not owned.data:
        raise HTTPException(status_code=404, detail="Training job not found")
    worker = create_training_worker()
    background_tasks.add_task(worker.process_job, job_id)
    return {"ok": True, "message": "Training started"}


@router.get("/models/{model_id}/realized-performance", dependencies=_CONTROL_TIER)
async def get_realized_performance(
    model_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
) -> dict:
    """Phase 6: how the model's logged predictions turned out, per version."""
    import asyncio

    from app.config import get_settings
    from app.ml.prediction_outcomes import outcomes_enabled, realized_report
    from app.workflows.repository import get_supabase_client

    settings = get_settings()
    if not outcomes_enabled(settings):
        raise HTTPException(status_code=404, detail="Not found")
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    model = await get_model_registry().get_model(model_id)
    if not model or model.org_id != org_id:
        raise HTTPException(status_code=404, detail="Model not found")
    return await asyncio.to_thread(realized_report, get_supabase_client(settings), org_id, model_id)
