"""装载清单/批量排车业务规则测试：覆盖同车多群、归属更正、车位占用、补排和发车回查。"""
from __future__ import annotations

import pytest

from app import seed
from app.services.colony import ColonyService
from app.services.loading_manifest import LoadingManifestService
from app.services.migration import MigrationService
from app.store import store


@pytest.fixture()
def env(monkeypatch):
    """每个用例一套干净的种子数据，避免用例之间互相污染箱位。"""
    fresh = {name: [dict(row) for row in rows] for name, rows in seed.SEED_ROWS.items()}
    store._tables = fresh
    return store


def _add_colony(colony_id: int, apiary: int, status: str = "已确认") -> dict:
    row = {
        "id": colony_id, "status": status, "pending": status != "已确认", "abnormal": False,
        "蜂种品系": "测试蜂种", "群势框数": "8框", "蜂王年龄": "2龄蜂王",
        "产卵能力": "日产卵1000粒", "关联蜂场": apiary,
        "登记编号": f"COLO-TEST-{colony_id}", "负责人": "测试", "生效版本": "V1.0",
        "备注说明": "",
    }
    store.rows("colony").append(row)
    return row


def _add_vehicle(vehicle_id: int, capacity: int) -> dict:
    row = {
        "id": vehicle_id, "车牌号": f"测A·{vehicle_id:04d}", "车辆名称": "测试蜂车",
        "核定载箱数": capacity, "状态": "可调度", "负责人": "测试", "备注说明": "",
    }
    store.rows("transport_vehicle").append(row)
    return row


def _request(vehicle_id, departure, destination, colonies, start, end=None, shift="早班"):
    return {
        "车辆ID": vehicle_id, "出发蜂场": departure, "目的蜂场": destination,
        "蜂群": colonies, "时段开始": start, "时段结束": end or start, "班次": shift,
    }


class TestManifestCapacityAndScope:
    def test_three_colonies_one_vehicle_capacity_three(self, env):
        svc = LoadingManifestService()
        # 车辆 1 核定 3 箱；出发蜂场 1 下已确认的蜂群 1、2，再补一个 10 号蜂群
        _add_colony(10, 1)
        result = svc.submit(_request(1, 1, 2, [1, 2, 10], "2026-12-01"))
        assert result["ok"], result["message"]
        assert result["accepted_colony_ids"] == [1, 2, 10]
        assert result["remaining_capacity"] == 0

    def test_capacity_overflow_keeps_colony_rejected(self, env):
        svc = LoadingManifestService()
        _add_colony(10, 1)
        _add_colony(11, 1)
        result = svc.submit(_request(1, 1, 2, [1, 2, 10, 11], "2026-12-01"))
        assert result["accepted_colony_ids"] == [1, 2, 10]
        assert result["remaining_colony_ids"] == [11]
        assert any(line["蜂群ID"] == 11 for line in result["rejected"])

    def test_only_confirmed_colonies_of_departure_apiary(self, env):
        svc = LoadingManifestService()
        # 蜂群 4 是草稿；蜂群 3 属于蜂场 2，不属于出发蜂场 1
        result = svc.submit(_request(1, 1, 2, [1, 4, 3], "2026-12-01"))
        assert result["accepted_colony_ids"] == [1]
        reasons = {line["蜂群ID"]: line["原因"] for line in result["rejected"]}
        assert "未确认" in reasons[4]
        assert "不属于出发蜂场" in reasons[3]


