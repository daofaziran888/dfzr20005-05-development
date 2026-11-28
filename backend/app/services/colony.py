"""蜂群管理领域服务：蜂群必须挂靠在已确认的蜂场下，为后续转场、病害防治、采收提供基础对象。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ColonyService(BaseModuleService):
    MODULE = "colony"
    ENTITY = "蜂群"
    OPERATION_TERM = "登记蜂群"
    LIST_FIELDS = ["蜂种品系", "群势框数", "蜂王年龄", "产卵能力", "关联蜂场", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["蜂种品系", "群势框数", "蜂王年龄", "关联蜂场"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记蜂群": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        apiary_id = values.get("关联蜂场")
        if apiary_id is not None:
            try:
                aid = int(apiary_id)
            except (ValueError, TypeError):
                return False, f"关联蜂场 ID 无效：{apiary_id}"
            if not store.exists("apiary_site", aid):
                return False, f"关联蜂场 {aid} 不存在或已被撤回"
        return True, ""

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        if action == "登记蜂群":
            apiary_id = entry.get("关联蜂场")
            if apiary_id is not None:
                try:
                    aid = int(apiary_id)
                except (ValueError, TypeError):
                    return False, f"关联蜂场 ID 无效：{apiary_id}"
                if not store.exists_confirmed("apiary_site", aid):
                    return False, f"关联蜂场 {aid} 未确认，请先确认蜂场后再确认蜂群"
        return True, ""

    def transfer_apiary(
        self, entry_id: int, target_apiary: Any, remark: str = ""
    ) -> tuple[dict[str, Any] | None, str]:
        """更正蜂群归属蜂场：转场排车前群 C 的归属变更会在这里落到蜂群台账。"""
        entry = store.find("colony", entry_id)
        if entry is None:
            return None, f"蜂群 {entry_id} 不存在或已归档"
        try:
            aid = int(target_apiary)
        except (ValueError, TypeError):
            return None, f"目标蜂场 ID 无效：{target_apiary}"
        apiary = store.find("apiary_site", aid)
        if apiary is None or apiary.get("status") == "已撤回":
            return None, f"目标蜂场 {aid} 不存在或已被撤回"
        if apiary.get("status") != "已确认":
            return None, f"目标蜂场 {aid} 未确认，不能接收蜂群归属更正"
        previous = entry.get("关联蜂场")
        if str(previous) == str(aid):
            return entry, f"蜂群 {entry_id} 已归属蜂场 {aid}，无需更正"
        entry["关联蜂场"] = aid
        note = f"归属由蜂场 {previous} 更正为蜂场 {aid}"
        if remark:
            note = f"{note}：{remark}"
        entry["备注说明"] = f"{entry.get('备注说明', '')}；{note}".strip("；")
        return entry, f"蜂群 {entry_id} 的{note}"