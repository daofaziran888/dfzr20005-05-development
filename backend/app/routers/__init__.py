"""业务路由汇总：所有模块共用一套资源路由，装载排车单独挂载。"""
from __future__ import annotations

from app.routers import loading_manifest, resource

ROUTERS = [loading_manifest, resource]