class TestOverlapAndReallocation:
    def test_colony_c_moved_to_other_apiary_rejected(self, env):
        svc = LoadingManifestService()
        _add_colony(10, 1)
        # 提交前群 C(10) 归属更正到蜂场 2
        env.find("colony", 10)["关联蜂场"] = 2
        result = svc.submit(_request(1, 1, 2, [1, 2, 10], "2026-12-01"))
        assert result["accepted_colony_ids"] == [1, 2]
        reason = next(line["原因"] for line in result["rejected"] if line["蜂群ID"] == 10)
        assert "不属于出发蜂场" in reason

    def test_group_d_takes_a_slot_on_same_vehicle(self, env):
        svc = LoadingManifestService()
        _add_colony(10, 1)  # 群 C
        _add_colony(12, 1)  # 群 D
        # 另一班组先给群 D 占一个车位（同一辆车、重叠时段）
        other = svc.submit(_request(1, 1, 2, [12], "2026-12-01", "2026-12-01", "另一班组"))
        assert other["accepted_colony_ids"] == [12]
        result = svc.submit(_request(1, 1, 2, [1, 2, 10], "2026-12-01"))
        # 车只有 3 个箱位，群 D 已占 1 个，本清单只能再装 2 箱
        assert result["accepted_colony_ids"] == [1, 2]
        assert result["remaining_capacity"] == 0
        assert result["remaining_colony_ids"] == [10]

    def test_same_colony_cannot_be_loaded_twice_in_overlap(self, env):
        svc = LoadingManifestService()
        _add_vehicle(2, 4)
        first = svc.submit(_request(1, 1, 2, [1], "2026-12-01"))
        assert first["accepted_colony_ids"] == [1]
        second = svc.submit(_request(2, 1, 2, [1], "2026-12-01"))
        assert second["accepted_colony_ids"] == []
        reason = second["rejected"][0]["原因"]
        assert "已被清单" in reason and "只能被一辆车装走" in reason

    def test_non_overlapping_window_allows_reschedule(self, env):
        svc = LoadingManifestService()
        _add_vehicle(2, 4)
        first = svc.submit(_request(1, 1, 2, [1], "2026-12-01", "2026-12-01"))
        assert first["accepted_colony_ids"] == [1]
        second = svc.submit(_request(2, 1, 2, [1], "2026-12-05", "2026-12-05"))
        assert second["accepted_colony_ids"] == [1]


class TestReplayAndRemaining:
    def test_replay_does_not_double_book_and_fills_rejected(self, env):
        svc = LoadingManifestService()
        _add_colony(10, 1)
        _add_colony(11, 1)
        request = _request(1, 1, 2, [1, 2, 10, 11], "2026-12-01")
        first = svc.submit(dict(request))
        assert first["accepted_colony_ids"] == [1, 2, 10]
        assert first["remaining_colony_ids"] == [11]
        manifest_id = first["manifest"]["id"]

        # 原样重提第一份请求：已装成的 1、2、10 不占第二个箱位，11 仍因容量不足未装成
        replay = svc.submit(dict(request))
        assert replay["replayed"] is True
        assert replay["manifest"]["id"] == manifest_id
        assert replay["accepted_colony_ids"] == [1, 2, 10]
        assert replay["remaining_colony_ids"] == [11]
        assert len(svc._accepted_lines(manifest_id)) == 3

    def test_freed_capacity_lets_replay_fill_rejected(self, env):
        svc = LoadingManifestService()
        _add_colony(10, 1)
        _add_colony(11, 1)
        request = _request(1, 1, 2, [1, 2, 10, 11], "2026-12-01")
        first = svc.submit(dict(request))
        assert first["remaining_colony_ids"] == [11]

        # 群 10 的归属更正走了，重提时把它的箱位让给 11，已装成的不再重复占位
        env.find("colony", 10)["关联蜂场"] = 2
        replay = svc.submit(dict(request))
        assert replay["replayed"] is True
        assert replay["accepted_colony_ids"] == [1, 2, 11]
        # 10 号群归属已改，仍算「还要调度」，只是不归本出发蜂场排车
        assert replay["remaining_colony_ids"] == [10]
        assert replay["remaining_capacity"] == 0

    def test_dispatch_then_backfill_new_manifest(self, env):
        svc = LoadingManifestService()
        migration = MigrationService()
        _add_colony(10, 1)
        _add_colony(11, 1)
        first = svc.submit(_request(1, 1, 2, [1, 2, 10, 11], "2026-12-01"))
        manifest_id = first["manifest"]["id"]

        prepared = svc.dispatch_payload(manifest_id, {})
        assert prepared["ok"], prepared["message"]
        entry, missing = migration.create_entry(prepared["values"])
        assert entry is not None, missing
        dispatched, msg = migration.run_action(entry["id"], "排定转场")
        assert dispatched is not None, msg
        assert env.find("loading_manifest", manifest_id)["状态"] == "已发车"
        assert env.find("loading_manifest", manifest_id)["关联转场计划"] == entry["id"]

        # 发车后回查原清单：仍能看到装车名单和剩下谁
        checked = svc.get_manifest(manifest_id)
        assert checked["已装车蜂群"] == [1, 2, 10]
        assert checked["剩余待排蜂群"] == [11]

        # 剩下的蜂群补排：新车次（不重叠）单独出一份清单
        _add_vehicle(2, 4)
        backfill = svc.submit(_request(2, 1, 2, [11], "2026-12-03"))
        assert backfill["accepted_colony_ids"] == [11]
        # 原清单的剩余名单能反映后来被补排走
        checked_again = svc.get_manifest(manifest_id)
        assert checked_again["剩余待排蜂群"] == []

    def test_dispatch_requires_actual_manifest(self, env):
        svc = LoadingManifestService()
        migration = MigrationService()
        # 一个只装成 0 箱的清单不能发车
        _add_colony(10, 1)
        env.find("colony", 10)["关联蜂场"] = 2
        result = svc.submit(_request(1, 1, 2, [10], "2026-12-01"))
        assert result["accepted_colony_ids"] == []
        prepared = svc.dispatch_payload(result["manifest"]["id"], {})
        assert prepared["ok"] is False
        assert "实际办成的装载清单" in prepared["message"]

        # 转场计划直接引用不存在的清单也会被拒绝
        create, missing = migration.create_entry({
            "出发蜂场": "测试", "目标蜜源": "洋槐", "转运日期": "2026-12-01",
            "关联蜂场": 1, "关联蜂群": 1, "关联装载清单": 9999,
        })
        assert create is None
        assert "不存在" in missing[0]

    def test_cancelled_manifest_releases_slots(self, env):
        svc = LoadingManifestService()
        _add_colony(10, 1)
        _add_colony(11, 1)
        first = svc.submit(_request(1, 1, 2, [1, 2, 10, 11], "2026-12-01"))
        assert first["accepted_colony_ids"] == [1, 2, 10]
        svc.cancel(first["manifest"]["id"])
        second = svc.submit(_request(1, 1, 2, [1, 2, 10, 11], "2026-12-01"))
        assert second["accepted_colony_ids"] == [1, 2, 10]
        assert second["manifest"]["id"] != first["manifest"]["id"]


