"""Plugin registry with a working built-in hook example and reserved extension slots."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from ..db import now_iso

logger = logging.getLogger(__name__)

BUILTIN_PLUGINS: list[dict[str, Any]] = [
    {
        "id": "packing_list", "name": "智能打包清单", "version": "1.0.0",
        "description": "在生成攻略时，按天数、天气与同行人员自动追加打包清单（证件、衣物、雨具、常用药等）。",
        "slot": "after_plan_generated", "status": "available", "toggleable": True, "builtin": True,
    },
    {
        "id": "hotel_booking", "name": "酒店预订（预留）", "version": "-",
        "description": "预留插件位：未来接入酒店比价与预订 API，需第三方平台授权。",
        "slot": "booking.hotel", "status": "reserved", "toggleable": False, "builtin": True,
    },
    {
        "id": "flight_search", "name": "机票/火车票查询（预留）", "version": "-",
        "description": "预留插件位：未来接入航班/铁路查询 API，需第三方平台授权。",
        "slot": "booking.transport", "status": "reserved", "toggleable": False, "builtin": True,
    },
    {
        "id": "restaurant_booking", "name": "餐饮预订（预留）", "version": "-",
        "description": "预留插件位：未来接入餐厅排队/预订服务。",
        "slot": "booking.restaurant", "status": "reserved", "toggleable": False, "builtin": True,
    },
]


def _states(ctx: Any) -> dict[str, bool]:
    conn = ctx.db.connect()
    try:
        rows = conn.execute("SELECT plugin_id, enabled FROM plugins_state").fetchall()
    finally:
        conn.close()
    return {r["plugin_id"]: bool(r["enabled"]) for r in rows}


def _custom_manifests(ctx: Any) -> list[dict[str, Any]]:
    """Read declarative manifests from data/plugins/*.json. They are listed but never executed."""
    plugin_dir = ctx.data_dir / "plugins"
    if not plugin_dir.is_dir():
        return []
    out = []
    for path in sorted(plugin_dir.glob("*.json"))[:20]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("id") and data.get("name"):
                out.append({
                    "id": str(data["id"])[:40], "name": str(data["name"])[:60],
                    "version": str(data.get("version", "-"))[:20], "description": str(data.get("description", ""))[:300],
                    "slot": str(data.get("slot", "external"))[:40], "status": "manifest_only", "toggleable": False, "builtin": False,
                })
        except (OSError, ValueError):
            logger.warning("Ignored invalid plugin manifest: %s", path.name)
    return out


def list_plugins(ctx: Any) -> list[dict[str, Any]]:
    states = _states(ctx)
    out = []
    for p in BUILTIN_PLUGINS:
        item = dict(p)
        item["enabled"] = bool(states.get(p["id"], False)) if p["toggleable"] else False
        out.append(item)
    out.extend(_custom_manifests(ctx))
    return out


def set_plugin_enabled(ctx: Any, plugin_id: str, enabled: bool) -> dict[str, Any]:
    plugin = next((p for p in BUILTIN_PLUGINS if p["id"] == plugin_id), None)
    if not plugin:
        raise ValueError("插件不存在")
    if not plugin["toggleable"]:
        raise ValueError("该插件为预留位，当前版本不可启用")
    conn = ctx.db.connect()
    try:
        conn.execute(
            "INSERT INTO plugins_state (plugin_id, enabled, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(plugin_id) DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at",
            (plugin_id, int(bool(enabled)), now_iso()),
        )
        conn.commit()
    finally:
        conn.close()
    return {"plugin_id": plugin_id, "enabled": bool(enabled)}


def _packing_note(constraints: dict[str, Any], dest: dict[str, Any]) -> dict[str, str]:
    days = int(constraints.get("days") or 3)
    items = ["身份证/护照等证件、少量现金与常用银行卡", "手机充电器、充电宝（符合乘车/乘机规定）", "舒适防滑的步行鞋"]
    if days >= 3:
        items.append(f"换洗衣物（{days} 天建议至少准备 {min(days, 5)} 套内搭，按洗衣条件调整）")
    if constraints.get("dietary"):
        items.append("肠胃药/个人常用药（已记录饮食偏好：" + str(constraints["dietary"])[:40] + "）")
    else:
        items.append("肠胃药、创可贴等常用药品")
    items.append("折叠伞或轻便雨衣（出发前查看实时天气）")
    if constraints.get("children"):
        items.append("儿童证件、常用药、零食与湿巾")
    if constraints.get("elderly"):
        items.append("老人常用药、慢病药物与医保卡")
    if int(constraints.get("days") or 0) >= 5:
        items.append("便携洗衣液或一次性内衣（长行程）")
    season = str(dest.get("best_season") or "")
    if season:
        items.append(f"按季节准备衣物（{season[:40]}…）")
    content = "；".join(f"{i + 1}. {x}" for i, x in enumerate(items)) + "。清单由“智能打包清单”插件生成，请按个人需求增减。"
    return {"type": "plugin_packing_list", "title": "智能打包清单（插件）", "content": content}


def apply_plan_hooks(ctx: Any, plans: list[dict[str, Any]], constraints: dict[str, Any], dest: dict[str, Any]) -> None:
    if not _states(ctx).get("packing_list"):
        return
    for plan in plans:
        notes = plan.get("notes") or []
        if not any(isinstance(n, dict) and n.get("type") == "plugin_packing_list" for n in notes):
            notes.append(_packing_note(constraints, dest))
        plan["notes"] = notes
