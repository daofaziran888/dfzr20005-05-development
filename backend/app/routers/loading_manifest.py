"""装载排车接口：待转蜂群、车辆箱位、装载清单提交/回查/发车。

装载清单不是通用资源，字段和动作都由 LoadingManifestService 维护，
这里只负责把 HTTP 入参交给领域服务。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult, EntryPayload
from app.services.loading_manifest import LoadingManifestService

router = APIRouter(prefix="/api/loading-manifests", tags=["装载排车"])

service = LoadingManifestService()


@router.get("/vehicles")
def list_vehicles() -> dict[str, Any]:
    """可调度车辆及其核定箱数。"""
    items = service.list_vehicles()
    return {"items": items, "total": len(items)}


@router.get("/candidates")
def list_candidates(
    departure_apiary: int = Query(alias="出发蜂场"),
    destination_apiary: int | None = Query(default=None, alias="目的蜂场"),
    时段开始: str | None = Query(default=None),
    时段结束: str | None = Query(default=None),
    vehicle_id: int | None = Query(default=None, alias="车辆ID"),
) -> dict[str, Any]:
    """出发蜂场管辖且已确认的待转蜂群，并标注重叠时段占用情况。"""
    from app.services.loading_manifest import _parse_date

    start = _parse_date(时段开始)
    end = _parse_date(时段结束) or start
    return service.candidates(
        departure_apiary, destination_apiary, start, end, vehicle_id,
    )


@router.get("")
def list_manifests() -> dict[str, Any]:
    items = service.list_manifests()
    return {"items": items, "total": len(items)}


@router.get("/{manifest_id}")
def get_manifest(manifest_id: int) -> dict[str, Any]:
    manifest = service.get_manifest(manifest_id)
    if manifest is None:
        raise HTTPException(status_code=404, detail=f"装载清单 {manifest_id} 不存在")
    return manifest


@router.post("", response_model=ActionResult)
def submit_manifest(payload: EntryPayload) -> ActionResult:
    """提交排车请求；带相同请求编号重提时只补排未装成的蜂群。"""
    result = service.submit(payload.values)
    return ActionResult(
        ok=bool(result.get("ok")),
        message=str(result.get("message", "")),
        entry={key: value for key, value in result.items() if key != "message"},
    )


@router.post("/{manifest_id}/confirm", response_model=ActionResult)
def confirm_manifest(manifest_id: int) -> ActionResult:
    result = service.confirm(manifest_id)
    return ActionResult(
        ok=bool(result.get("ok")),
        message=str(result.get("message", "")),
        entry=result.get("manifest"),
    )


@router.post("/{manifest_id}/cancel", response_model=ActionResult)
def cancel_manifest(manifest_id: int) -> ActionResult:
    result = service.cancel(manifest_id)
    return ActionResult(
        ok=bool(result.get("ok")),
        message=str(result.get("message", "")),
        entry=result.get("manifest"),
    )


@router.post("/{manifest_id}/dispatch", response_model=ActionResult)
def dispatch_manifest(manifest_id: int, payload: EntryPayload | None = None) -> ActionResult:
    """按实际装成的名单排定转场并办理发车。"""
    from app.services.migration import MigrationService

    values = (payload.values if payload else {}) or {}
    migration_service = MigrationService()
    prepared = service.dispatch_payload(manifest_id, values)
    if not prepared.get("ok"):
        return ActionResult(ok=False, message=str(prepared.get("message", "")))
    if prepared.get("replayed"):
        return ActionResult(
            ok=True,
            message=str(prepared.get("message", "")),
            entry={
                "manifest": prepared.get("manifest"),
                "migration": prepared.get("migration"),
            },
        )

    entry, missing = migration_service.create_entry(prepared["values"])
    if missing:
        return ActionResult(ok=False, message="；".join(missing))
    dispatched, message = migration_service.run_action(int(entry["id"]), "排定转场")
    if dispatched is None:
        return ActionResult(ok=False, message=message)
    manifest = service.get_manifest(manifest_id)
    return ActionResult(
        ok=True,
        message=f"{message}，装载清单 {manifest.get('登记编号')} 已办理发车",
        entry={"manifest": manifest, "migration": dispatched},
    )