class TestDescribedScenario:
    """按需求复述的完整场景：选 A/B/C，C 换蜂场，D 占车位，发车后补排并重投第一份请求。"""

    def test_full_scenario(self, env):
        svc = LoadingManifestService()
        migration = MigrationService()
        # 种子数据里，蜂场 1 管辖且已确认：1(A)、5(B)、6(C)、7(D)
        a, b, c, d = 1, 5, 6, 7

        # 1) 临出发前群 C 的归属更正到另一个蜂场（蜂场 2）
        colony_svc = ColonyService()
        moved, msg = colony_svc.transfer_apiary(c, 2)
        assert moved is not None, msg
        assert moved["关联蜂场"] == 2

        # 2) 同一时段另一班组给群 D 留一个位置（同一辆车，班次不同）
        other = svc.submit(_request(1, 1, 2, [d], "2026-12-01", "2026-12-02", "另一班组"))
        assert other["accepted_colony_ids"] == [d]
        assert other["remaining_capacity"] == 2

        # 3) 本班组选 A、B、C 在同一辆车班次提交第一份清单
        request = _request(1, 1, 2, [a, b, c], "2026-12-01", "2026-12-02", "早班")
        request["请求编号"] = "REQ-FIRST"
        first = svc.submit(dict(request))
        # C 归属已变，B、A 占满剩余两个箱位
        assert first["accepted_colony_ids"] == [a, b]
        assert first["remaining_colony_ids"] == [c]
        assert first["remaining_capacity"] == 0
        reason = next(line["原因"] for line in first["rejected"] if line["蜂群ID"] == c)
        assert "不属于出发蜂场" in reason

        # 4) 按返回的名单实际发车
        prepared = svc.dispatch_payload(first["manifest"]["id"], {})
        assert prepared["ok"], prepared["message"]
        assert prepared["values"]["装车蜂群"] == "1,5"
        entry, missing = migration.create_entry(prepared["values"])
        assert entry is not None, missing
        dispatched, msg = migration.run_action(entry["id"], "排定转场")
        assert dispatched is not None, msg
        assert svc.get_manifest(first["manifest"]["id"])["状态"] == "已发车"
        assert svc.get_manifest(first["manifest"]["id"])["剩余待排蜂群"] == [c]

        # 5) 对剩下的蜂群补排（另起不重叠的车次）
        _add_vehicle(3, 4)
        backfill = svc.submit(_request(3, 2, 1, [c], "2026-12-10", "2026-12-10", "C班"))
        assert backfill["accepted_colony_ids"] == [c]

        # 6) 重投第一份请求：已装成的 A、B 不占第二个箱位，C 已被补排
        replay = svc.submit(dict(request))
        assert replay["replayed"] is True
        assert replay["manifest"]["id"] == first["manifest"]["id"]
        assert replay["accepted_colony_ids"] == [a, b]
        assert len(svc._accepted_lines(first["manifest"]["id"])) == 2
        assert replay["manifest"]["剩余待排蜂群"] == []
