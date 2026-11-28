"""装载清单领域服务：把待转蜂群按车辆和同一目的蜂场批量排车。

业务要点：
- 清单只能装载「出发蜂场管辖且已确认」的蜂群；
- 同一辆车的同一时段，已装走的蜂群不能被第二辆车重复装走；
- 每车箱数不能超过该时段剩余容量，装不下的蜂群记为未装成，保持可补排；
- 重提原清单只补排未装成的蜂群，已装成的蜂群不会占第二个箱位；
- 装载清单是转场发车的依据，发车后仍可回查原清单和未调度名单。
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.store import store

VEHICLE_MODULE = "transport_vehicle"
MANIFEST_MODULE = "loading_manifest"
LINE_MODULE = "loading_manifest_line"

STATUS_PENDING = "待装车"
STATUS_LOADED = "已装车"
STATUS_DISPATCHED = "已发车"
STATUS_CANCELLED = "已取消"
ACTIVE_STATUSES = {STATUS_PENDING, STATUS_LOADED, STATUS_DISPATCHED}

RESULT_LOADED = "已装车"
RESULT_REJECTED = "未装成"


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _window(payload: dict[str, Any]) -> tuple[date | None, date | None, str, str]:
    """从多种字段别名里解析运输时段，缺省按同一天处理。"""
    start_raw = (
        payload.get("时段开始")
        or payload.get("开始日期")
        or payload.get("转运日期")
        or payload.get("出发日期")
    )
    end_raw = payload.get("时段结束") or payload.get("结束日期") or start_raw
    start = _parse_date(start_raw)
    end = _parse_date(end_raw) or start
    start_text = start.isoformat() if start else ""
    end_text = end.isoformat() if end else ""
    return start, end, start_text, end_text


def _overlap(
    start_a: date | None, end_a: date | None, start_b: date | None, end_b: date | None
) -> bool:
    if start_a is None or end_a is None or start_b is None or end_b is None:
        return False
    return start_a <= end_b and start_b <= end_a


def _colony_roster(payload: dict[str, Any]) -> list[int]:
    """兼容 蜂群 / 蜂群列表 / 关联蜂群 / 装车蜂群 等入参。"""
    raw = (
        payload.get("蜂群")
        or payload.get("蜂群列表")
        or payload.get("蜂群ID列表")
        or payload.get("关联蜂群")
        or payload.get("装车蜂群")
        or []
    )
    if isinstance(raw, str):
        parts = [item for item in raw.replace("，", ",").replace("、", ",").split(",")]
        raw = parts
    if not isinstance(raw, (list, tuple, set)):
        raw = [raw]
    ids: list[int] = []
    for item in raw:
        value = _as_int(item)
        if value is not None and value not in ids:
            ids.append(value)
    return ids


class LoadingManifestService:
    """装载清单不套用通用状态机，单独维护车辆箱位与清单行。"""

    # ---------- 查询 ----------
    def _manifest_lines(self, manifest_id: int) -> list[dict[str, Any]]:
        return [
            line for line in store.rows(LINE_MODULE)
            if _as_int(line.get("清单ID")) == manifest_id
        ]

    def _accepted_lines(self, manifest_id: int) -> list[dict[str, Any]]:
        return [
            line for line in self._manifest_lines(manifest_id)
            if line.get("结果") == RESULT_LOADED
        ]

    def _active_manifests(self, exclude_id: int | None = None) -> list[dict[str, Any]]:
        return [
            row for row in store.rows(MANIFEST_MODULE)
            if row.get("状态") in ACTIVE_STATUSES
            and _as_int(row.get("id")) != exclude_id
        ]

    def _vehicle(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        vehicle_id = _as_int(payload.get("车辆ID") or payload.get("车辆") or payload.get("车号ID"))
        if vehicle_id is not None:
            return store.find(VEHICLE_MODULE, vehicle_id)
        plate = str(payload.get("车牌号") or payload.get("运输车辆") or "").strip()
        if plate:
            for row in store.rows(VEHICLE_MODULE):
                if plate in str(row.get("车牌号", "")) or plate in str(row.get("车辆名称", "")):
                    return row
        return None

    def _slots_used(
        self,
        vehicle_id: int,
        start: date | None,
        end: date | None,
        exclude_manifest_id: int | None = None,
    ) -> int:
        used = 0
        for manifest in self._active_manifests(exclude_manifest_id):
            if _as_int(manifest.get("车辆ID")) != vehicle_id:
                continue
            if not _overlap(
                start, end,
                _parse_date(manifest.get("时段开始")), _parse_date(manifest.get("时段结束")),
            ):
                continue
            used += len(self._accepted_lines(int(manifest["id"])))
        return used

    def _bookings(
        self,
        start: date | None,
        end: date | None,
        exclude_manifest_id: int | None = None,
    ) -> dict[int, dict[str, Any]]:
        """重叠时段内已被其他清单占用的蜂群 -> 占用它的清单。"""
        bookings: dict[int, dict[str, Any]] = {}
        for manifest in self._active_manifests(exclude_manifest_id):
            if not _overlap(
                start, end,
                _parse_date(manifest.get("时段开始")), _parse_date(manifest.get("时段结束")),
            ):
                continue
            for line in self._accepted_lines(int(manifest["id"])):
                bookings[_as_int(line.get("蜂群ID"))] = manifest
        bookings.pop(None, None)
        return bookings

    def _manifest_summary(self, manifest: dict[str, Any]) -> dict[str, Any]:
        lines = self._manifest_lines(int(manifest["id"]))
        accepted = [line for line in lines if line.get("结果") == RESULT_LOADED]
        rejected = [line for line in lines if line.get("结果") == RESULT_REJECTED]
        requested = list(manifest.get("申请蜂群") or [])
        own_loaded = {_as_int(line.get("蜂群ID")) for line in accepted}
        # 发车后回查：已经在本清单装成、或后来被其他清单补排走的蜂群都不再计入待调度名单。
        loaded_elsewhere: set[int] = set()
        for other in store.rows(MANIFEST_MODULE):
            if other.get("状态") not in ACTIVE_STATUSES:
                continue
            if _as_int(other.get("id")) == _as_int(manifest.get("id")):
                continue
            loaded_elsewhere.update(
                _as_int(line.get("蜂群ID"))
                for line in self._accepted_lines(int(other["id"]))
            )
        remaining = [
            cid for cid in requested
            if cid not in own_loaded and cid not in loaded_elsewhere
        ]
        return {
            **manifest,
            "已装车蜂群": [_as_int(line.get("蜂群ID")) for line in accepted],
            "未装成蜂群": [_as_int(line.get("蜂群ID")) for line in rejected],
            "剩余待排蜂群": remaining,
            "装载行": lines,
        }

    def get_manifest(self, manifest_id: int) -> dict[str, Any] | None:
        manifest = store.find(MANIFEST_MODULE, manifest_id)
        if manifest is None:
            return None
        return self._manifest_summary(manifest)

    def list_manifests(self) -> list[dict[str, Any]]:
        return [self._manifest_summary(row) for row in store.rows(MANIFEST_MODULE)]

    def list_vehicles(self) -> list[dict[str, Any]]:
        result = []
        for vehicle in store.rows(VEHICLE_MODULE):
            result.append(dict(vehicle))
        return result

    def candidates(
        self,
        departure_apiary: int,
        destination_apiary: int | None = None,
        start: date | None = None,
        end: date | None = None,
        vehicle_id: int | None = None,
    ) -> dict[str, Any]:
        """待转蜂群：出发蜂场管辖、已确认，并标明是否还能补排。"""
        bookings = self._bookings(start, end)
        dispatched = {
            cid
            for manifest in store.rows(MANIFEST_MODULE)
            if manifest.get("状态") == STATUS_DISPATCHED
            for cid in (_as_int(line.get("蜂群ID")) for line in self._accepted_lines(int(manifest["id"])))
        }
        remaining_capacity: int | None = None
        if vehicle_id is not None:
            vehicle = store.find(VEHICLE_MODULE, vehicle_id)
            if vehicle is not None:
                used = self._slots_used(vehicle_id, start, end)
                remaining_capacity = max(int(vehicle.get("核定载箱数", 0)) - used, 0)

        items: list[dict[str, Any]] = []
        for colony in store.rows("colony"):
            if _as_int(colony.get("关联蜂场")) != departure_apiary:
                continue
            cid = _as_int(colony.get("id"))
            if cid is None:
                continue
            confirmed = colony.get("status") == "已确认"
            booked = bookings.get(cid)
            reasons: list[str] = []
            if not confirmed:
                reasons.append(f"蜂群当前状态为{colony.get('status')}，未确认不可排车")
            if booked is not None:
                reasons.append(
                    f"已被清单 {booked.get('登记编号')}（{booked.get('车牌号')}）在重叠时段装走"
                )
            if cid in dispatched:
                reasons.append("已完成转场发车")
            if remaining_capacity is not None and remaining_capacity <= 0 and not reasons:
                reasons.append("本车本班次剩余箱位不足")
            items.append({
                "id": cid,
                "登记编号": colony.get("登记编号"),
                "蜂种品系": colony.get("蜂种品系"),
                "群势框数": colony.get("群势框数"),
                "蜂王年龄": colony.get("蜂王年龄"),
                "关联蜂场": colony.get("关联蜂场"),
                "status": colony.get("status"),
                "目的蜂场": destination_apiary,
                "可排车": confirmed and booked is None and cid not in dispatched and not (
                    remaining_capacity is not None and remaining_capacity <= 0
                ),
                "状态说明": "；".join(reasons) if reasons else "待排车",
                "占用清单": (_as_int(booked.get("id")) if booked else None),
                "占用车牌": (booked.get("车牌号") if booked else ""),
            })
        return {
            "出发蜂场": departure_apiary,
            "目的蜂场": destination_apiary,
            "剩余容量": remaining_capacity,
            "items": items,
            "total": len(items),
        }

    # ---------- 排车 ----------
    def _resolve_target(self, payload: dict[str, Any], destination: int | None) -> str:
        target = str(payload.get("目标蜜源") or "").strip()
        if target:
            return target
        if destination is not None:
            apiary = store.find("apiary_site", destination)
            if apiary is not None:
                plants = str(apiary.get("蜜源植被") or "")
                plants = plants.replace("，", "、").replace(",", "、")
                first = next((part.strip() for part in plants.split("、") if part.strip()), "")
                return first
        return ""

    def _evaluate(
        self,
        colony_id: int,
        departure_apiary: int,
        bookings: dict[int, dict[str, Any]],
        capacity_left: int,
        capacity_total: int,
    ) -> tuple[bool, str]:
        colony = store.find("colony", colony_id)
        if colony is None or colony.get("status") == "已撤回":
            return False, f"蜂群 {colony_id} 不存在或已撤回"
        if colony.get("status") != "已确认":
            return False, f"蜂群 {colony_id} 未确认（当前为{colony.get('status')}），不可排车"
        # 以提交时刻的归属为准：群 C 的归属更正后，不能再出现在原出发蜂场的清单里。
        colony_apiary = _as_int(colony.get("关联蜂场"))
        if colony_apiary != departure_apiary:
            return False, (
                f"蜂群 {colony_id} 不属于出发蜂场 {departure_apiary}"
                f"（现归属蜂场 {colony_apiary}），不能装车"
            )
        booked = bookings.get(colony_id)
        if booked is not None:
            return False, (
                f"蜂群 {colony_id} 在重叠时段已被清单 {booked.get('登记编号')}"
                f"（{booked.get('车牌号')}）装走，同一蜂群只能被一辆车装走"
            )
        if capacity_left <= 0:
            return False, (
                f"本车本班次剩余箱位不足（核定 {capacity_total} 箱），"
                f"蜂群 {colony_id} 未装成，可留待补排"
            )
        return True, ""

    def _write_line(
        self,
        manifest_id: int,
        colony_id: int,
        result: str,
        reason: str,
        slot_index: int | None,
    ) -> dict[str, Any]:
        colony = store.find("colony", colony_id) or {}
        line = {
            "id": store.next_id(LINE_MODULE),
            "清单ID": manifest_id,
            "蜂群ID": colony_id,
            "登记编号": colony.get("登记编号", ""),
            "蜂种品系": colony.get("蜂种品系", ""),
            "结果": result,
            "原因": reason,
            "箱位序号": slot_index,
            "占用箱位": result == RESULT_LOADED,
        }
        store.rows(LINE_MODULE).append(line)
        return line

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        """提交排车请求；相同请求重提时只补排未装成的蜂群。"""
        vehicle = self._vehicle(payload)
        if vehicle is None:
            return {"ok": False, "message": "未找到可调度车辆，请先选择车辆"}
        vehicle_id = _as_int(vehicle.get("id"))

        departure = _as_int(payload.get("出发蜂场") or payload.get("关联蜂场"))
        if departure is None or store.find("apiary_site", departure) is None:
            return {"ok": False, "message": f"出发蜂场无效：{payload.get('出发蜂场')}"}

        destination = _as_int(payload.get("目的蜂场") or payload.get("目标蜂场"))
        if destination is None or store.find("apiary_site", destination) is None:
            return {"ok": False, "message": f"目的蜂场无效：{payload.get('目的蜂场')}"}
        if destination == departure:
            return {"ok": False, "message": "目的蜂场不能与出发蜂场相同"}

        start, end, start_text, end_text = _window(payload)
        if start is None:
            return {"ok": False, "message": "运输时段无效，请填写 YYYY-MM-DD 格式的转运日期"}
        if end is None or end < start:
            return {"ok": False, "message": "运输时段结束日期不能早于开始日期"}

        colony_ids = _colony_roster(payload)
        if not colony_ids:
            return {"ok": False, "message": "请至少选择一个待转蜂群"}

        request_no = str(payload.get("请求编号") or "").strip()
        shift = str(payload.get("班次") or payload.get("车次") or "默认班次").strip() or "默认班次"

        existing = None
        if request_no:
            existing = next(
                (row for row in store.rows(MANIFEST_MODULE)
                 if str(row.get("请求编号")) == request_no
                 and row.get("状态") != STATUS_CANCELLED),
                None,
            )
        else:
            fingerprint = (
                vehicle_id, departure, destination, start_text, end_text, shift,
                tuple(sorted(colony_ids)),
            )
            existing = next(
                (row for row in store.rows(MANIFEST_MODULE)
                 if tuple(row.get("请求指纹") or ()) == fingerprint
                 and row.get("状态") != STATUS_CANCELLED),
                None,
            )

        if existing is not None:
            return self._replay(existing, colony_ids, payload)
        return self._create_manifest(
            payload, vehicle, departure, destination, start, end,
            start_text, end_text, colony_ids, request_no, shift,
        )

    def _create_manifest(
        self,
        payload: dict[str, Any],
        vehicle: dict[str, Any],
        departure: int,
        destination: int,
        start: date,
        end: date,
        start_text: str,
        end_text: str,
        colony_ids: list[int],
        request_no: str,
        shift: str,
    ) -> dict[str, Any]:
        manifest_id = store.next_id(MANIFEST_MODULE)
        request_no = request_no or f"LOAD-REQ-{manifest_id:04d}"
        fingerprint = (
            _as_int(vehicle.get("id")), departure, destination, start_text, end_text,
            shift, tuple(sorted(colony_ids)),
        )
        manifest = {
            "id": manifest_id,
            "登记编号": f"LOAD-{manifest_id:04d}",
            "请求编号": request_no,
            "请求指纹": fingerprint,
            "车辆ID": _as_int(vehicle.get("id")),
            "车牌号": vehicle.get("车牌号", ""),
            "车辆名称": vehicle.get("车辆名称", ""),
            "出发蜂场": departure,
            "目的蜂场": destination,
            "目标蜜源": self._resolve_target(payload, destination),
            "时段开始": start_text,
            "时段结束": end_text,
            "班次": shift,
            "状态": STATUS_PENDING,
            "关联转场计划": None,
            "发车时间": None,
            "申请蜂群": list(colony_ids),
            "箱数": 0,
            "剩余容量": 0,
            "负责人": payload.get("负责人", ""),
            "备注说明": payload.get("备注说明", ""),
        }
        store.rows(MANIFEST_MODULE).append(manifest)

        vehicle_id = _as_int(vehicle.get("id"))
        capacity = int(vehicle.get("核定载箱数", 0))
        used = self._slots_used(vehicle_id, start, end)
        capacity_left = max(capacity - used, 0)
        bookings = self._bookings(start, end)

        accepted: list[int] = []
        for colony_id in colony_ids:
            ok, reason = self._evaluate(
                colony_id, departure, bookings, capacity_left, capacity
            )
            if ok:
                capacity_left -= 1
                accepted.append(colony_id)
                self._write_line(manifest_id, colony_id, RESULT_LOADED, "", used + len(accepted))
            else:
                self._write_line(manifest_id, colony_id, RESULT_REJECTED, reason, None)

        manifest["箱数"] = len(accepted)
        manifest["剩余容量"] = capacity_left
        return self._result(
            manifest, replayed=False,
            message=(
                f"装载清单 {manifest['登记编号']} 已登记："
                f"装成 {len(accepted)} 箱，剩余 {capacity_left} 个箱位"
                if accepted else
                f"装载清单 {manifest['登记编号']} 已登记，但没有蜂群装成，可修正后重提补排"
            ),
        )

    def _replay(
        self,
        manifest: dict[str, Any],
        colony_ids: list[int],
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """重提原清单：已装成的蜂群保留原箱位，只对未装成的蜂群补排。"""
        manifest_id = _as_int(manifest.get("id"))
        current_status = manifest.get("状态")
        requested = list(manifest.get("申请蜂群") or [])
        for colony_id in colony_ids:
            if colony_id not in requested:
                requested.append(colony_id)

        if current_status != STATUS_PENDING:
            # 已装车 / 已发车的清单不能再加箱位，重提只返回原名单和未调度名单。
            manifest["申请蜂群"] = requested
            return self._result(
                manifest, replayed=True,
                message=(
                    f"清单 {manifest.get('登记编号')} 当前状态为{current_status}，"
                    "重提不会重复占用箱位；未装成蜂群可另建清单补排"
                ),
            )

        existing_lines = {
            _as_int(line.get("蜂群ID")): line for line in self._manifest_lines(manifest_id)
        }
        accepted_existing = {
            cid for cid, line in existing_lines.items()
            if line.get("结果") == RESULT_LOADED
        }
        start = _parse_date(manifest.get("时段开始"))
        end = _parse_date(manifest.get("时段结束"))
        vehicle_id = _as_int(manifest.get("车辆ID"))
        vehicle = store.find(VEHICLE_MODULE, vehicle_id) if vehicle_id else None
        if vehicle is None:
            return {"ok": False, "message": "清单关联的车辆不存在，无法补排"}
        departure = _as_int(manifest.get("出发蜂场"))

        # 已装成的蜂群也要重新核对归属：清单只能包含出发蜂场管辖且已确认的蜂群。
        for colony_id in list(accepted_existing):
            colony = store.find("colony", colony_id)
            if colony is None or colony.get("status") != "已确认":
                accepted_existing.discard(colony_id)
                existing_lines[colony_id].update({
                    "结果": RESULT_REJECTED,
                    "原因": f"蜂群 {colony_id} 已不存在或未确认，箱位已释放",
                    "占用箱位": False,
                })
            elif _as_int(colony.get("关联蜂场")) != departure:
                accepted_existing.discard(colony_id)
                existing_lines[colony_id].update({
                    "结果": RESULT_REJECTED,
                    "原因": (
                        f"蜂群 {colony_id} 已归属蜂场 {colony.get('关联蜂场')}，"
                        "不再属于本出发蜂场，箱位已释放"
                    ),
                    "占用箱位": False,
                })

        capacity = int(vehicle.get("核定载箱数", 0))
        used_by_others = self._slots_used(vehicle_id, start, end, exclude_manifest_id=manifest_id)
        capacity_left = max(capacity - used_by_others - len(accepted_existing), 0)
        bookings = self._bookings(start, end, exclude_manifest_id=manifest_id)

        added: list[int] = []
        for colony_id in requested:
            if colony_id in accepted_existing:
                continue  # 已经装成，绝不占第二个箱位
            ok, reason = self._evaluate(
                colony_id, departure, bookings,
                capacity_left, capacity,
            )
            line = existing_lines.get(colony_id)
            if ok:
                capacity_left -= 1
                added.append(colony_id)
                accepted_existing.add(colony_id)
                if line is not None:
                    line.update({
                        "结果": RESULT_LOADED, "原因": "",
                        "箱位序号": used_by_others + len(accepted_existing),
                        "占用箱位": True,
                    })
                else:
                    self._write_line(
                        manifest_id, colony_id, RESULT_LOADED, "",
                        used_by_others + len(accepted_existing),
                    )
            elif line is not None:
                line["原因"] = reason
                line["结果"] = RESULT_REJECTED
                line["占用箱位"] = False
            else:
                self._write_line(manifest_id, colony_id, RESULT_REJECTED, reason, None)

        manifest["申请蜂群"] = requested
        manifest["箱数"] = len(accepted_existing)
        manifest["剩余容量"] = capacity_left
        if payload.get("负责人"):
            manifest["负责人"] = payload.get("负责人")
        if payload.get("备注说明"):
            manifest["备注说明"] = payload.get("备注说明")
        return self._result(
            manifest, replayed=True,
            message=(
                f"重提清单 {manifest.get('登记编号')}：保留已装成 {len(accepted_existing) - len(added)} 箱，"
                f"本次补排 {len(added)} 箱，剩余 {capacity_left} 个箱位"
            ),
        )

    def _result(self, manifest: dict[str, Any], *, replayed: bool, message: str) -> dict[str, Any]:
        summary = self._manifest_summary(manifest)
        accepted = [
            line for line in summary["装载行"] if line.get("结果") == RESULT_LOADED
        ]
        rejected = [
            line for line in summary["装载行"] if line.get("结果") == RESULT_REJECTED
        ]
        return {
            # 清单已登记即算受理成功；逐行结果说明哪些装成、哪些留待补排。
            "ok": True,
            "message": message,
            "replayed": replayed,
            "manifest": summary,
            "entry": summary,
            "accepted": accepted,
            "rejected": rejected,
            "accepted_colony_ids": summary["已装车蜂群"],
            "remaining_colony_ids": summary["剩余待排蜂群"],
            "remaining_capacity": summary.get("剩余容量", 0),
        }

    # ---------- 发车 ----------
    def confirm(self, manifest_id: int) -> dict[str, Any]:
        manifest = store.find(MANIFEST_MODULE, manifest_id)
        if manifest is None:
            return {"ok": False, "message": f"装载清单 {manifest_id} 不存在"}
        if manifest.get("状态") == STATUS_DISPATCHED:
            return {"ok": True, "message": "清单已发车", "manifest": self._manifest_summary(manifest)}
        if manifest.get("状态") == STATUS_CANCELLED:
            return {"ok": False, "message": "清单已取消，不能确认装车"}
        if not self._accepted_lines(manifest_id):
            return {"ok": False, "message": "清单尚未装成任何蜂群，不能确认装车"}
        manifest["状态"] = STATUS_LOADED
        return {"ok": True, "message": "装载清单已确认装车", "manifest": self._manifest_summary(manifest)}

    def cancel(self, manifest_id: int) -> dict[str, Any]:
        manifest = store.find(MANIFEST_MODULE, manifest_id)
        if manifest is None:
            return {"ok": False, "message": f"装载清单 {manifest_id} 不存在"}
        if manifest.get("状态") == STATUS_DISPATCHED:
            return {"ok": False, "message": "清单已发车，不能取消"}
        manifest["状态"] = STATUS_CANCELLED
        for line in self._manifest_lines(manifest_id):
            line["占用箱位"] = False
        return {"ok": True, "message": "装载清单已取消，箱位已释放", "manifest": self._manifest_summary(manifest)}

    def dispatch_payload(self, manifest_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """校验清单并组装转场计划入参，实际发车由 MigrationService 完成。"""
        manifest = store.find(MANIFEST_MODULE, manifest_id)
        if manifest is None:
            return {"ok": False, "message": f"装载清单 {manifest_id} 不存在"}
        if manifest.get("状态") == STATUS_DISPATCHED:
            migration_id = _as_int(manifest.get("关联转场计划"))
            migration = store.find("migration", migration_id) if migration_id else None
            return {
                "ok": True,
                "replayed": True,
                "message": f"清单 {manifest.get('登记编号')} 已办理发车",
                "manifest": self._manifest_summary(manifest),
                "migration": migration,
            }

        ok, message, values = self._dispatch_values(manifest_id, payload)
        if not ok:
            return {"ok": False, "message": message}
        return {"ok": True, "manifest": manifest, "values": values}

    def _dispatch_values(
        self, manifest_id: int, payload: dict[str, Any]
    ) -> tuple[bool, str, dict[str, Any] | None]:
        manifest = store.find(MANIFEST_MODULE, manifest_id)
        if manifest is None:
            return False, f"装载清单 {manifest_id} 不存在", None
        if manifest.get("状态") == STATUS_DISPATCHED:
            return True, "清单已发车", None
        if manifest.get("状态") == STATUS_CANCELLED:
            return False, "清单已取消，不能办理发车", None

        accepted = self._accepted_lines(manifest_id)
        if not accepted:
            return False, "装载清单没有实际装成的蜂群，排定转场必须关联实际办成的装载清单", None

        departure = _as_int(manifest.get("出发蜂场"))
        apiary = store.find("apiary_site", departure) if departure else None
        if apiary is None or apiary.get("status") != "已确认":
            return False, f"出发蜂场 {departure} 未确认，不能发车", None
        destination = _as_int(manifest.get("目的蜂场"))
        if destination is None or store.find("apiary_site", destination) is None:
            return False, "清单目的蜂场无效，不能发车", None

        vehicle_id = _as_int(manifest.get("车辆ID"))
        vehicle = store.find(VEHICLE_MODULE, vehicle_id) if vehicle_id else None
        if vehicle is None:
            return False, "清单关联车辆不存在，不能发车", None
        capacity = int(vehicle.get("核定载箱数", 0))
        if len(accepted) > capacity:
            return False, f"清单箱数 {len(accepted)} 超出车辆核定容量 {capacity}", None

        start = _parse_date(manifest.get("时段开始"))
        end = _parse_date(manifest.get("时段结束"))
        used_by_others = self._slots_used(vehicle_id, start, end, exclude_manifest_id=manifest_id)
        if used_by_others + len(accepted) > capacity:
            return False, (
                f"本时段该车已装 {used_by_others} 箱，再加本清单 {len(accepted)} 箱"
                f"超出核定容量 {capacity} 箱"
            ), None
        bookings = self._bookings(start, end, exclude_manifest_id=manifest_id)

        accepted_ids: list[int] = []
        for line in accepted:
            colony_id = _as_int(line.get("蜂群ID"))
            colony = store.find("colony", colony_id) if colony_id else None
            if colony is None or colony.get("status") != "已确认":
                return False, f"蜂群 {colony_id} 已不存在或未确认，不能发车", None
            if _as_int(colony.get("关联蜂场")) != departure:
                return False, (
                    f"蜂群 {colony_id} 的归属已变更为蜂场 {colony.get('关联蜂场')}，"
                    f"不再属于出发蜂场 {departure}，请先更新装载清单"
                ), None
            conflict = bookings.get(colony_id)
            if conflict is not None:
                return False, (
                    f"蜂群 {colony_id} 在重叠时段已被清单 {conflict.get('登记编号')} 装走，"
                    "不能重复发车"
                ), None
            accepted_ids.append(colony_id)

        target = str(payload.get("目标蜜源") or manifest.get("目标蜜源") or "").strip()
        if target:
            floral_records = store.find_by_field("floral_period", "蜜源植物", target)
            if not any(row.get("status") == "已确认" for row in floral_records):
                return False, (
                    f"目标蜜源「{target}」暂无已确认的花期记录，建议先建立花期监测数据"
                ), None

        transport_date = (
            payload.get("转运日期") or manifest.get("时段开始") or date.today().isoformat()
        )
        departure_text = str(payload.get("出发蜂场") or "").strip() or (
            f"{apiary.get('地理位置', '')}（转出）"
        )
        values = {
            "出发蜂场": departure_text,
            "目标蜜源": target,
            "转运日期": transport_date,
            "运输车辆": payload.get("运输车辆") or (
                f"{vehicle.get('车牌号', '')} {vehicle.get('车辆名称', '')}".strip()
            ),
            "关联蜂场": departure,
            "关联蜂群": accepted_ids[0],
            "关联装载清单": manifest_id,
            "装车蜂群": ",".join(str(cid) for cid in accepted_ids),
            "装载箱数": len(accepted_ids),
            "目的蜂场": destination,
            "登记编号": payload.get("登记编号") or f"MIGR-LOAD-{manifest_id:04d}",
            "负责人": payload.get("负责人") or manifest.get("负责人", ""),
            "生效版本": "V1.0",
            "备注说明": payload.get("备注说明") or f"按装载清单 {manifest.get('登记编号')} 办理发车",
        }
        return True, "", values

    def mark_dispatched(self, manifest_id: int) -> dict[str, Any] | None:
        manifest = store.find(MANIFEST_MODULE, manifest_id)
        if manifest is None:
            return None
        if manifest.get("状态") != STATUS_DISPATCHED:
            manifest["状态"] = STATUS_DISPATCHED
            manifest["发车时间"] = date.today().isoformat()
        return self._manifest_summary(manifest)
