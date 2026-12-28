"""Trip / plan persistence, AI generation orchestration, collaboration and sharing."""
from __future__ import annotations

import copy
import json
import logging
import secrets
from datetime import date, timedelta
from typing import Any

from ..db import now_iso
from . import destination_service, hiking_service, llm, planner_engine, planner_parser, plugin_service, weather_service
from .planner_engine import SCHEMES, SCHEME_BY_STYLE, WEEKDAYS_CN

logger = logging.getLogger(__name__)

ALLOWED_TRANSPORTS = planner_parser.ALLOWED_TRANSPORTS
ALLOWED_PACES = ["relaxed", "moderate", "intense"]
VALID_INTERESTS = set(planner_parser.INTEREST_KEYWORDS.keys())
VALID_AVOID = set(planner_parser.AVOID_KEYWORDS.keys())


class TripError(RuntimeError):
    def __init__(self, message: str, *, code: str = "trip_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _jdump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _jload(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


def _clean_constraints(base: dict[str, Any], overrides: dict[str, Any] | None) -> dict[str, Any]:
    c = copy.deepcopy(base)
    if not overrides:
        return c
    if isinstance(overrides.get("destination"), str) and overrides["destination"].strip():
        c["destination"] = overrides["destination"].strip()[:12]
    if overrides.get("days") is not None:
        try:
            c["days"] = max(1, min(int(overrides["days"]), 15))
        except (TypeError, ValueError):
            pass
    if isinstance(overrides.get("start_date"), str) and overrides["start_date"].strip():
        try:
            c["start_date"] = date.fromisoformat(overrides["start_date"].strip()).isoformat()
        except ValueError:
            pass
    for key, low, high in (("travelers_count", 1, 20), ("children", 0, 10), ("elderly", 0, 10)):
        if overrides.get(key) is not None:
            try:
                c[key] = max(low, min(int(overrides[key]), high))
            except (TypeError, ValueError):
                pass
    for key in ("budget_per_person", "budget_total", "intercity_budget_per_person", "shopping_budget_total"):
        if key in overrides:
            val = overrides[key]
            if val in (None, ""):
                c[key] = None if key in ("budget_per_person", "budget_total") else 0
            else:
                try:
                    num = float(val)
                    if 0 <= num <= 10_000_000:
                        c[key] = num
                except (TypeError, ValueError):
                    pass
    if isinstance(overrides.get("interests"), list):
        c["interests"] = [x for x in dict.fromkeys(overrides["interests"]) if x in VALID_INTERESTS]
    if isinstance(overrides.get("avoid"), list):
        c["avoid"] = [x for x in dict.fromkeys(overrides["avoid"]) if x in VALID_AVOID]
    if overrides.get("transport") in ALLOWED_TRANSPORTS:
        c["transport"] = overrides["transport"]
    if overrides.get("pace") in ALLOWED_PACES:
        c["pace"] = overrides["pace"]
    for key in ("origin", "dietary", "notes"):
        if isinstance(overrides.get(key), str):
            c[key] = overrides[key].strip()[:300]
    if isinstance(overrides.get("must_visit"), list):
        c["must_visit"] = [str(x).strip()[:60] for x in overrides["must_visit"] if str(x).strip()][:12]
    if overrides.get("budget_style") in ("balanced", "budget", "premium"):
        c["budget_style"] = overrides["budget_style"]
    if overrides.get("use_personalization") is not None:
        c["use_personalization"] = bool(overrides["use_personalization"])
    return c


def load_personalization(ctx: Any, user_id: int, destination_name: str | None = None) -> dict[str, Any]:
    conn = ctx.db.connect()
    try:
        pref = conn.execute("SELECT * FROM user_preferences WHERE user_id = ?", (user_id,)).fetchone()
        rows = conn.execute(
            "SELECT title, content, destination, tags, type FROM knowledge_items WHERE user_id = ? ORDER BY updated_at DESC LIMIT 30",
            (user_id,),
        ).fetchall()
    finally:
        conn.close()
    likes = _jload(pref["likes"], []) if pref else []
    dislikes = _jload(pref["dislikes"], []) if pref else []
    knowledge: list[str] = []
    # Prioritise notes about the target city, then other recent items.
    ordered = sorted(rows, key=lambda r: 0 if destination_name and (r["destination"] == destination_name or destination_name in (r["content"] or "") + (r["title"] or "")) else 1)
    for r in ordered[:12]:
        text = f"{r['type']} | {r['title']} | {r['content']}"
        knowledge.append(text[:400])
    return {
        "likes": likes if isinstance(likes, list) else [],
        "dislikes": dislikes if isinstance(dislikes, list) else [],
        "preferred_pace": pref["pace"] if pref else "moderate",
        "dietary": pref["dietary"] if pref else "",
        "notes": pref["notes"] if pref else "",
        "knowledge": knowledge,
    }


def _attach_weather(plans: list[dict[str, Any]], forecast: dict[str, Any]) -> None:
    by_date = {d["date"]: d for d in forecast.get("days", [])}
    if not by_date:
        return
    alert_lines: list[str] = []
    for plan in plans:
        for day in plan["itinerary"].get("days", []):
            w = by_date.get(day.get("date"))
            if not w:
                continue
            day["weather"] = {
                "weather": w["weather"], "icon": w["icon"], "temp_max": w["temp_max"], "temp_min": w["temp_min"],
                "precipitation_probability": w.get("precipitation_probability"), "advice": w.get("advice", ""),
                "alerts": w.get("alerts", []), "source": w.get("source", forecast.get("provider", "")),
            }
            for alert in w.get("alerts", []):
                line = f"{day.get('date')} {w['weather']}：{alert['message']}"
                if line not in alert_lines:
                    alert_lines.append(line)
        if alert_lines:
            existing = {n.get("title") for n in plan.get("notes", []) if isinstance(n, dict)}
            if "天气预报提醒" not in existing:
                plan["notes"].insert(0, {"type": "weather_alert", "title": "天气预报提醒", "content": "；".join(alert_lines[:4]) + " 可在每日行程页一键应用雨天/恶劣天气调整。"})


ENHANCE_SYSTEM_PROMPT = """你是资深中文旅行规划师。你会收到一个由规则引擎已经生成好的三天/多天行程摘要。
你的任务只是优化文案和解读，不得修改任何景点、日期、时间、价格、预约或交通事实，不得新增行程中没有的地点或承诺。
只输出一个 JSON 对象：
{
  "trip_title": "20字以内的行程标题",
  "plans": {
    "A": {"summary": "120字以内方案概述", "highlights": ["3-4条亮点，每条40字内"], "ai_comment": "120字以内取舍点评", "pros": ["最多2条补充优点"], "cons": ["最多1条补充提醒"]},
    "B": {...}, "C": {...}
  }
}
如果某个方案信息不足，就保留原摘要，不要编造。"""


async def _enhance_plans_with_llm(ctx: Any, dest_name: str, constraints: dict[str, Any], plans: list[dict[str, Any]]) -> tuple[str | None, list[str]]:
    warnings: list[str] = []
    if not llm.resolve_models(ctx, "guide_generation"):
        return None, warnings
    compact = []
    for plan in plans:
        compact.append({
            "code": plan["code"], "name": plan["name"], "style": plan["style"],
            "estimated_per_person": plan["budget"].get("estimated_per_person"),
            "days": [
                {
                    "day": d["day"], "date": d["date"], "weather": (d.get("weather") or {}).get("weather"),
                    "attractions": [i["title"] for i in d["items"] if i.get("type") == "attraction"],
                    "meals": [i["title"] for i in d["items"] if i.get("type") == "meal"],
                    "transfer_minutes": sum(int(i.get("duration_min") or 0) for i in d["items"] if i.get("type") == "transport"),
                }
                for d in plan["itinerary"]["days"]
            ],
            "dimensions": {k: v["score"] for k, v in plan["analysis"]["dimensions"].items()},
            "pros": plan["analysis"].get("pros", []), "cons": plan["analysis"].get("cons", []),
        })
    user_content = _jdump({
        "destination": dest_name, "days": constraints.get("days"), "travelers": constraints.get("travelers_count"),
        "budget_per_person": constraints.get("budget_per_person"), "interests": constraints.get("interests"),
        "avoid": constraints.get("avoid"), "pace": constraints.get("pace"), "plans": compact,
    })
    messages = [{"role": "system", "content": ENHANCE_SYSTEM_PROMPT}, {"role": "user", "content": user_content}]
    try:
        result = await llm.chat_with_fallback(ctx, "guide_generation", messages, temperature=0.3, max_tokens=1800)
        data = llm.extract_json(result["content"])
        if not isinstance(data, dict):
            raise ValueError("LLM output is not an object")
    except (llm.ModelError, ValueError) as exc:
        warnings.append(f"AI 文案增强不可用，已保留规则引擎结果：{exc}")
        return None, warnings
    title = data.get("trip_title") if isinstance(data.get("trip_title"), str) and 2 <= len(data["trip_title"].strip()) <= 40 else None
    plan_updates = data.get("plans") if isinstance(data.get("plans"), dict) else {}
    label = f"{result['model_name']} ({result['upstream_model']})"
    for plan in plans:
        upd = plan_updates.get(plan["code"])
        if not isinstance(upd, dict):
            continue
        changed = False
        if isinstance(upd.get("summary"), str) and 10 <= len(upd["summary"].strip()) <= 400:
            plan["summary"] = upd["summary"].strip()
            changed = True
        if isinstance(upd.get("highlights"), list):
            hs = [str(x).strip()[:80] for x in upd["highlights"] if isinstance(x, str) and x.strip()][:5]
            if len(hs) >= 2:
                plan["highlights"] = hs
                changed = True
        if isinstance(upd.get("ai_comment"), str) and upd["ai_comment"].strip():
            plan["analysis"]["ai_comment"] = upd["ai_comment"].strip()[:400]
            changed = True
        for field in ("pros", "cons"):
            items = upd.get(field)
            if isinstance(items, list):
                extra = [str(x).strip()[:100] for x in items if isinstance(x, str) and x.strip()][:2 if field == "pros" else 1]
                if extra:
                    plan["analysis"][field] = list(plan["analysis"].get(field, [])) + [x for x in extra if x not in plan["analysis"].get(field, [])][:(5 if field == "pros" else 4)]
                    changed = True
        if changed:
            plan["ai_enhanced"] = True
            plan["ai_model"] = label
    if any(p.get("ai_enhanced") for p in plans):
        return title, warnings
    return title, warnings


def _insert_plan(conn: Any, trip_id: int, plan: dict[str, Any], now: str) -> int:
    cur = conn.execute(
        """
        INSERT INTO plans (trip_id, code, name, style, summary, highlights, analysis, itinerary, budget,
                           accommodation, notes, alternatives, total_score, ai_enhanced, ai_model, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trip_id, plan["code"], plan["name"], plan["style"], plan.get("summary", ""),
            _jdump(plan.get("highlights", [])), _jdump(plan.get("analysis", {})), _jdump(plan.get("itinerary", {})),
            _jdump(plan.get("budget", {})), _jdump(plan.get("accommodation", {})), _jdump(plan.get("notes", [])),
            _jdump(plan.get("alternatives", [])), float(plan.get("total_score", 0)),
            int(bool(plan.get("ai_enhanced"))), plan.get("ai_model"), now, now,
        ),
    )
    return int(cur.lastrowid)


def plan_row_to_public(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["highlights"] = _jload(d.get("highlights"), [])
    d["analysis"] = _jload(d.get("analysis"), {})
    d["itinerary"] = _jload(d.get("itinerary"), {"days": []})
    d["budget"] = _jload(d.get("budget"), {})
    d["accommodation"] = _jload(d.get("accommodation"), {})
    d["notes"] = _jload(d.get("notes"), [])
    d["alternatives"] = _jload(d.get("alternatives"), [])
    d["ai_enhanced"] = bool(d.get("ai_enhanced"))
    return d


def _trip_row_to_public(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["travelers"] = _jload(d.get("travelers"), {})
    d["constraints"] = _jload(d.get("constraints"), {})
    d["share_enabled"] = bool(d.get("share_enabled"))
    d.pop("share_token", None) if not d.get("share_enabled") else None
    return d


def get_trip_access(ctx: Any, trip_id: int, user: dict[str, Any]) -> tuple[dict[str, Any], str]:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not row:
            raise TripError("行程不存在或无权访问", code="not_found", status=404)
        if row["owner_id"] == user["id"]:
            return dict(row), "owner"
        member = conn.execute(
            "SELECT role FROM trip_members WHERE trip_id = ? AND user_id = ?", (trip_id, user["id"])
        ).fetchone()
        if not member:
            raise TripError("行程不存在或无权访问", code="not_found", status=404)
        return dict(row), member["role"]
    finally:
        conn.close()


def _require_edit(role: str) -> None:
    if role not in ("owner", "editor"):
        raise TripError("你没有编辑该行程的权限（只读协作者）", code="forbidden", status=403)


def _require_owner(role: str) -> None:
    if role != "owner":
        raise TripError("只有行程创建者可以执行此操作", code="forbidden", status=403)


def _get_members(ctx: Any, trip_id: int) -> list[dict[str, Any]]:
    conn = ctx.db.connect()
    try:
        owner = conn.execute(
            "SELECT u.id, u.username, u.display_name FROM trips t JOIN users u ON u.id = t.owner_id WHERE t.id = ?", (trip_id,)
        ).fetchone()
        rows = conn.execute(
            "SELECT u.id, u.username, u.display_name, m.role, m.created_at FROM trip_members m JOIN users u ON u.id = m.user_id WHERE m.trip_id = ? ORDER BY m.id",
            (trip_id,),
        ).fetchall()
    finally:
        conn.close()
    out = []
    if owner:
        out.append({"user_id": owner["id"], "username": owner["username"], "display_name": owner["display_name"] or owner["username"], "role": "owner"})
    for r in rows:
        out.append({"user_id": r["id"], "username": r["username"], "display_name": r["display_name"] or r["username"], "role": r["role"], "added_at": r["created_at"]})
    return out


def _get_plans(ctx: Any, trip_id: int) -> list[dict[str, Any]]:
    conn = ctx.db.connect()
    try:
        rows = conn.execute("SELECT * FROM plans WHERE trip_id = ? ORDER BY id ASC", (trip_id,)).fetchall()
    finally:
        conn.close()
    return [plan_row_to_public(r) for r in rows]


def get_trip_detail(ctx: Any, trip_id: int, user: dict[str, Any]) -> dict[str, Any]:
    row, role = get_trip_access(ctx, trip_id, user)
    conn = ctx.db.connect()
    try:
        owner = conn.execute("SELECT username, display_name FROM users WHERE id = ?", (row["owner_id"],)).fetchone()
    finally:
        conn.close()
    detail = _trip_row_to_public(row)
    detail["plans"] = _get_plans(ctx, trip_id)
    detail["members"] = _get_members(ctx, trip_id)
    detail["access_role"] = role
    detail["owner"] = {"username": owner["username"], "display_name": owner["display_name"] or owner["username"]} if owner else None
    detail["share_token"] = row.get("share_token") if row.get("share_enabled") else None
    return detail


def list_trips(ctx: Any, user: dict[str, Any]) -> list[dict[str, Any]]:
    conn = ctx.db.connect()
    try:
        rows = conn.execute(
            """
            SELECT t.*, u.username AS owner_username, u.display_name AS owner_display_name,
                   CASE WHEN t.owner_id = ? THEN 'owner' ELSE COALESCE(m.role, 'viewer') END AS access_role,
                   (SELECT COUNT(*) FROM plans p WHERE p.trip_id = t.id) AS plan_count
            FROM trips t
            JOIN users u ON u.id = t.owner_id
            LEFT JOIN trip_members m ON m.trip_id = t.id AND m.user_id = ?
            WHERE t.owner_id = ? OR m.user_id IS NOT NULL
            ORDER BY t.updated_at DESC, t.id DESC
            """,
            (user["id"], user["id"], user["id"]),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d.pop("share_token", None)
            d["travelers"] = _jload(d.get("travelers"), {})
            constraints = _jload(d.get("constraints"), {})
            d["constraints"] = constraints
            d["cover_image"] = d.get("cover_image")
            d["share_enabled"] = bool(d.get("share_enabled"))
            selected = conn.execute("SELECT * FROM plans WHERE id = ?", (d.get("selected_plan_id"),)).fetchone() if d.get("selected_plan_id") else None
            if selected:
                sp = dict(selected)
                budget = _jload(sp.get("budget"), {})
                d["selected_plan"] = {
                    "id": sp["id"], "code": sp["code"], "name": sp["name"], "style": sp["style"],
                    "summary": sp["summary"], "total_score": sp["total_score"],
                    "estimated_per_person": budget.get("estimated_per_person"),
                    "estimated_total": budget.get("estimated_total"),
                }
            else:
                d["selected_plan"] = None
            out.append(d)
        return out
    finally:
        conn.close()


async def generate_trip(ctx: Any, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    prompt = str(payload.get("prompt") or "").strip()
    overrides = payload.get("constraints") if isinstance(payload.get("constraints"), dict) else {}
    use_ai = bool(payload.get("use_ai", True))
    if not prompt and not overrides.get("destination"):
        raise TripError("请输入你的旅行需求，或至少填写目的地。", code="empty_prompt", status=422)
    if len(prompt) > 3000:
        raise TripError("需求描述过长，请控制在 3000 字以内。", code="prompt_too_long", status=422)

    conn = ctx.db.connect()
    try:
        dest_rows = conn.execute("SELECT id, name FROM destinations ORDER BY is_seed DESC").fetchall()
    finally:
        conn.close()
    dest_names = [r["name"] for r in dest_rows]
    warnings: list[str] = []

    # Pre-parse with rules to know the destination and pass its POI names to must-visit detection.
    prelim = planner_parser.parse_rules(prompt, date.today(), destination_names=dest_names) if prompt else {"constraints": {"destination": overrides.get("destination")}}
    prelim_dest = prelim["constraints"].get("destination") or overrides.get("destination")
    dest_pois = []
    if prelim_dest:
        existing = destination_service.get_destination_by_name(ctx, str(prelim_dest))
        if existing:
            b = destination_service.get_bundle(ctx, existing["id"])
            dest_pois = b["pois"] if b else []

    if prompt:
        parsed = await planner_parser.parse_requirements(
            ctx, prompt, destination_names=dest_names, dest_pois=dest_pois, use_llm=use_ai
        )
        constraints = _clean_constraints(parsed["constraints"], overrides)
        warnings.extend(parsed.get("warnings", []))
        parse_meta = {"method": parsed.get("method"), "parsed_fields": parsed.get("parsed_fields"), "missing_fields": parsed.get("missing_fields"), "llm_model": parsed.get("llm_model")}
    else:
        base = planner_parser.parse_rules("", date.today())["constraints"]
        constraints = _clean_constraints(base, overrides)
        parse_meta = {"method": "manual", "parsed_fields": list(overrides.keys()), "missing_fields": []}
    constraints["raw_prompt"] = prompt
    constraints.setdefault("use_personalization", True)

    city = constraints.get("destination")
    if not city:
        raise TripError("未能识别目的地城市。请补充“去哪个城市”，或使用高级选项手动填写目的地。", code="missing_destination", status=422)

    if not constraints.get("start_date"):
        default_start = (date.today() + timedelta(days=7)).isoformat()
        constraints["start_date"] = default_start
        warnings.append(f"未指定出发日期，已暂定 {default_start}（一周后），可在行程页修改。")
    try:
        start_obj = date.fromisoformat(constraints["start_date"])
    except ValueError as exc:
        raise TripError("出发日期格式不正确，应为 YYYY-MM-DD", code="invalid_date", status=422) from exc
    constraints["days"] = max(1, min(int(constraints.get("days") or 3), 15))
    constraints["travelers_count"] = max(1, min(int(constraints.get("travelers_count") or 1), 20))

    dest = await destination_service.ensure_destination(ctx, city, user_id=user["id"])
    constraints["destination"] = dest["name"]
    bundle = destination_service.get_bundle(ctx, dest["id"])
    if not bundle or len(bundle["pois"]) < 2:
        raise TripError(f"“{dest['name']}”暂无可用的结构化景点数据，无法生成行程。", code="insufficient_data", status=422)

    # Personalisation: preferences and knowledge base feed scoring, with explicit user preferences taking priority.
    personal = {"likes": [], "dislikes": [], "knowledge": []}
    if constraints.get("use_personalization", True):
        personal = load_personalization(ctx, user["id"], dest["name"])
        if constraints.get("dietary") and not constraints.get("dietary_from_prompt"):
            pass
        if not constraints.get("dietary") and personal.get("dietary"):
            constraints["dietary"] = personal["dietary"]
        if personal.get("knowledge"):
            constraints["personal_knowledge_used"] = len(personal["knowledge"])

    # Build A / B / C deterministically; later schemes avoid POIs already used earlier to increase contrast.
    used_ids: set[int] = set()
    plans: list[dict[str, Any]] = []
    for scheme in SCHEMES:
        plan = planner_engine.build_scheme_plan(bundle, constraints, scheme["code"], used_ids=set(used_ids), personal=personal)
        for day in plan["itinerary"]["days"]:
            for item in day["items"]:
                if item.get("type") == "attraction" and item.get("poi_id") is not None:
                    used_ids.add(item["poi_id"])
        plans.append(plan)

    # Weather: attach when the date window is within the forecast horizon; never fail generation on weather errors.
    forecast_meta: dict[str, Any] | None = None
    if start_obj <= date.today() + timedelta(days=15):
        try:
            forecast = await weather_service.get_forecast(
                ctx, city=dest["name"], lat=dest.get("lat"), lon=dest.get("lon"),
                start_date=constraints["start_date"], days=constraints["days"], best_season=dest.get("best_season", ""),
            )
            _attach_weather(plans, forecast)
            forecast_meta = {"provider": forecast.get("provider"), "source": forecast.get("source"), "fetched_at": forecast.get("fetched_at"), "forecast_available": forecast.get("forecast_available")}
            warnings.extend(forecast.get("warnings", []))
            warnings.extend(forecast.get("notes", [])[:1])
        except weather_service.WeatherError as exc:
            warnings.append(f"天气服务暂时不可用，未附带天气预报：{exc}")
    else:
        warnings.append("出发日期距今天超过 15 天，暂未附带逐日天气预报，出发前 7 天可在行程页刷新。")

    llm_title = None
    if use_ai:
        try:
            llm_title, ai_warnings = await _enhance_plans_with_llm(ctx, dest["name"], constraints, plans)
            warnings.extend(ai_warnings)
        except Exception as exc:  # LLM enhancement must never break plan generation.
            logger.exception("LLM enhancement failed")
            warnings.append(f"AI 文案增强失败，已保留确定性规划结果：{exc}")

    plugin_service.apply_plan_hooks(ctx, plans, constraints, dest)
    nights = max(constraints["days"] - 1, 0)
    title = (llm_title or f"{dest['name']} {constraints['days']}天{nights}晚旅行计划").strip()
    now = now_iso()
    travelers = {
        "count": constraints["travelers_count"], "children": constraints.get("children", 0),
        "elderly": constraints.get("elderly", 0), "group_type": constraints.get("group_type", "solo"),
    }
    best_plan = max(plans, key=lambda p: p.get("total_score", 0))
    conn = ctx.db.connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO trips (owner_id, title, destination_id, destination_name, start_date, days, travelers, constraints,
                               status, selected_plan_id, source, version, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'planned', NULL, 'ai', 1, ?, ?)
            """,
            (
                user["id"], title, dest["id"], dest["name"], constraints["start_date"], constraints["days"],
                _jdump(travelers), _jdump(constraints), now, now,
            ),
        )
        trip_id = int(cur.lastrowid)
        plan_ids: dict[str, int] = {}
        for plan in plans:
            plan_ids[plan["code"]] = _insert_plan(conn, trip_id, plan, now)
        conn.execute("UPDATE trips SET selected_plan_id = ? WHERE id = ?", (plan_ids[best_plan["code"]], trip_id))
        conn.commit()
    finally:
        conn.close()

    detail = get_trip_detail(ctx, trip_id, user)
    detail["generation"] = {
        "parse": parse_meta, "warnings": list(dict.fromkeys(warnings)), "weather": forecast_meta,
        "ai_enhanced": any(p.get("ai_enhanced") for p in plans),
        "planner": "constraint-engine-v1" + ("+llm-copywriting" if any(p.get("ai_enhanced") for p in plans) else ""),
    }
    return detail


def update_trip(ctx: Any, trip_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    row, role = get_trip_access(ctx, trip_id, user)
    _require_edit(role)
    now = now_iso()
    title = str(payload.get("title", row["title"])).strip()[:120] or row["title"]
    start_date = row["start_date"]
    if "start_date" in payload and payload["start_date"]:
        try:
            start_date = date.fromisoformat(str(payload["start_date"])).isoformat()
        except ValueError as exc:
            raise TripError("出发日期格式应为 YYYY-MM-DD", code="invalid_date", status=422) from exc
    status = str(payload.get("status", row["status"]))
    if status not in ("planning", "planned", "confirmed", "completed"):
        status = row["status"]
    cover_image = payload.get("cover_image", row.get("cover_image"))
    share_enabled = int(bool(payload.get("share_enabled", row.get("share_enabled"))))
    share_token = row.get("share_token")
    if share_enabled and not share_token:
        share_token = secrets.token_urlsafe(18)
    travelers = _jload(row.get("travelers"), {})
    if isinstance(payload.get("travelers"), dict) and isinstance(payload["travelers"].get("member_names"), list):
        names = [str(x).strip()[:20] for x in payload["travelers"]["member_names"] if str(x).strip()][:20]
        travelers["member_names"] = names
    conn = ctx.db.connect()
    try:
        conn.execute(
            """
            UPDATE trips SET title = ?, start_date = ?, status = ?, cover_image = ?, share_enabled = ?,
                             share_token = ?, travelers = ?, version = version + 1, updated_at = ?
            WHERE id = ?
            """,
            (title, start_date, status, cover_image, share_enabled, share_token, _jdump(travelers), now, trip_id),
        )
        if start_date != row.get("start_date"):
            start_obj = date.fromisoformat(start_date)
            plans_rows = conn.execute("SELECT id, itinerary FROM plans WHERE trip_id = ?", (trip_id,)).fetchall()
            for pr in plans_rows:
                itinerary = _jload(pr["itinerary"], {"days": []})
                for idx, day in enumerate(itinerary.get("days", [])):
                    d = start_obj + timedelta(days=idx)
                    day["date"] = d.isoformat()
                    day["weekday"] = WEEKDAYS_CN[d.weekday()]
                itinerary["start_date"] = start_date
                conn.execute("UPDATE plans SET itinerary = ?, updated_at = ? WHERE id = ?", (_jdump(itinerary), now, pr["id"]))
        conn.commit()
    finally:
        conn.close()
    return get_trip_detail(ctx, trip_id, user)


def delete_trip(ctx: Any, trip_id: int, user: dict[str, Any]) -> None:
    row, role = get_trip_access(ctx, trip_id, user)
    _require_owner(role)
    conn = ctx.db.connect()
    try:
        conn.execute("DELETE FROM trips WHERE id = ?", (trip_id,))
        conn.commit()
    finally:
        conn.close()


def select_plan(ctx: Any, trip_id: int, plan_id: int, user: dict[str, Any]) -> dict[str, Any]:
    _, role = get_trip_access(ctx, trip_id, user)
    _require_edit(role)
    conn = ctx.db.connect()
    try:
        plan = conn.execute("SELECT id FROM plans WHERE id = ? AND trip_id = ?", (plan_id, trip_id)).fetchone()
        if not plan:
            raise TripError("方案不存在", code="not_found", status=404)
        conn.execute("UPDATE trips SET selected_plan_id = ?, status = 'planned', version = version + 1, updated_at = ? WHERE id = ?", (plan_id, now_iso(), trip_id))
        conn.commit()
    finally:
        conn.close()
    return get_trip_detail(ctx, trip_id, user)


def _sanitize_itinerary(itinerary: Any, fallback: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(itinerary, dict) or not isinstance(itinerary.get("days"), list):
        raise TripError("行程数据格式不正确", code="validation_error", status=422)
    if len(itinerary["days"]) > 30:
        raise TripError("行程天数超出上限", code="validation_error", status=422)
    cleaned_days = []
    for day in itinerary["days"]:
        if not isinstance(day, dict) or not isinstance(day.get("items"), list) or len(day["items"]) > 60:
            raise TripError("每日行程数据格式不正确", code="validation_error", status=422)
        items = []
        for raw in day["items"]:
            if not isinstance(raw, dict):
                continue
            if raw.get("type") not in ("attraction", "meal", "transport", "rest"):
                continue
            item = dict(raw)
            item["id"] = str(item.get("id") or planner_engine._uid())[:40]
            item["title"] = str(item.get("title") or "")[:120]
            item["type"] = raw["type"]
            try:
                item["cost"] = max(0.0, min(float(item.get("cost") or 0), 1_000_000))
            except (TypeError, ValueError):
                item["cost"] = 0.0
            try:
                item["duration_min"] = max(0, min(int(item.get("duration_min") or 0), 1440))
            except (TypeError, ValueError):
                item["duration_min"] = 0
            for key in ("notes", "note"):
                if key in item:
                    item[key] = str(item[key] or "")[:500]
            items.append(item)
        new_day = dict(day)
        new_day["items"] = items
        cleaned_days.append(new_day)
    out = dict(itinerary)
    out["days"] = cleaned_days
    for key in ("start_date", "days_count", "transport_mode", "pace", "planner"):
        if key not in out and key in fallback:
            out[key] = fallback[key]
    return out


def update_plan(ctx: Any, trip_id: int, plan_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    trip, role = get_trip_access(ctx, trip_id, user)
    _require_edit(role)
    detail = get_trip_detail(ctx, trip_id, user)
    plan = next((p for p in detail["plans"] if p["id"] == plan_id), None)
    if not plan:
        raise TripError("方案不存在", code="not_found", status=404)
    constraints = detail["constraints"]
    bundle = destination_service.get_bundle(ctx, trip["destination_id"]) if trip.get("destination_id") else None
    if not bundle:
        raise TripError("目的地的数据已被移除，无法重新计算预算", code="destination_missing", status=422)
    if "itinerary" in payload:
        plan["itinerary"] = _sanitize_itinerary(payload["itinerary"], plan.get("itinerary") or {})
    if "summary" in payload and isinstance(payload["summary"], str):
        plan["summary"] = payload["summary"].strip()[:500]
    if "highlights" in payload and isinstance(payload["highlights"], list):
        plan["highlights"] = [str(x).strip()[:100] for x in payload["highlights"] if str(x).strip()][:6]
    if "accommodation" in payload and isinstance(payload["accommodation"], dict):
        merged_acc = dict(plan.get("accommodation") or {})
        for key in ("name", "reason", "avg_price", "lat", "lon", "stay_area_id", "price_level"):
            if key in payload["accommodation"]:
                merged_acc[key] = payload["accommodation"][key]
        try:
            merged_acc["avg_price"] = max(0.0, float(merged_acc.get("avg_price") or 0))
        except (TypeError, ValueError):
            merged_acc["avg_price"] = plan["accommodation"].get("avg_price", 350)
        plan["accommodation"] = merged_acc
    # If the client edited transport mode inside the itinerary, treat it as the trip constraint.
    if plan["itinerary"].get("transport_mode") in ALLOWED_TRANSPORTS:
        constraints["transport"] = plan["itinerary"]["transport_mode"]
    if plan["itinerary"].get("pace") in ALLOWED_PACES:
        constraints["pace"] = plan["itinerary"]["pace"]
    planner_engine.recalculate_plan(plan, bundle, constraints)
    # Key highlights are regenerated only when not explicitly edited.
    if "highlights" not in payload:
        highlights = []
        for d in plan["itinerary"].get("days", [])[:3]:
            names = [i["title"] for i in d.get("items", []) if i.get("type") == "attraction"][:2]
            if names:
                highlights.append(f"第{d.get('day')}天：{'、'.join(names)}")
        highlights.append(f"预计人均 ¥{plan['budget']['estimated_per_person']:.0f}（{plan['budget']['travelers_count']} 人总计约 ¥{plan['budget']['estimated_total']:.0f}）")
        plan["highlights"] = highlights
    now = now_iso()
    conn = ctx.db.connect()
    try:
        conn.execute(
            """
            UPDATE plans SET summary = ?, highlights = ?, analysis = ?, itinerary = ?, budget = ?, accommodation = ?,
                             notes = ?, total_score = ?, updated_at = ?
            WHERE id = ? AND trip_id = ?
            """,
            (
                plan.get("summary", ""), _jdump(plan.get("highlights", [])), _jdump(plan.get("analysis", {})),
                _jdump(plan["itinerary"]), _jdump(plan["budget"]), _jdump(plan["accommodation"]),
                _jdump(plan.get("notes", [])), float(plan.get("total_score", 0)), now, plan_id, trip_id,
            ),
        )
        conn.execute(
            "UPDATE trips SET constraints = ?, version = version + 1, updated_at = ? WHERE id = ?",
            (_jdump(constraints), now, trip_id),
        )
        conn.commit()
    finally:
        conn.close()
    updated = get_trip_detail(ctx, trip_id, user)
    return {"trip": updated, "plan": next(p for p in updated["plans"] if p["id"] == plan_id)}


def replan_plan(ctx: Any, trip_id: int, plan_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    trip, role = get_trip_access(ctx, trip_id, user)
    _require_edit(role)
    detail = get_trip_detail(ctx, trip_id, user)
    plan = next((p for p in detail["plans"] if p["id"] == plan_id), None)
    if not plan:
        raise TripError("方案不存在", code="not_found", status=404)
    if not trip.get("destination_id"):
        raise TripError("目的地信息缺失，无法重新规划", code="destination_missing", status=422)
    bundle = destination_service.get_bundle(ctx, trip["destination_id"])
    if not bundle:
        raise TripError("目的地数据不存在", code="destination_missing", status=422)
    constraints = detail["constraints"]
    if payload.get("mode") in ALLOWED_TRANSPORTS:
        constraints["transport"] = payload["mode"]
    if payload.get("pace") in ALLOWED_PACES:
        constraints["pace"] = payload["pace"]
    mode = constraints.get("transport") or "public_transit"
    pace = constraints.get("pace") or "moderate"
    day_no = payload.get("day")
    start_time = payload.get("start_time")
    start_min = None
    if isinstance(start_time, str) and start_time:
        start_min = planner_engine.to_min(start_time, None)
        if start_min is None:
            raise TripError("开始时间格式应为 HH:MM", code="validation_error", status=422)
    acc = plan.get("accommodation") or {}
    stay = {"name": acc.get("name", "住宿区域"), "lat": acc.get("lat") or bundle["destination"].get("lat"), "lon": acc.get("lon") or bundle["destination"].get("lon")}
    itinerary = plan["itinerary"]
    preserve_order = bool(payload.get("preserve_order"))
    for day in itinerary.get("days", []):
        if day_no is not None:
            try:
                if int(day.get("day")) != int(day_no):
                    continue
            except (TypeError, ValueError):
                continue
        planner_engine.replan_day(
            day, stay=stay, style=plan.get("style", "classic"), mode=mode, pace=pace,
            dietary=constraints.get("dietary", ""), start_min=start_min, preserve_order=preserve_order,
        )
    itinerary["transport_mode"] = mode
    itinerary["pace"] = pace
    planner_engine.recalculate_plan(plan, bundle, constraints)
    now = now_iso()
    conn = ctx.db.connect()
    try:
        conn.execute(
            """
            UPDATE plans SET itinerary = ?, budget = ?, analysis = ?, notes = ?, total_score = ?, updated_at = ?
            WHERE id = ? AND trip_id = ?
            """,
            (_jdump(plan["itinerary"]), _jdump(plan["budget"]), _jdump(plan["analysis"]), _jdump(plan["notes"]), float(plan["total_score"]), now, plan_id, trip_id),
        )
        conn.execute("UPDATE trips SET constraints = ?, version = version + 1, updated_at = ? WHERE id = ?", (_jdump(constraints), now, trip_id))
        conn.commit()
    finally:
        conn.close()
    updated = get_trip_detail(ctx, trip_id, user)
    return {"trip": updated, "plan": next(p for p in updated["plans"] if p["id"] == plan_id)}


def fuse_plans(ctx: Any, trip_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    trip, role = get_trip_access(ctx, trip_id, user)
    _require_edit(role)
    detail = get_trip_detail(ctx, trip_id, user)
    plan_ids = payload.get("plan_ids")
    if not isinstance(plan_ids, list) or not (2 <= len(plan_ids) <= 3):
        raise TripError("请选择 2-3 个方案进行融合", code="validation_error", status=422)
    source_plans = [p for p in detail["plans"] if p["id"] in plan_ids]
    if len(source_plans) < 2:
        raise TripError("所选方案不足两个", code="validation_error", status=422)
    source_plans.sort(key=lambda p: {"A": 0, "B": 1, "C": 2}.get(p["code"], 9))
    try:
        fused_itinerary = planner_engine.fuse_itineraries(source_plans)
    except ValueError as exc:
        raise TripError(str(exc), code="validation_error", status=422) from exc
    bundle = destination_service.get_bundle(ctx, trip["destination_id"]) if trip.get("destination_id") else None
    constraints = detail["constraints"]
    if not bundle:
        raise TripError("目的地数据缺失，无法计算融合方案预算", code="destination_missing", status=422)

    # Avoid visiting the same POI twice after fusing days from different schemes.
    seen_pois: set[int] = set()
    poi_by_id = {p["id"]: p for p in bundle["pois"]}
    style = source_plans[0].get("style", "classic")
    acc = copy.deepcopy(source_plans[0].get("accommodation") or {})
    stay = {"name": acc.get("name", "住宿区域"), "lat": acc.get("lat") or bundle["destination"].get("lat"), "lon": acc.get("lon") or bundle["destination"].get("lon")}
    for day in fused_itinerary["days"]:
        changed = False
        new_items = []
        for item in day.get("items", []):
            if item.get("type") == "attraction":
                pid = item.get("poi_id")
                if pid is not None and pid in seen_pois:
                    # Try replacing with a not-yet-used alternative from the same day.
                    alt = next((a for a in day.get("alternatives", []) if a.get("poi_id") not in seen_pois and a.get("poi_id") in poi_by_id), None)
                    if alt:
                        p = poi_by_id[alt["poi_id"]]
                        replacement = planner_engine.select_daytime_poi_for_add(p, planner_engine.to_min(item.get("time")))
                        replacement["slot"] = item.get("slot", "day")
                        new_items.append(replacement)
                        seen_pois.add(alt["poi_id"])
                    changed = True
                    continue
                if pid is not None:
                    seen_pois.add(pid)
            new_items.append(item)
        # Remove stale transport items so the day is rebuilt cleanly.
        day["items"] = [i for i in new_items if i.get("type") != "transport"]
        if changed:
            planner_engine.replan_day(day, stay=stay, style=style, mode=fused_itinerary.get("transport_mode", "public_transit"), pace=fused_itinerary.get("pace", "moderate"), dietary=constraints.get("dietary", ""))
        else:
            # Still rebuild legs/timings for consistency across fused sources.
            planner_engine.replan_day(day, stay=stay, style=style, mode=fused_itinerary.get("transport_mode", "public_transit"), pace=fused_itinerary.get("pace", "moderate"), dietary=constraints.get("dietary", ""))

    codes = "+".join(p["code"] for p in source_plans)
    fused = {
        "code": "F", "name": f"融合方案（{codes}）", "style": style,
        "summary": f"由方案 {codes} 按天融合：{'+'.join(p['name'] for p in source_plans)}。已去除跨天重复景点，并重新计算交通、预算与评分。",
        "highlights": ["融合多个方案的优势日行程", f"预计预算将在重算后显示"], "analysis": {},
        "itinerary": fused_itinerary, "budget": {}, "accommodation": acc, "notes": [], "alternatives": [],
        "total_score": 0, "ai_enhanced": False,
    }
    planner_engine.recalculate_plan(fused, bundle, constraints)
    fused["highlights"] = [f"第{d['day']}天：{'、'.join([i['title'] for i in d.get('items', []) if i.get('type') == 'attraction'][:2]) or '自由活动'}" for d in fused_itinerary["days"][:3]]
    fused["highlights"].append(f"预计人均 ¥{fused['budget']['estimated_per_person']:.0f}（{fused['budget']['travelers_count']} 人总计约 ¥{fused['budget']['estimated_total']:.0f}）")
    now = now_iso()
    conn = ctx.db.connect()
    try:
        # Replace any earlier fusion plan for this trip to avoid clutter.
        conn.execute("DELETE FROM plans WHERE trip_id = ? AND code = 'F'", (trip_id,))
        new_id = _insert_plan(conn, trip_id, fused, now)
        conn.execute("UPDATE trips SET selected_plan_id = ?, version = version + 1, updated_at = ? WHERE id = ?", (new_id, now, trip_id))
        conn.commit()
    finally:
        conn.close()
    updated = get_trip_detail(ctx, trip_id, user)
    return {"trip": updated, "plan": next(p for p in updated["plans"] if p["id"] == new_id)}


def add_member(ctx: Any, trip_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    _, role = get_trip_access(ctx, trip_id, user)
    _require_owner(role)
    username = str(payload.get("username") or "").strip()
    member_role = payload.get("role") if payload.get("role") in ("viewer", "editor") else "viewer"
    if not username:
        raise TripError("请输入协作者用户名", code="validation_error", status=422)
    conn = ctx.db.connect()
    try:
        target = conn.execute("SELECT id, username, display_name, is_active FROM users WHERE username = ?", (username,)).fetchone()
        if not target or not target["is_active"]:
            raise TripError(f"用户“{username}”不存在或已被停用", code="user_not_found", status=404)
        if target["id"] == user["id"]:
            raise TripError("无需添加自己为协作者", code="validation_error", status=422)
        conn.execute(
            "INSERT INTO trip_members (trip_id, user_id, role, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(trip_id, user_id) DO UPDATE SET role = excluded.role",
            (trip_id, target["id"], member_role, now_iso()),
        )
        conn.commit()
    finally:
        conn.close()
    return get_trip_detail(ctx, trip_id, user)


def remove_member(ctx: Any, trip_id: int, member_user_id: int, user: dict[str, Any]) -> dict[str, Any]:
    _, role = get_trip_access(ctx, trip_id, user)
    _require_owner(role)
    conn = ctx.db.connect()
    try:
        conn.execute("DELETE FROM trip_members WHERE trip_id = ? AND user_id = ?", (trip_id, member_user_id))
        conn.commit()
    finally:
        conn.close()
    return get_trip_detail(ctx, trip_id, user)


def get_public_guide(ctx: Any, token: str) -> dict[str, Any]:
    if not token or len(token) < 16:
        raise TripError("分享链接无效", code="not_found", status=404)
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM trips WHERE share_token = ? AND share_enabled = 1", (token,)).fetchone()
        if not row:
            raise TripError("分享链接不存在或已关闭", code="not_found", status=404)
        owner = conn.execute("SELECT display_name, username FROM users WHERE id = ?", (row["owner_id"],)).fetchone()
        plan = None
        if row["selected_plan_id"]:
            plan = conn.execute("SELECT * FROM plans WHERE id = ? AND trip_id = ?", (row["selected_plan_id"], row["id"])).fetchone()
        if plan is None:
            plan = conn.execute("SELECT * FROM plans WHERE trip_id = ? ORDER BY total_score DESC, id ASC LIMIT 1", (row["id"],)).fetchone()
    finally:
        conn.close()
    p = plan_row_to_public(plan) if plan else None
    if p:
        # Strip internal/private fields from the public payload.
        p.pop("ai_model", None)
    return {
        "title": row["title"], "destination_name": row["destination_name"], "start_date": row["start_date"],
        "days": row["days"], "travelers": _jload(row["travelers"], {}),
        "author": (owner["display_name"] or owner["username"]) if owner else "旅行者",
        "plan": p, "updated_at": row["updated_at"],
    }


def _load_mutable_plan(ctx: Any, trip_id: int, plan_id: int, user: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    trip, role = get_trip_access(ctx, trip_id, user)
    _require_edit(role)
    detail = get_trip_detail(ctx, trip_id, user)
    plan = next((p for p in detail["plans"] if p["id"] == plan_id), None)
    if not plan:
        raise TripError("方案不存在", code="not_found", status=404)
    if not trip.get("destination_id"):
        raise TripError("目的地数据缺失", code="destination_missing", status=422)
    bundle = destination_service.get_bundle(ctx, trip["destination_id"])
    if not bundle:
        raise TripError("目的地数据缺失", code="destination_missing", status=422)
    return detail, plan, bundle, detail["constraints"]


def _replan_and_save(ctx: Any, trip_id: int, plan_id: int, user: dict[str, Any], plan: dict[str, Any], bundle: dict[str, Any], constraints: dict[str, Any], day_nos: list[int], *, preserve_order: bool = False) -> dict[str, Any]:
    acc = plan.get("accommodation") or {}
    stay = {"name": acc.get("name", "住宿区域"), "lat": acc.get("lat") or bundle["destination"].get("lat"), "lon": acc.get("lon") or bundle["destination"].get("lon")}
    mode = constraints.get("transport") or "public_transit"
    pace = constraints.get("pace") or "moderate"
    for day in plan["itinerary"].get("days", []):
        if int(day.get("day") or 0) in day_nos:
            planner_engine.replan_day(
                day, stay=stay, style=plan.get("style", "classic"), mode=mode, pace=pace,
                dietary=constraints.get("dietary", ""), preserve_order=preserve_order,
            )
    planner_engine.recalculate_plan(plan, bundle, constraints)
    return update_plan(ctx, trip_id, plan_id, user, {"itinerary": plan["itinerary"], "accommodation": plan.get("accommodation")})


def add_attraction_to_plan(ctx: Any, trip_id: int, plan_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    detail, plan, bundle, constraints = _load_mutable_plan(ctx, trip_id, plan_id, user)
    try:
        day_no = int(payload.get("day"))
        poi_id = int(payload.get("poi_id"))
    except (TypeError, ValueError) as exc:
        raise TripError("请选择要加入的天数和景点", code="validation_error", status=422) from exc
    day = next((d for d in plan["itinerary"].get("days", []) if int(d.get("day") or 0) == day_no), None)
    if not day:
        raise TripError("目标天数不存在", code="not_found", status=404)
    poi = next((p for p in bundle["pois"] if p.get("id") == poi_id), None)
    if not poi:
        raise TripError("景点不存在", code="not_found", status=404)
    for d in plan["itinerary"].get("days", []):
        existing_ids = {i.get("poi_id") for i in d.get("items", []) if i.get("type") == "attraction"}
        if poi_id in existing_ids:
            if int(d.get("day") or 0) == day_no:
                raise TripError(f"第 {day_no} 天已经包含「{poi['name']}」", code="duplicate", status=409)
            raise TripError(f"「{poi['name']}」已经在第 {d.get('day')} 天的行程中，请先移除后再添加", code="duplicate", status=409)
    item = planner_engine.select_daytime_poi_for_add(poi, 600)
    item["slot"] = "evening" if planner_engine._is_evening(poi) else "day"
    day["items"].append(item)
    # Replan on a copy first and verify the new attraction actually fits before saving.
    acc = plan.get("accommodation") or {}
    stay = {"name": acc.get("name", "住宿区域"), "lat": acc.get("lat") or bundle["destination"].get("lat"), "lon": acc.get("lon") or bundle["destination"].get("lon")}
    trial_day = copy.deepcopy(day)
    planner_engine.replan_day(
        trial_day, stay=stay, style=plan.get("style", "classic"),
        mode=constraints.get("transport") or "public_transit", pace=constraints.get("pace") or "moderate",
        dietary=constraints.get("dietary", ""), preserve_order=False,
    )
    if not any(i.get("type") == "attraction" and i.get("poi_id") == poi_id for i in trial_day.get("items", [])):
        raise TripError(
            f"第 {day_no} 天的时间已排满，无法在不超时的情况下再加入「{poi['name']}」。请先移除或缩短当天其他景点，或选择其他天添加。",
            code="day_full", status=422,
        )
    return _replan_and_save(ctx, trip_id, plan_id, user, plan, bundle, constraints, [day_no], preserve_order=False)


def insert_hiking_route_into_plan(
    plan: dict[str, Any], bundle: dict[str, Any], constraints: dict[str, Any], route: dict[str, Any], day_no: Any = None
) -> dict[str, Any]:
    """Mutate the plan: replace one day with a dedicated hiking day. Raises TripError on validation errors."""
    days = plan.get("itinerary", {}).get("days", [])
    if not days:
        raise TripError("当前方案没有可安排的日期", code="no_days", status=422)
    if day_no in (None, ""):
        counts = sorted(
            (sum(1 for i in d.get("items", []) if i.get("type") == "attraction" and i.get("slot") != "evening"), int(d.get("day") or 0))
            for d in days
        )
        day_no = counts[0][1]
    try:
        day_no = int(day_no)
    except (TypeError, ValueError) as exc:
        raise TripError("目标天数无效", code="validation_error", status=422) from exc
    day = next((d for d in days if int(d.get("day") or 0) == day_no), None)
    if not day:
        raise TripError("目标天数不存在", code="not_found", status=404)
    for d in days:
        existing = next(
            (i for i in d.get("items", []) if i.get("type") == "attraction" and i.get("kind") == "hiking" and i.get("hiking_route_id") == route.get("id")),
            None,
        )
        if existing:
            raise TripError(f"「{route['name']}」已经在第 {d.get('day')} 天的行程中，无需重复添加。", code="duplicate", status=409)
    replaced = [str(i.get("title") or "") for i in day.get("items", []) if i.get("type") == "attraction"]
    acc = plan.get("accommodation") or {}
    stay = {
        "name": acc.get("name", "住宿区域"),
        "lat": acc.get("lat") or bundle["destination"].get("lat"),
        "lon": acc.get("lon") or bundle["destination"].get("lon"),
    }
    planner_engine.compose_hiking_day(
        day, route, stay=stay, mode=constraints.get("transport") or "public_transit",
        pace=constraints.get("pace") or "moderate",
    )
    return {"day": day_no, "replaced": replaced, "title": f"徒步：{route['name']}"}


def add_hiking_route_to_plan(ctx: Any, trip_id: int, plan_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    detail, plan, bundle, constraints = _load_mutable_plan(ctx, trip_id, plan_id, user)
    try:
        route_id = int(payload.get("route_id"))
    except (TypeError, ValueError) as exc:
        raise TripError("请选择要加入的徒步路线", code="validation_error", status=422) from exc
    route = hiking_service.get_route(ctx, route_id)
    if int(route.get("suggested_days") or 1) > 1:
        raise TripError(
            f"「{route['name']}」为多日徒步路线（建议 {route['suggested_days']} 天，参考 {route['duration_hours']} 小时），"
            "暂不支持按单日加入行程；可在「徒步专题」查看完整轨迹，或改选单日徒步路线。",
            code="multiday_route", status=422,
        )
    result = insert_hiking_route_into_plan(plan, bundle, constraints, route, payload.get("day"))
    saved = _replan_and_save(ctx, trip_id, plan_id, user, plan, bundle, constraints, [result["day"]], preserve_order=True)
    saved["hiking_insert"] = result
    return saved


def replace_meal_in_plan(ctx: Any, trip_id: int, plan_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    detail, plan, bundle, constraints = _load_mutable_plan(ctx, trip_id, plan_id, user)
    try:
        day_no = int(payload.get("day"))
        food_id = int(payload.get("food_id"))
    except (TypeError, ValueError) as exc:
        raise TripError("请选择要更换的餐饮", code="validation_error", status=422) from exc
    meal = payload.get("meal") if payload.get("meal") in ("lunch", "dinner") else "lunch"
    day = next((d for d in plan["itinerary"].get("days", []) if int(d.get("day") or 0) == day_no), None)
    if not day:
        raise TripError("目标天数不存在", code="not_found", status=404)
    food = next((f for f in bundle["foods"] if f.get("id") == food_id), None)
    if not food:
        raise TripError("餐饮选项不存在", code="not_found", status=404)
    item = next((i for i in day.get("items", []) if i.get("type") == "meal" and i.get("meal") == meal), None)
    if not item:
        raise TripError("当天没有该用餐安排", code="not_found", status=404)
    area = food.get("area") or ""
    item["title"] = f"{food['name']}（{area}）" if area and area not in food["name"] else food["name"]
    item["cost"] = round(float(food.get("avg_cost") or 0), 2)
    item["food_id"] = food_id
    item["area"] = area
    item["address"] = area
    if food.get("lat") is not None and food.get("lon") is not None:
        item["lat"], item["lon"] = float(food["lat"]), float(food["lon"])
    item["note"] = str(food.get("description") or "") + "（已手动更换，请出发前确认营业状态）"
    return _replan_and_save(ctx, trip_id, plan_id, user, plan, bundle, constraints, [day_no], preserve_order=True)
