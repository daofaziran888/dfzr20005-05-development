"""转场调度领域服务：转场计划必须引用已确认的蜂场和蜂群，并检查目标花期记录确保蜜源可用。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class MigrationService(BaseModuleService):
    MODULE = "migration"
    ENTITY = "转场计划"
    OPERATION_TERM = "排定转场"
    LIST_FIELDS = ["出发蜂场", "目标蜜源", "转运日期", "运输车辆", "关联蜂场", "关联蜂群", "关联装载清单", "装车蜂群", "装载箱数", "目的蜂场", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["出发蜂场", "目标蜜源", "转运日期", "关联蜂场", "关联蜂群"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"排定转场": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _validate_manifest(self, manifest_id: Any) -> tuple[bool, str, dict[str, Any] | None]:
        try:
            mid = int(manifest_id)
        except (ValueError, TypeError):
            return False, f"关联装载清单 ID 无效：{manifest_id}", None
        from app.services.loading_manifest import LoadingManifestService
        manifest_service = LoadingManifestService()
        manifest = manifest_service.get_manifest(mid)
        if manifest is None:
            return False, f"装载清单 {mid} 不存在", None
        if manifest.get("状态") == "已取消":
            return False, f"装载清单 {mid} 已取消，不能办理发车", manifest
        return True, "", manifest

    def _manifest_colonies(self, entry: dict[str, Any]) -> list[int]:
        raw = str(entry.get("装车蜂群") or "").strip()
        if raw:
            result = []
            for part in raw.replace("，", ",").replace("、", ",").split(","):
                try:
                    result.append(int(part))
                except (TypeError, ValueError):
                    continue
            return result
        try:
            return [int(entry.get("关联蜂群"))]
        except (TypeError, ValueError):
            return []

    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        apiary_id = values.get("关联蜂场")
        colony_id = values.get("关联蜂群")
        manifest_id = values.get("关联装载清单")

        if apiary_id is not None:
            try:
                aid = int(apiary_id)
            except (ValueError, TypeError):
                return False, f"关联蜂场 ID 无效：{apiary_id}"
            if not store.exists("apiary_site", aid):
                return False, f"关联蜂场 {aid} 不存在或已被撤回"

        if manifest_id not in (None, ""):
            ok, msg, manifest = self._validate_manifest(manifest_id)
            if not ok:
                return False, msg
            if manifest is not None:
                if manifest.get("状态") == "已发车":
                    return False, (
                        f"装载清单 {manifest_id} 已办理发车，不能再用同一份清单登记转场计划"
                    )
                loaded = manifest.get("已装车蜂群") or []
                if not loaded:
                    return False, f"装载清单 {manifest_id} 尚未装成蜂群，排定转场必须关联实际办成的装载清单"
                if manifest.get("出发蜂场") != apiary_id and str(manifest.get("出发蜂场")) != str(apiary_id):
                    return False, (
                        f"装载清单 {manifest_id} 的出发蜂场为 {manifest.get('出发蜂场')}，"
                        f"与转场计划的关联蜂场 {apiary_id} 不一致"
                    )
                requested = self._manifest_colonies(values)
                missing = [cid for cid in requested if cid not in loaded]
                if missing:
                    return False, (
                        f"蜂群 {', '.join(map(str, missing))} 不在装载清单 {manifest_id} 的实际装车名单内"
                    )

        if colony_id is not None:
            try:
                cid = int(colony_id)
            except (ValueError, TypeError):
                return False, f"关联蜂群 ID 无效：{colony_id}"
            if not store.exists("colony", cid):
                return False, f"关联蜂群 {cid} 不存在或已被撤回"

            # 蜂群的关联蜂场必须与转场计划的关联蜂场一致
            colony_entry = store.find("colony", cid)
            if colony_entry and apiary_id is not None:
                colony_apiary = str(colony_entry.get("关联蜂场", ""))
                if colony_apiary != str(apiary_id):
                    return False, f"蜂群 {cid} 不属于蜂场 {apiary_id}（蜂群关联蜂场为 {colony_apiary}）"

        return True, ""

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        if action == "排定转场":
            apiary_id = entry.get("关联蜂场")
            colony_id = entry.get("关联蜂群")
            manifest_id = entry.get("关联装载清单")

            if apiary_id is not None:
                try:
                    aid = int(apiary_id)
                except (ValueError, TypeError):
                    return False, f"关联蜂场 ID 无效：{apiary_id}"
                if not store.exists_confirmed("apiary_site", aid):
                    return False, f"关联蜂场 {aid} 未确认，请先确认蜂场"

            if manifest_id not in (None, ""):
                ok, msg, manifest = self._validate_manifest(manifest_id)
                if not ok:
                    return False, msg
                if manifest is not None:
                    from app.services.loading_manifest import LoadingManifestService
                    checked, msg, _ = LoadingManifestService()._dispatch_values(
                        int(manifest_id), {}
                    )
                    if not checked:
                        return False, msg
                    requested = self._manifest_colonies(entry)
                    loaded = manifest.get("已装车蜂群") or []
                    missing = [cid for cid in requested if cid not in loaded]
                    if missing:
                        return False, (
                            f"蜂群 {', '.join(map(str, missing))} 不在装载清单 {manifest_id} 的实际装车名单内，不能发车"
                        )

            if colony_id is not None:
                try:
                    cid = int(colony_id)
                except (ValueError, TypeError):
                    return False, f"关联蜂群 ID 无效：{colony_id}"
                if not store.exists_confirmed("colony", cid):
                    return False, f"关联蜂群 {cid} 未确认，请先确认蜂群"

            # 检查目标是否有活跃花期记录
            target = entry.get("目标蜜源", "")
            if target:
                floral_records = store.find_by_field("floral_period", "蜜源植物", target)
                active_floral = [r for r in floral_records if r.get("status") == "已确认"]
                if not active_floral:
                    return False, f"目标蜜源「{target}」暂无已确认的花期记录，建议先建立花期监测数据"

        return True, ""

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        if entry is None:
            return None, message
        manifest_id = entry.get("关联装载清单")
        if action == "排定转场" and manifest_id not in (None, ""):
            from app.services.loading_manifest import LoadingManifestService
            manifest = LoadingManifestService().mark_dispatched(int(manifest_id))
            if manifest is not None:
                # 转场计划与装载清单互为回查入口。
                target = store.find("loading_manifest", int(manifest_id))
                if target is not None:
                    target["关联转场计划"] = entry.get("id")
        return entry, message