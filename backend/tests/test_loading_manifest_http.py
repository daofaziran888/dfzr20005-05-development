"""装载排车 HTTP 接口测试：用最小 ASGI 客户端验证路由与领域服务接线，无需额外依赖。"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from app import seed
from app.main import app
from app.store import store


@pytest.fixture()
def env():
    fresh = {name: [dict(row) for row in rows] for name, rows in seed.SEED_ROWS.items()}
    store._tables = fresh
    return store


def call(method: str, path: str, query: str = "", body: dict | None = None) -> tuple[int, Any]:
    """直接驱动 ASGI 应用，返回 (status_code, parsed_json)。"""
    payload = json.dumps(body or {}).encode()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": (path + (f"?{query}" if query else "")).encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": [
            (b"host", b"testserver"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode()),
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    sent: list[dict[str, Any]] = []
    received = False

    async def receive() -> dict[str, Any]:
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": payload, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    raw = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, (json.loads(raw) if raw else None)


def test_manifest_http_flow(env):
    # 车辆列表
    status, payload = call("GET", "/api/loading-manifests/vehicles")
    assert status == 200
    assert any(v["核定载箱数"] == 3 for v in payload["items"])

    # 待转蜂群候选（中文 query 直接走 ASGI，避免 curl 的非 ASCII 限制）
    status, payload = call(
        "GET", "/api/loading-manifests/candidates",
        query="%E5%87%BA%E5%8F%91%E8%9C%82%E5%9C%BA=1&%E7%9B%AE%E7%9A%84%E8%9C%82%E5%9C%BA=2",
    )
    assert status == 200
    ids = {item["id"] for item in payload["items"]}
    assert {1, 5, 6, 7} <= ids

    # 提交清单
    status, payload = call("POST", "/api/loading-manifests", body={"values": {
        "车辆ID": 1, "出发蜂场": 1, "目的蜂场": 2, "蜂群": [1, 5],
        "时段开始": "2026-12-01", "时段结束": "2026-12-02", "班次": "早班",
        "请求编号": "REQ-HTTP",
    }})
    assert status == 200 and payload["ok"], payload
    manifest_id = payload["entry"]["manifest"]["id"]
    assert payload["entry"]["accepted_colony_ids"] == [1, 5]

    # 回查
    status, payload = call("GET", f"/api/loading-manifests/{manifest_id}")
    assert status == 200 and payload["已装车蜂群"] == [1, 5]

    # 发车
    status, payload = call("POST", f"/api/loading-manifests/{manifest_id}/dispatch")
    assert status == 200 and payload["ok"], payload
    assert payload["entry"]["manifest"]["状态"] == "已发车"

    # 重复发车幂等
    status, payload = call("POST", f"/api/loading-manifests/{manifest_id}/dispatch")
    assert status == 200 and payload["ok"]

    # 转场计划里能找回清单编号
    status, payload = call("GET", "/api/migration")
    linked = [row for row in payload["items"] if row.get("关联装载清单") == manifest_id]
    assert len(linked) == 1
    assert linked[0]["装车蜂群"] == "1,5"

    # 重投原请求不重复占箱位
    status, payload = call("POST", "/api/loading-manifests", body={"values": {
        "车辆ID": 1, "出发蜂场": 1, "目的蜂场": 2, "蜂群": [1, 5],
        "时段开始": "2026-12-01", "时段结束": "2026-12-02", "班次": "早班",
        "请求编号": "REQ-HTTP",
    }})
    assert status == 200 and payload["ok"]
    assert payload["entry"]["manifest"]["id"] == manifest_id
    assert payload["entry"]["manifest"]["已装车蜂群"] == [1, 5]


def test_colony_transfer_http(env):
    status, payload = call("POST", "/api/colony/6/transfer", body={"values": {"目标蜂场": 2}})
    assert status == 200 and payload["ok"]
    assert env.find("colony", 6)["关联蜂场"] == 2


def test_dispatch_refuses_empty_manifest(env):
    # 先把 6 号群移走，清单里没有可装蜂群
    env.find("colony", 6)["关联蜂场"] = 2
    status, payload = call("POST", "/api/loading-manifests", body={"values": {
        "车辆ID": 1, "出发蜂场": 1, "目的蜂场": 2, "蜂群": [6],
        "时段开始": "2026-12-01", "时段结束": "2026-12-01",
    }})
    assert status == 200 and payload["ok"]
    manifest_id = payload["entry"]["manifest"]["id"]
    status, payload = call("POST", f"/api/loading-manifests/{manifest_id}/dispatch")
    assert status == 200 and payload["ok"] is False
    assert "实际办成的装载清单" in payload["message"]
