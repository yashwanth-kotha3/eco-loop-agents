"""Read-only telemetry endpoints backed by TelemetryStore."""

from __future__ import annotations

from fastapi import APIRouter, Request

from eco_loop.api.deps import get_context
from eco_loop.api.schemas import TelemetryRecordOut

router = APIRouter(prefix="/telemetry", tags=["telemetry"])


@router.get("/runs", response_model=list[str])
def list_runs(request: Request) -> list[str]:
    return get_context(request).telemetry.list_runs()


@router.get("/{run_id}/latest", response_model=TelemetryRecordOut | None)
def latest(run_id: str, request: Request) -> TelemetryRecordOut | None:
    record = get_context(request).telemetry.latest(run_id)
    return TelemetryRecordOut.model_validate(record) if record else None


@router.get("/{run_id}/recent", response_model=list[TelemetryRecordOut])
def recent(run_id: str, request: Request, limit: int = 100) -> list[TelemetryRecordOut]:
    records = get_context(request).telemetry.get_recent(run_id, limit=limit)
    return [TelemetryRecordOut.model_validate(r) for r in records]


@router.get("/{run_id}/history", response_model=list[TelemetryRecordOut])
def history(
    run_id: str, request: Request, limit: int = 1000, offset: int = 0
) -> list[TelemetryRecordOut]:
    records = get_context(request).telemetry.get_history(run_id, limit=limit, offset=offset)
    return [TelemetryRecordOut.model_validate(r) for r in records]
