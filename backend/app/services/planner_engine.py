"""Deterministic itinerary engine: selection, clustering, timeline, budget and scoring.

The engine never invents external facts: it only uses records from the destination
knowledge base or live-research extraction, and labels uncertain fields.
"""
from __future__ import annotations

import copy
import math
import re
import uuid
from datetime import date, timedelta
from typing import Any

from .maps_service import MODE_LABELS, estimate_leg, haversine_km
from .planner_parser import INTEREST_TAG_ALIASES, PACE_LABELS, TRANSPORT_LABELS, WEEKDAYS_CN

SCHEMES: list[dict[str, Any]] = [
    {
        "code": "A", "style": "classic", "name": "经典景点路线",
        "tagline": "首访优选 · 覆盖核心地标",
        "summary": "优先安排最能代表目的地的经典景点，路线按片区聚类，适合第一次到访、希望一次看全核心景观的旅行者。",
        "stay_tags": ["景点近", "交通", "市中心", "西湖", "古城", "外滩", "景观", "老城"],
        "color": "#2563eb",
    },
    {
        "code": "B", "style": "local", "name": "本地特色深度体验路线",
        "tagline": "市井烟火 · 在地文化",
        "summary": "减少游客化商业街区，把时间留给本地人常去的街巷、市场与老字号，节奏更从容，适合想深入感受城市日常的旅行者。",
        "stay_tags": ["历史街区", "文化", "古城", "文艺", "美食", "老城", "安静", "街区"],
        "color": "#0d9488",
    },
    {
        "code": "C", "style": "relax", "name": "高性价比轻松休闲路线",
        "tagline": "少走路 · 控预算 · 留白多",
        "summary": "优先免费或低价景点，控制每天步行与景点数量，选择性价比更高的住宿片区和餐饮，适合带老人孩子、预算敏感或不想太累的旅行者。",
        "stay_tags": ["性价比", "安静", "交通枢纽", "民宿", "交通"],
        "color": "#d97706",
    },
]

STYLE_BY_CODE = {s["code"]: s["style"] for s in SCHEMES}
SCHEME_BY_STYLE = {s["style"]: s for s in SCHEMES}

PACE_LIMITS = {
    # max_minutes: total daytime attraction minutes; max_transit: estimated round-trip transfer minutes;
    # max_per_day: hard cap of daytime attractions; latest_end: daytime attractions must finish by this time.
    "relaxed": {"max_minutes": 300, "max_transit": 130, "max_per_day": 3, "start": 9 * 60, "latest_end": 17 * 60 + 30},
    "moderate": {"max_minutes": 390, "max_transit": 155, "max_per_day": 3, "start": 8 * 60 + 30, "latest_end": 17 * 60 + 45},
    "intense": {"max_minutes": 480, "max_transit": 195, "max_per_day": 4, "start": 8 * 60, "latest_end": 18 * 60},
}

LOCAL_TRANSPORT_PER_DAY = {"walking": 5, "bicycle": 15, "public_transit": 25, "mixed": 30, "driving": 70, "rideshare": 80}
ENTERTAINMENT_PER_DAY = {"classic": 45, "local": 35, "relax": 15}
BREAKFAST_COST = {"classic": 22, "local": 18, "relax": 15}
MEAL_TARGET = {"classic": {"lunch": 85, "dinner": 125}, "local": {"lunch": 65, "dinner": 95}, "relax": {"lunch": 50, "dinner": 70}}

DIMENSION_LABELS = {
    "experience": "旅行体验",
    "attraction_quality": "景点质量",
    "route_reasonableness": "路线合理性",
    "cost_value": "预计消费性价比",
    "transport_convenience": "交通便利程度",
    "crowd_comfort": "人流舒适度",
    "time_efficiency": "时间利用效率",
    "group_fit": "适合同行人员",
}


def _uid() -> str:
    return uuid.uuid4().hex[:10]


def to_min(value: str | int | float | None, default: int = 540) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    if not isinstance(value, str):
        return default
    try:
        hh, mm = value.strip().split(":")
        return int(hh) * 60 + int(mm)
    except (ValueError, AttributeError):
        return default


def fmt_time(minutes: int) -> str:
    m = int(minutes) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _is_evening(poi: dict[str, Any]) -> bool:
    return poi.get("best_time") == "evening"


def _tags(poi: dict[str, Any]) -> list[str]:
    tags = poi.get("tags") or []
    return tags if isinstance(tags, list) else []


def _scores(poi: dict[str, Any]) -> dict[str, Any]:
    scores = poi.get("scores") or {}
    return scores if isinstance(scores, dict) else {}


def _loc(obj: dict[str, Any], title: str | None = None) -> dict[str, Any]:
    return {
        "title": title or obj.get("name") or obj.get("title") or "地点",
        "lat": _safe_float(obj.get("lat"), 0.0),
        "lon": _safe_float(obj.get("lon"), 0.0),
    }


def _has_coords(obj: dict[str, Any]) -> bool:
    return obj.get("lat") is not None and obj.get("lon") is not None


def _centroid(objs: list[dict[str, Any]], fallback: dict[str, Any]) -> tuple[float, float]:
    pts = [o for o in objs if _has_coords(o)]
    if not pts:
        return _safe_float(fallback.get("lat"), 0.0), _safe_float(fallback.get("lon"), 0.0)
    return sum(_safe_float(o["lat"]) for o in pts) / len(pts), sum(_safe_float(o["lon"]) for o in pts) / len(pts)


def _prepare_pois(dest: dict[str, Any], pois: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copy POIs and give approximate coordinates to location-unknown dynamic entries."""
    out: list[dict[str, Any]] = []
    base_lat = _safe_float(dest.get("lat"), 0.0)
    base_lon = _safe_float(dest.get("lon"), 0.0)
    for idx, raw in enumerate(pois):
        p = copy.deepcopy(raw)
        p["tags"] = _tags(p)
        p["scores"] = _scores(p)
        if not _has_coords(p):
            angle = idx * 2.399963
            p["lat"] = base_lat + 0.018 * math.sin(angle)
            p["lon"] = base_lon + 0.018 * math.cos(angle)
            p["coord_approximate"] = True
        out.append(p)
    return out


def _soft_avoid_penalty(poi: dict[str, Any], avoid: list[str]) -> float:
    tags = set(_tags(poi))
    penalty = 0.0
    if "商业化" in avoid and "商业化" in tags:
        penalty += 3.5
    if "网红" in avoid and "网红" in tags:
        penalty += 3.0
    if "购物" in avoid and tags & {"购物", "商业"}:
        penalty += 3.0
    if "爬山" in avoid and "爬山" in tags:
        penalty += 3.0
    if "拥挤" in avoid and int(poi.get("crowd_level") or 3) >= 4:
        penalty += 2.0
    if "博物馆" in avoid and "博物馆" in tags:
        penalty += 3.0
    if "长距离步行" in avoid and (poi.get("recommended_minutes") or 120) >= 150 or ("长距离步行" in avoid and "爬山" in tags):
        penalty += 1.5
    return penalty


def _hard_excluded(poi: dict[str, Any], avoid: list[str]) -> bool:
    tags = set(_tags(poi))
    if "商业化" in avoid and "商业化" in tags:
        return True
    if "网红" in avoid and "网红" in tags:
        return True
    if "购物" in avoid and tags & {"购物", "商业"}:
        return True
    if "爬山" in avoid and "爬山" in tags:
        return True
    if "拥挤" in avoid and int(poi.get("crowd_level") or 3) >= 4:
        return True
    if "博物馆" in avoid and "博物馆" in tags:
        return True
    return False


def _poi_score(poi: dict[str, Any], style: str, constraints: dict[str, Any], personal: dict[str, Any], used_ids: set[int]) -> float:
    score = float(_scores(poi).get(style, 3) or 3)
    tags = set(_tags(poi))
    crowd = int(poi.get("crowd_level") or 3)
    if style == "classic" and "经典" in tags:
        score += 0.5
    if style == "local":
        if tags & {"本地", "小众", "市井", "街区"}:
            score += 0.7
        if tags & {"商业化", "网红"}:
            score -= 1.2
    if style == "relax":
        score -= 0.25 * max(0, crowd - 3)
        if _safe_float(poi.get("ticket_cost")) == 0:
            score += 0.4
        if "爬山" in tags:
            score -= 1.2
        if "夜游" in tags and _is_evening(poi):
            score -= 0.2

    interest_boost = 0.0
    tags_l = _tags(poi)
    for interest in constraints.get("interests", []):
        aliases = INTEREST_TAG_ALIASES.get(interest, [])
        if any(t in tags_l for t in aliases) or (interest == "亲子" and "亲子" in tags_l):
            interest_boost += 0.6
    score += min(interest_boost, 1.8)

    children = int(constraints.get("children") or 0)
    elderly = int(constraints.get("elderly") or 0)
    if children:
        if "亲子" in tags:
            score += 0.7
        if "爬山" in tags or crowd >= 5:
            score -= 0.8
        if poi.get("indoor"):
            score += 0.2
    if elderly:
        if "爬山" in tags or int(poi.get("recommended_minutes") or 120) > 170:
            score -= 1.2
        if poi.get("indoor"):
            score += 0.4

    score -= _soft_avoid_penalty(poi, constraints.get("avoid", []))

    likes = [str(x) for x in personal.get("likes", [])]
    dislikes = [str(x) for x in personal.get("dislikes", [])]
    name = str(poi.get("name", ""))
    joined_tags = " ".join(tags_l)
    if any(like and (like in joined_tags or like in name) for like in likes):
        score += 0.8
    if any(dis and (dis in joined_tags or dis in name) for dis in dislikes):
        score -= 1.2
    for note in personal.get("knowledge", []):
        text = str(note)
        if name and name in text:
            if any(k in text for k in ("踩雷", "不喜欢", "不想再去", "失望", "避雷", "太累")):
                score -= 1.2
            else:
                score += 0.7

    if poi.get("id") in used_ids:
        score -= 0.9
    if name in constraints.get("must_visit", []):
        score += 10.0
    return score


def _pick_stay(stays: list[dict[str, Any]], scheme: dict[str, Any], dest: dict[str, Any], constraints: dict[str, Any], style: str) -> dict[str, Any]:
    if not stays:
        base = _safe_float(dest.get("lat"), 0.0)
        base_lon = _safe_float(dest.get("lon"), 0.0)
        return {
            "id": None, "name": "市中心交通便利区域（示例住宿片区）",
            "reason": "动态目的地暂无住宿片区数据，暂以市中心/交通便利区域作为动线锚点，请预订前自行核实酒店位置与价格。",
            "price_level": 2, "avg_price": 360 if style != "relax" else 280,
            "lat": base, "lon": base_lon, "tags": ["交通"], "estimated": True,
        }
    want = set(scheme.get("stay_tags", []))
    best = None
    best_score = -1e9
    for s in stays:
        tags = set(s.get("tags") or [])
        score = 2.0 * len(tags & want)
        if style == "relax":
            # Cost-conscious scheme: cheaper reference room rates dominate, with a small bonus for value tags.
            score = -_safe_float(s.get("avg_price"), 400) / 60.0 + 0.6 * len(tags & want)
            score += 0.4 if "性价比" in tags else 0.0
        elif style == "classic":
            score -= (_safe_float(s.get("avg_price"), 400) - 420) / 300.0
        else:
            score += 0.5 if "历史街区" in tags or "文化" in tags or "文艺" in tags else 0
        if constraints.get("budget_style") == "premium":
            score += _safe_float(s.get("avg_price"), 400) / 300.0
        if score > best_score:
            best_score, best = score, s
    return copy.deepcopy(best)


def _pick_food(
    foods: list[dict[str, Any]], style: str, meal: str, anchor: tuple[float, float], usage: dict[Any, int], stay: dict[str, Any]
) -> dict[str, Any]:
    target = MEAL_TARGET[style][meal]
    if not foods:
        return {
            "id": None, "name": "当地特色餐馆（请用地图选择附近高分店）" if meal != "breakfast" else "酒店周边早餐",
            "kind": "推荐", "area": stay.get("name", "住宿片区"), "lat": stay.get("lat"), "lon": stay.get("lon"),
            "description": "动态目的地暂无餐饮数据，按当地特色预留餐费；请现场查看菜单价格。",
            "price_range": "估算", "avg_cost": target,
        }
    best = None
    best_score = -1e9
    has_fresh = any(usage.get(f["id"], 0) == 0 for f in foods)
    for f in foods:
        kind = str(f.get("kind", ""))
        score = 0.0
        if style == "classic":
            if any(k in kind for k in ("老字号", "烤鸭", "火锅", "特色", "菜")):
                score += 2.5
            if any(k in kind for k in ("本地小吃", "美食街", "市井", "面馆")):
                score -= 0.4
        elif style == "local":
            if any(k in kind for k in ("本地", "市井", "美食街", "小吃", "面馆", "夜市")):
                score += 2.5
            if "老字号" in kind:
                score += 1.0
        else:
            if any(k in kind for k in ("本地小吃", "面馆", "美食街", "市井")):
                score += 1.5
            if "老字号" in kind and _safe_float(f.get("avg_cost"), 50) > 100:
                score -= 0.8
        cost = _safe_float(f.get("avg_cost"), 50)
        score -= abs(cost - target) / 45.0
        if _has_coords(f):
            dist = haversine_km(anchor[0], anchor[1], _safe_float(f["lat"]), _safe_float(f["lon"]))
            score += max(-2.5, 1.6 - dist * 0.35)
        used_count = usage.get(f["id"], 0)
        if has_fresh and used_count > 0:
            score -= 8.0  # diversify restaurants across meals while unused options remain
        elif used_count > 0:
            score -= 2.0 * used_count
        if score > best_score:
            best_score, best = score, f
    selected = copy.deepcopy(best)
    usage[selected["id"]] = usage.get(selected["id"], 0) + 1
    return selected


def _effective_mode(mode: str, straight_km: float) -> tuple[str, bool, str]:
    if mode == "mixed":
        if straight_km <= 1.2:
            return "walking", False, "混搭：短距离步行"
        if straight_km <= 15:
            return "public_transit", False, "混搭：中距离公交/地铁"
        return "rideshare", False, "混搭：远距离打车"
    if mode == "walking" and straight_km > 3.2:
        return "public_transit", True, "步行距离超过 3.2 公里，已自动改为公交/地铁"
    if mode == "bicycle" and straight_km > 10:
        return "public_transit", True, "骑行距离超过 10 公里，已自动改为公交/地铁"
    return mode, False, ""


def _make_leg(a: dict[str, Any], b: dict[str, Any], mode: str) -> dict[str, Any]:
    straight = haversine_km(_safe_float(a["lat"]), _safe_float(a["lon"]), _safe_float(b["lat"]), _safe_float(b["lon"]))
    eff, forced, note = _effective_mode(mode, straight)
    leg = estimate_leg(eff, a, b)
    leg["from_title"] = a.get("title") or a.get("name") or "上一站"
    leg["to_title"] = b.get("title") or b.get("name") or "下一站"
    leg["from_lat"], leg["from_lon"] = _safe_float(a["lat"]), _safe_float(a["lon"])
    leg["to_lat"], leg["to_lon"] = _safe_float(b["lat"]), _safe_float(b["lon"])
    leg["requested_mode"] = mode
    leg["forced_change"] = forced
    if note:
        leg["note"] = note
    return leg


def _leg_item(leg: dict[str, Any], start_min: int) -> dict[str, Any]:
    return {
        "id": _uid(), "type": "transport", "title": f"{leg['mode_label']}前往 {leg['to_title']}",
        "from_title": leg["from_title"], "to_title": leg["to_title"],
        "from_lat": leg["from_lat"], "from_lon": leg["from_lon"], "to_lat": leg["to_lat"], "to_lon": leg["to_lon"],
        "mode": leg["mode"], "mode_label": leg["mode_label"], "distance_km": leg["distance_km"],
        "duration_min": leg["duration_min"], "source": leg["source"], "note": leg["note"],
        "requested_mode": leg.get("requested_mode", leg["mode"]), "forced_change": leg.get("forced_change", False),
        "time": fmt_time(start_min), "end_time": fmt_time(start_min + leg["duration_min"]), "cost": 0,
        "lat": leg["to_lat"], "lon": leg["to_lon"],
    }


HIKING_ITEM_FIELDS = (
    "kind", "hiking_route_id", "hiking_slug", "hiking_distance_km", "hiking_elevation_gain_m",
    "hiking_duration_hours", "hiking_suggested_days", "hiking_difficulty", "hiking_difficulty_label",
    "hiking_rating", "hiking_popularity", "hiking_warnings", "hiking_tips", "hiking_start_name",
)


def _attraction_item(poi: dict[str, Any], start_min: int, slot: str = "day") -> dict[str, Any]:
    dur = max(20, int(poi.get("recommended_minutes") or 120))
    item = {
        "id": poi.get("_item_id") or _uid(), "type": "attraction", "slot": slot,
        "poi_id": poi.get("id"), "title": poi.get("name") or poi.get("title") or "景点",
        "time": fmt_time(start_min), "end_time": fmt_time(start_min + dur), "duration_min": dur,
        "cost": round(_safe_float(poi.get("ticket_cost")), 2),
        "lat": _safe_float(poi.get("lat")), "lon": _safe_float(poi.get("lon")),
        "address": poi.get("address", ""), "category": poi.get("category", ""),
        "indoor": bool(poi.get("indoor")), "booking_required": bool(poi.get("booking_required")),
        "booking_note": poi.get("booking_note", ""), "highlights": poi.get("highlights", ""),
        "issues": poi.get("issues", ""), "tags": _tags(poi),
        "credibility": poi.get("credibility", ""), "source_name": poi.get("source_name", ""),
        "source_url": poi.get("source_url", ""), "source_tier": poi.get("source_tier"),
        "coord_approximate": bool(poi.get("coord_approximate")),
        "notes": "", "is_custom": bool(poi.get("is_custom")), "open_hours": poi.get("open_hours", ""),
        "ticket_price": poi.get("ticket_price", ""), "crowd_level": int(poi.get("crowd_level") or 3),
    }
    if poi.get("kind") == "hiking" or poi.get("hiking_route_id") is not None:
        item["kind"] = "hiking"
        for key in HIKING_ITEM_FIELDS:
            if poi.get(key) is not None:
                item[key] = poi.get(key)
    return item


def _meal_item(meal: str, food: dict[str, Any], start_min: int, duration: int, cost: float, anchor: tuple[float, float], dietary: str = "") -> dict[str, Any]:
    if _has_coords(food):
        lat, lon = _safe_float(food["lat"]), _safe_float(food["lon"])
    else:
        lat, lon = anchor
    area = food.get("area") or ""
    name = food.get("name") or ("酒店周边早餐" if meal == "breakfast" else "当地特色餐馆")
    label = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐"}.get(meal, "用餐")
    title = f"{name}（{area}）" if area and area not in name else name
    note = food.get("description") or ""
    if meal == "breakfast":
        note = "建议在住宿片区解决早餐，具体以酒店是否含早为准；预算按人均估算。"
    if dietary:
        note = (note + " " if note else "") + f"已记录饮食偏好：{dietary}。点餐时请再次确认。"
    return {
        "id": _uid(), "type": "meal", "meal": meal, "title": title, "label": label,
        "time": fmt_time(start_min), "end_time": fmt_time(start_min + duration), "duration_min": duration,
        "cost": round(float(cost), 2), "lat": lat, "lon": lon, "area": area,
        "address": area or "", "food_id": food.get("id"), "note": note,
    }


def _cluster_transit_min(pois: list[dict[str, Any]], stay: dict[str, Any], mode: str) -> int:
    """Estimate round-trip in-city transfer minutes for a candidate cluster."""
    if not pois:
        return 0
    ordered = _order_daytime(pois, stay)
    stay_loc = _loc(stay, stay.get("name", "住宿地"))
    prev = stay_loc
    total = 0
    for poi in ordered:
        leg = _make_leg(prev, _loc(poi), mode)
        total += leg["duration_min"]
        prev = _loc(poi)
    total += _make_leg(prev, stay_loc, mode)["duration_min"]
    return total


def _order_daytime(pois: list[dict[str, Any]], stay: dict[str, Any]) -> list[dict[str, Any]]:
    if len(pois) <= 1:
        return list(pois)
    remaining = list(pois)
    ordered: list[dict[str, Any]] = []
    morning = [p for p in remaining if p.get("best_time") == "morning"]
    if morning:
        first = max(morning, key=lambda p: (_safe_float(_scores(p).get("classic"), 3), p.get("crowd_level") or 3))
        ordered.append(first)
        remaining.remove(first)
    else:
        first = min(remaining, key=lambda p: haversine_km(_safe_float(stay["lat"]), _safe_float(stay["lon"]), _safe_float(p["lat"]), _safe_float(p["lon"])))
        ordered.append(first)
        remaining.remove(first)
    current = ordered[-1]
    while remaining:
        nxt = min(remaining, key=lambda p: (
            haversine_km(_safe_float(current["lat"]), _safe_float(current["lon"]), _safe_float(p["lat"]), _safe_float(p["lon"]))
            + (6.0 if p.get("best_time") == "morning" else 0.0)
        ))
        ordered.append(nxt)
        remaining.remove(nxt)
        current = nxt
    return ordered


def compose_day_items(
    *,
    day_pois: list[dict[str, Any]],
    evening_poi: dict[str, Any] | None,
    stay: dict[str, Any],
    foods: list[dict[str, Any]],
    style: str,
    mode: str,
    pace: str,
    dietary: str,
    start_min: int | None = None,
    fixed_lunch: dict[str, Any] | None = None,
    fixed_dinner: dict[str, Any] | None = None,
    fixed_breakfast_cost: float | None = None,
    food_usage: dict[Any, int] | None = None,
    pre_ordered: bool = False,
) -> list[dict[str, Any]]:
    usage = food_usage if food_usage is not None else {}
    start_min = start_min if start_min is not None else PACE_LIMITS.get(pace, PACE_LIMITS["moderate"])["start"]
    stay_loc = _loc(stay, stay.get("name", "住宿地"))
    items: list[dict[str, Any]] = []
    breakfast_cost = fixed_breakfast_cost if fixed_breakfast_cost is not None else BREAKFAST_COST.get(style, 18)
    items.append(_meal_item("breakfast", {"name": "酒店周边早餐", "area": stay.get("name", ""), "lat": stay_loc["lat"], "lon": stay_loc["lon"]}, start_min - 40, 30, breakfast_cost, (stay_loc["lat"], stay_loc["lon"])))
    cursor = start_min
    prev = stay_loc

    ordered = list(day_pois) if pre_ordered else _order_daytime(day_pois, stay)
    center = _centroid(ordered, stay) if ordered else (stay_loc["lat"], stay_loc["lon"])
    lunch_food = fixed_lunch or _pick_food(foods, style, "lunch", center, usage, stay)
    dinner_anchor_obj = evening_poi if evening_poi and _has_coords(evening_poi) else (ordered[-1] if ordered else stay)
    dinner_anchor = (_safe_float(dinner_anchor_obj.get("lat")), _safe_float(dinner_anchor_obj.get("lon")))
    dinner_food = fixed_dinner or _pick_food(foods, style, "dinner", dinner_anchor, usage, stay)

    lunch_done = False

    def go_to(target: dict[str, Any]) -> None:
        nonlocal cursor, prev
        target_loc = _loc(target)
        leg = _make_leg(prev, target_loc, mode)
        items.append(_leg_item(leg, cursor))
        cursor += leg["duration_min"]
        prev = target_loc

    def eat_lunch() -> None:
        nonlocal cursor, prev, lunch_done
        lunch_loc = {
            "title": lunch_food.get("name", "午餐"), "lat": _safe_float(lunch_food.get("lat"), center[0]) if _has_coords(lunch_food) else center[0],
            "lon": _safe_float(lunch_food.get("lon"), center[1]) if _has_coords(lunch_food) else center[1],
        }
        go_to(lunch_loc)
        cost = _safe_float(lunch_food.get("avg_cost"), MEAL_TARGET.get(style, {}).get("lunch", 60))
        items.append(_meal_item("lunch", lunch_food, cursor, 60, cost, center, dietary))
        cursor += 60
        prev = lunch_loc
        lunch_done = True

    if not ordered:
        # Long trip with exhausted POI pool: keep a genuine free block instead of padding fake attractions.
        free = {"id": _uid(), "type": "rest", "title": "自由探索 / 睡到自然醒", "time": fmt_time(cursor), "end_time": fmt_time(cursor + 150), "duration_min": 150, "cost": 0, "lat": stay_loc["lat"], "lon": stay_loc["lon"], "note": "本地知识库中可用景点已排完，留出自由活动时间，可在住宿周边随性漫步。"}
        items.append(free)
        cursor += 150
    latest_end = PACE_LIMITS.get(pace, PACE_LIMITS["moderate"]).get("latest_end", 17 * 60 + 45)
    for poi in ordered:
        preview = _make_leg(prev, _loc(poi), mode)
        dur = max(20, int(poi.get("recommended_minutes") or 120))
        would_end = cursor + preview["duration_min"] + dur
        # If visiting now would push lunch past ~13:00, eat first instead of skipping lunch.
        if not lunch_done and (
            cursor >= 11 * 60 + 30
            or cursor + preview["duration_min"] >= 12 * 60 + 10
            or (cursor >= 10 * 60 + 45 and would_end > 13 * 60)
        ):
            eat_lunch()
            preview = _make_leg(prev, _loc(poi), mode)
        # Never schedule a daytime attraction that would run past its latest reasonable end time.
        if cursor + preview["duration_min"] + dur > latest_end:
            continue
        items.append(_leg_item(preview, cursor))
        cursor += preview["duration_min"]
        item = _attraction_item(poi, cursor)
        items.append(item)
        cursor += item["duration_min"] + 10  # 入场/休整缓冲
        prev = _loc(poi)

    if not lunch_done:
        eat_lunch()

    dinner_loc = {
        "title": dinner_food.get("name", "晚餐"),
        "lat": _safe_float(dinner_food.get("lat"), dinner_anchor[0]) if _has_coords(dinner_food) else dinner_anchor[0],
        "lon": _safe_float(dinner_food.get("lon"), dinner_anchor[1]) if _has_coords(dinner_food) else dinner_anchor[1],
    }
    leg_to_dinner = _make_leg(prev, {"title": dinner_loc["title"], **dinner_loc}, mode)
    dinner_floor = 17 * 60 + 30
    rest_gap = dinner_floor - cursor - leg_to_dinner["duration_min"]
    if rest_gap >= 30:
        items.append({
            "id": _uid(), "type": "rest", "title": "自由休整 / 返回酒店小憩", "time": fmt_time(cursor),
            "end_time": fmt_time(cursor + rest_gap), "duration_min": rest_gap, "cost": 0,
            "lat": stay_loc["lat"], "lon": stay_loc["lon"],
            "note": "下午留白：可回酒店休息、喝咖啡或随意逛逛，避免行程过满。",
        })
        cursor += rest_gap
    go_to({"title": dinner_loc["title"], **dinner_loc})
    dinner_cost = _safe_float(dinner_food.get("avg_cost"), MEAL_TARGET.get(style, {}).get("dinner", 90))
    items.append(_meal_item("dinner", dinner_food, cursor, 70, dinner_cost, dinner_anchor, dietary))
    cursor += 70
    prev = {"title": dinner_loc["title"], **dinner_loc}

    if evening_poi:
        go_to(evening_poi)
        ev_item = _attraction_item(evening_poi, cursor, slot="evening")
        items.append(ev_item)
        cursor += ev_item["duration_min"]
        prev = _loc(evening_poi)

    # Return to hotel / stay area.
    ret = _make_leg(prev, stay_loc, mode)
    items.append(_leg_item(ret, cursor))
    cursor += ret["duration_min"]
    return items


def _pick_evening(
    evening_pool: list[dict[str, Any]], used: set[int], active_date: date | None, anchor_poi: dict[str, Any] | None,
    stay: dict[str, Any], style: str, constraints: dict[str, Any], personal: dict[str, Any], score_map: dict[int, float],
) -> dict[str, Any] | None:
    if not evening_pool:
        return None
    if active_date and int(constraints.get("days") or 1) == 1 and style == "relax":
        pass
    ref_lat = _safe_float(anchor_poi.get("lat")) if anchor_poi else _safe_float(stay.get("lat"))
    ref_lon = _safe_float(anchor_poi.get("lon")) if anchor_poi else _safe_float(stay.get("lon"))
    best = None
    best_score = -1e9
    for p in evening_pool:
        if p["id"] in used:
            continue
        if active_date and p.get("closed_weekday") is not None and int(p["closed_weekday"]) == active_date.weekday():
            continue
        if _hard_excluded(p, constraints.get("avoid", [])) and p.get("name") not in constraints.get("must_visit", []):
            continue
        if style == "relax":
            if int(p.get("recommended_minutes") or 90) > 110 or "爬山" in _tags(p):
                continue
        dist = haversine_km(ref_lat, ref_lon, _safe_float(p["lat"]), _safe_float(p["lon"]))
        s = score_map.get(p["id"], _poi_score(p, style, constraints, personal, used)) + max(-2.5, 1.5 - dist * 0.3)
        if s > best_score:
            best_score, best = s, p
    if best is None:
        must = [p for p in evening_pool if p.get("name") in constraints.get("must_visit", [])]
        if must:
            return must[0]
    return best


def compute_budget(
    days: list[dict[str, Any]], *, style: str, stay: dict[str, Any], constraints: dict[str, Any], dest: dict[str, Any]
) -> dict[str, Any]:
    count = max(1, int(constraints.get("travelers_count") or 1))
    mode = constraints.get("transport") or "public_transit"
    day_count = max(1, len(days))
    meal_pp = 0.0
    ticket_pp = 0.0
    for day in days:
        for item in day.get("items", []):
            if item.get("type") == "meal":
                meal_pp += _safe_float(item.get("cost"))
            elif item.get("type") == "attraction":
                ticket_pp += _safe_float(item.get("cost"))
    local_transport_pp = LOCAL_TRANSPORT_PER_DAY.get(mode, 25) * day_count
    intercity_pp = _safe_float(constraints.get("intercity_budget_per_person"))
    transport_total = (local_transport_pp + intercity_pp) * count
    nights = max(day_count - 1, 0)
    rooms = (count + 1) // 2
    hotel_nightly = _safe_float(stay.get("avg_price"), 350)
    hotel_total = rooms * nights * hotel_nightly
    food_total = meal_pp * count
    tickets_total = ticket_pp * count
    entertainment_total = ENTERTAINMENT_PER_DAY.get(style, 25) * day_count * count
    shopping_total = _safe_float(constraints.get("shopping_budget_total"))
    other_total = 20.0 * day_count * count

    totals = {
        "transport": round(transport_total, 2),
        "accommodation": round(hotel_total, 2),
        "food": round(food_total, 2),
        "tickets": round(tickets_total, 2),
        "entertainment": round(entertainment_total, 2),
        "shopping": round(shopping_total, 2),
        "other": round(other_total, 2),
    }
    total = round(sum(totals.values()), 2)
    per_person_totals = {k: round(v / count, 2) for k, v in totals.items()}
    per_person = round(total / count, 2)

    budget_per_person = constraints.get("budget_per_person")
    budget_total = constraints.get("budget_total")
    over_total = 0.0
    checks: list[bool] = []
    if budget_total is not None:
        over_total = max(over_total, max(0.0, total - float(budget_total)))
        checks.append(total <= float(budget_total))
    if budget_per_person is not None:
        over_total = max(over_total, max(0.0, (per_person - float(budget_per_person)) * count))
        checks.append(per_person <= float(budget_per_person))
    within_budget: bool | None = all(checks) if checks else None

    # Daily costs
    for idx, day in enumerate(days):
        d_meals = sum(_safe_float(i.get("cost")) for i in day.get("items", []) if i.get("type") == "meal")
        d_tickets = sum(_safe_float(i.get("cost")) for i in day.get("items", []) if i.get("type") == "attraction")
        d_local = LOCAL_TRANSPORT_PER_DAY.get(mode, 25)
        hotel_day = rooms * hotel_nightly if idx < nights else 0.0
        day["daily_cost"] = {
            "meals_per_person": round(d_meals, 2), "tickets_per_person": round(d_tickets, 2),
            "local_transport_per_person": d_local, "hotel_group": round(hotel_day, 2),
            "per_person_total": round(d_tickets + d_meals + d_local + hotel_day / count, 2),
            "group_total": round((d_tickets + d_meals + d_local) * count + hotel_day, 2),
        }

    assumptions = [
        f"人数按 {count} 人计算；住宿按 {rooms} 间 × {nights} 晚 × 均价 ¥{hotel_nightly:.0f}/间/晚估算（房型与实时价格以预订平台为准）。",
        f"餐饮按行程中推荐的早/午/晚餐人均估算，共 {day_count} 天；实际以点餐为准。",
        f"市内交通按“{TRANSPORT_LABELS.get(mode, mode)}”每人每天约 ¥{LOCAL_TRANSPORT_PER_DAY.get(mode, 25)} 估算。",
        "往返大交通（机票/高铁）未计入，除非在预算设置中填写了“往返大交通预留”。" if not intercity_pp else f"往返大交通按每人 ¥{intercity_pp:.0f} 预留（估算，以实际购票为准）。",
        "景点门票按知识库参考价估算；免费/低价信息可能调整，以景区官方当日公示为准。",
        "娱乐、购物与其他为弹性预留，可在预算管理页按实际消费记录动态校准。",
    ]
    return {
        "currency": "CNY", "travelers_count": count, "days": day_count,
        "budget_per_person": budget_per_person, "budget_total": budget_total,
        "per_person": {**per_person_totals, "total": per_person},
        "total": {**totals, "total": total},
        "estimated_total": total, "estimated_per_person": per_person,
        "within_budget": within_budget, "over_budget_amount": round(over_total, 2),
        "accommodation_estimate": {"rooms": rooms, "nights": nights, "avg_price": hotel_nightly, "total": round(hotel_total, 2)},
        "assumptions": assumptions,
    }


def _clamp(value: float, low: float = 1.0, high: float = 10.0) -> float:
    return round(max(low, min(high, value)), 1)


def analyze_plan(
    days: list[dict[str, Any]], budget: dict[str, Any], constraints: dict[str, Any], style: str, dest: dict[str, Any]
) -> dict[str, Any]:
    attractions: list[dict[str, Any]] = []
    transit_min = 0.0
    attraction_min = 0.0
    leg_count = 0
    for day in days:
        for item in day.get("items", []):
            if item.get("type") == "attraction":
                attractions.append(item)
                attraction_min += _safe_float(item.get("duration_min"), 90)
            elif item.get("type") == "transport":
                transit_min += _safe_float(item.get("duration_min"), 0)
                leg_count += 1
    day_count = max(1, len(days))
    avg_transit = transit_min / day_count
    avg_crowd = sum(_safe_float(a.get("crowd_level"), 3) for a in attractions) / max(1, len(attractions))
    avg_minutes = attraction_min / max(1, day_count)
    interests = set(constraints.get("interests", []))
    interest_hits = 0
    for a in attractions:
        tags = set(a.get("tags") or [])
        for interest in interests:
            if any(t in tags for t in INTEREST_TAG_ALIASES.get(interest, [])):
                interest_hits += 1
                break
    interest_ratio = interest_hits / max(1, len(attractions))
    style_values = [float(_safe_float(_scores_placeholder(a).get(style), 3)) for a in attractions]
    avg_style = sum(style_values) / max(1, len(style_values))

    experience = _clamp(4.5 + avg_style * 0.9 + interest_ratio * 2.0 + (0.5 if len(attractions) >= day_count * 2 else 0.0))
    attraction_quality = _clamp(3.0 + avg_style * 1.4)
    route_reasonableness = _clamp(10.0 - max(0.0, avg_transit - 35.0) / 16.0 - (0.8 if avg_transit > 140 else 0.0))

    per_person = _safe_float(budget.get("estimated_per_person"))
    bp = constraints.get("budget_per_person")
    bt = constraints.get("budget_total")
    if budget.get("within_budget") is False:
        over_ratio = _safe_float(budget.get("over_budget_amount")) / max(1.0, per_person * max(1, int(constraints.get("travelers_count") or 1)))
        cost_value = _clamp(8.5 - over_ratio * 10.0 + avg_style * 0.3)
    else:
        cost_value = _clamp(8.8 - per_person / 900.0 + avg_style * 0.35)
    if bt is not None and budget.get("within_budget"):
        cost_value = min(10.0, cost_value + 0.5)
    mode = constraints.get("transport") or "public_transit"
    transport_convenience = {"walking": 7.0, "bicycle": 7.5, "public_transit": 8.6, "mixed": 8.2, "rideshare": 8.4, "driving": 7.0}.get(mode, 8.0)
    if mode == "walking" and avg_transit > 45:
        transport_convenience -= 1.5
    transport_convenience = _clamp(transport_convenience)
    crowd_comfort = _clamp(10.0 - (avg_crowd - 1.0) * 2.1 + (0.4 if style == "local" else 0.0))
    total_day_minutes = attraction_min + transit_min + day_count * 150  # meals + buffer
    time_efficiency = _clamp((attraction_min / max(1.0, total_day_minutes)) * 16.0 + 1.0)
    group_fit = 7.5
    if interest_ratio >= 0.5:
        group_fit += 1.2
    if constraints.get("children"):
        heavy = sum(1 for a in attractions if "爬山" in (a.get("tags") or []) or _safe_float(a.get("crowd_level"), 3) >= 5)
        group_fit += 0.8 - heavy * 0.6
    if constraints.get("elderly"):
        heavy = sum(1 for a in attractions if "爬山" in (a.get("tags") or []) or _safe_float(a.get("duration_min"), 90) > 170)
        group_fit += 0.8 - heavy * 0.7
    if budget.get("within_budget") is False:
        group_fit -= 1.3
    group_fit = _clamp(group_fit)

    dims = {
        "experience": experience, "attraction_quality": attraction_quality, "route_reasonableness": route_reasonableness,
        "cost_value": cost_value, "transport_convenience": transport_convenience, "crowd_comfort": crowd_comfort,
        "time_efficiency": time_efficiency, "group_fit": group_fit,
    }
    weights = {"experience": 0.20, "attraction_quality": 0.15, "route_reasonableness": 0.15, "cost_value": 0.15,
               "transport_convenience": 0.10, "crowd_comfort": 0.10, "time_efficiency": 0.05, "group_fit": 0.10}
    total_score = round(sum(dims[k] * w for k, w in weights.items()), 1)

    top_dims = sorted(dims.items(), key=lambda kv: kv[1], reverse=True)
    low_dims = sorted(dims.items(), key=lambda kv: kv[1])[:2]
    pros: list[str] = []
    cons: list[str] = []
    pros.append(f"{DIMENSION_LABELS[top_dims[0][0]]}表现突出（{top_dims[0][1]}/10）")
    pros.append(f"每天平均游览约 {avg_minutes:.0f} 分钟，路程转场约 {avg_transit:.0f} 分钟，节奏{ '轻松' if avg_minutes <= 330 else '适中' if avg_minutes <= 430 else '偏紧凑'}")
    if budget.get("within_budget"):
        pros.append(f"估算人均 ¥{per_person:.0f}，控制在预算内")
    elif budget.get("within_budget") is None:
        pros.append(f"估算人均 ¥{per_person:.0f}，预算透明可调整")
    for key, val in low_dims:
        if key == "cost_value" and budget.get("within_budget") is False:
            cons.append(f"预计超出预算约 ¥{_safe_float(budget.get('over_budget_amount')):.0f}，可减少付费景点或降低住宿标准")
        elif key == "crowd_comfort":
            cons.append(f"部分景点人流较集中（平均拥挤度 {avg_crowd:.1f}/5），建议错峰早到")
        elif key == "route_reasonableness":
            cons.append(f"日均转场约 {avg_transit:.0f} 分钟，可考虑减少跨区景点")
        elif key == "time_efficiency":
            cons.append("行程留白较多，若想多看景点可切换更紧凑的方案")
        elif key == "transport_convenience":
            cons.append("当前交通方式在部分长距离转场时效率一般，可改用公交/地铁或打车")
        else:
            cons.append(f"{DIMENSION_LABELS[key]}相对偏低（{val}/10），可按偏好微调")
    if not cons:
        cons.append("热门景点需提前预约/购票，出发前请复核官方公告")
    best_for = {
        "classic": "第一次到访、时间有限但希望覆盖核心地标的旅行者",
        "local": "喜欢市井文化、老街美食，不想只去游客打卡点的旅行者",
        "relax": "预算敏感、带老人小孩或希望少走路的旅行者",
    }.get(style, "希望省心完成旅行规划的旅行者")
    return {
        "dimensions": {k: {"label": DIMENSION_LABELS[k], "score": v} for k, v in dims.items()},
        "total_score": total_score, "pros": pros, "cons": cons[:3], "best_for": best_for,
        "stats": {"attraction_count": len(attractions), "avg_daily_attraction_minutes": round(avg_minutes),
                  "avg_daily_transit_minutes": round(avg_transit), "avg_crowd_level": round(avg_crowd, 2)},
    }


def _scores_placeholder(item: dict[str, Any]) -> dict[str, Any]:
    """Attraction timeline items carry tags but not raw scheme scores; derive from tags."""
    tags = set(item.get("tags") or [])
    base = 3.0
    if "经典" in tags:
        base += 0.8
    if tags & {"本地", "小众", "市井"}:
        base += 0.6
    if tags & {"商业化", "网红"}:
        base -= 0.8
    if _safe_float(item.get("crowd_level"), 3) >= 4:
        base -= 0.3
    return {"classic": base + (0.5 if "经典" in tags else 0), "local": base + (0.5 if tags & {"本地", "小众"} else 0), "relax": base + (0.4 if _safe_float(item.get("cost")) == 0 else 0) - (0.5 if "爬山" in tags else 0)}


def _build_notes(
    days: list[dict[str, Any]], dest: dict[str, Any], constraints: dict[str, Any], budget: dict[str, Any], style: str
) -> list[dict[str, str]]:
    notes: list[dict[str, str]] = []
    booking_notes: list[str] = []
    seen_booking: set[str] = set()
    cautions: list[str] = []
    for day in days:
        for item in day.get("items", []):
            if item.get("type") != "attraction":
                continue
            title = item.get("title", "")
            if item.get("booking_required") and title not in seen_booking:
                seen_booking.add(title)
                booking_notes.append(f"「{title}」{item.get('booking_note') or '通常需提前预约，以官方公告为准。'}")
            if item.get("issues") and len(cautions) < 5:
                cautions.append(f"「{title}」{item.get('issues')}")
    if booking_notes:
        notes.append({"type": "booking", "title": "预约与购票提醒", "content": "；".join(booking_notes[:5]) + " 所有预约规则以景区/政府官方最新公告为准。"})
    if cautions:
        notes.append({"type": "caution", "title": "景点避坑提示", "content": "；".join(cautions[:4])})
    if dest.get("transport_overview"):
        notes.append({"type": "transport", "title": "当地交通", "content": dest["transport_overview"]})
    if constraints.get("dietary"):
        notes.append({"type": "dietary", "title": "饮食偏好", "content": f"已记录：{constraints['dietary']}。点餐前请再次向店家确认配料与辣度。"})
    if budget.get("within_budget") is False:
        notes.append({"type": "budget", "title": "预算提醒", "content": f"当前方案预计超出预算约 ¥{_safe_float(budget.get('over_budget_amount')):.0f}。可在预算管理页调整住宿/餐饮标准，或在 AI 助手中输入“预算超了，帮我降低一点成本”。"})
    elif budget.get("within_budget") is None:
        notes.append({"type": "budget", "title": "预算说明", "content": "尚未设置预算上限。本方案已按人均给出估算，可在行程预算页设置预算并记录实际支出。"})
    notes.append({"type": "weather", "title": "天气与备选", "content": "出发前 7 天请查看实时天气预报。若遇降雨、高温或大风，可在每日行程页使用“雨天/恶劣天气调整”将户外景点替换为室内备选。"})
    if dest.get("tips"):
        notes.append({"type": "general", "title": "目的地实用提醒", "content": dest["tips"]})
    if constraints.get("notes"):
        notes.append({"type": "requirement", "title": "你的特别要求", "content": str(constraints["notes"])[:300]})
    notes.append({"type": "source", "title": "信息来源与核实", "content": "行程中的开放时间、票价、预约规则来自本地知识库整理或联网检索，均可能发生变化；未核实信息已明确标注，请在预订/出发前以官方最新公告为准。"})
    return notes


def _day_theme(day_pois: list[dict[str, Any]], evening_poi: dict[str, Any] | None, dest_name: str, day_index: int) -> tuple[str, str]:
    names = [p["name"] for p in day_pois]
    if not names and not evening_poi:
        return f"{dest_name}自由活动日", "不安排固定景点，留给临时起意和休息。"
    categories = [p.get("category", "") for p in day_pois]
    theme_core = "与".join(names[:2]) if names else (evening_poi["name"] if evening_poi else "自由活动")
    title = f"{theme_core} · {day_index + 1}日"
    area_names = []
    for p in day_pois:
        addr = str(p.get("address", ""))
        for token in ("西湖", "孤山", "湖滨", "灵隐", "河坊街", "拱墅", "余杭", "东城", "西城", "海淀", "朝阳", "黄浦", "徐汇", "浦东", "普陀", "静安", "临潼", "雁塔", "碑林", "莲湖", "青羊", "武侯", "成华", "姑苏", "吴江", "思明", "集美", "岳麓", "开福", "天心", "芙蓉", "渝中", "南岸", "沙坪坝", "玄武", "秦淮", "鼓楼", "建邺"):
            if token in addr and token not in area_names:
                area_names.append(token)
                break
    area = area_names[0] if area_names else "市区"
    if len(area_names) > 1:
        area = "—".join(area_names[:2])
    summary = f"重点游玩 {'、'.join(names[:3])}" if names else "自由安排"
    if evening_poi:
        summary += f"，晚上前往{evening_poi['name']}"
    return title, f"{area}片区：{summary}。"


def build_scheme_plan(
    bundle: dict[str, Any], constraints: dict[str, Any], scheme_code: str, *, used_ids: set[int] | None = None, personal: dict[str, Any] | None = None
) -> dict[str, Any]:
    scheme = next((s for s in SCHEMES if s["code"] == scheme_code), SCHEMES[0])
    style = scheme["style"]
    personal = personal or {}
    dest = bundle["destination"]
    pois = _prepare_pois(dest, bundle.get("pois", []))
    foods = bundle.get("foods", [])
    stays = bundle.get("stay_areas", [])
    used_ids = used_ids if used_ids is not None else set()
    days_count = max(1, min(int(constraints.get("days") or 3), 15))
    pace = constraints.get("pace") or "moderate"
    limits = PACE_LIMITS.get(pace, PACE_LIMITS["moderate"])
    start_date_str = constraints.get("start_date")
    start_date = date.fromisoformat(start_date_str) if start_date_str else date.today() + timedelta(days=7)
    stay = _pick_stay(stays, scheme, dest, constraints, style)
    foods = copy.deepcopy(foods)
    for f in foods:
        if _has_coords(f):
            f["lat"], f["lon"] = _safe_float(f["lat"]), _safe_float(f["lon"])

    avoid = constraints.get("avoid", [])
    must = set(constraints.get("must_visit", []))
    filtered = [p for p in pois if (p["name"] in must or not _hard_excluded(p, avoid))]
    if len(filtered) < min(len(pois), max(days_count + 2, 5)):
        filtered = pois
    score_map = {p["id"]: _poi_score(p, style, constraints, personal, used_ids) for p in filtered}
    day_pool = [p for p in filtered if not _is_evening(p)]
    evening_pool = [p for p in filtered if _is_evening(p)]

    usage: dict[Any, int] = {}
    day_pois_ids: set[int] = set()
    evening_ids: set[int] = set()
    days_out: list[dict[str, Any]] = []

    for d_idx in range(days_count):
        cur_date = start_date + timedelta(days=d_idx)
        weekday = cur_date.weekday()
        remaining_days = days_count - d_idx

        def usable(pool: list[dict[str, Any]], used_set: set[int]) -> list[dict[str, Any]]:
            return [
                p for p in pool if p["id"] not in used_set and not (
                    p.get("closed_weekday") is not None and int(p["closed_weekday"]) == weekday and p["name"] not in must
                )
            ]

        day_candidates = usable(day_pool, day_pois_ids)
        # Target count adapts to remaining pool so 5+ day trips still get coverage.
        pool_left = sum(1 for p in day_pool if p["id"] not in day_pois_ids)
        target = max(1, min(limits["max_per_day"], math.ceil(pool_left / remaining_days))) if pool_left else 1
        if pool_left == 0:
            target = 0
        selected: list[dict[str, Any]] = []
        cluster_minutes = 0
        sel_mode = constraints.get("transport") or "public_transit"
        if target > 0 and day_candidates:
            def seed_key(p: dict[str, Any]) -> float:
                dist_stay = haversine_km(_safe_float(stay["lat"]), _safe_float(stay["lon"]), _safe_float(p["lat"]), _safe_float(p["lon"]))
                return score_map[p["id"]] - min(2.2, dist_stay / 14.0) + (5.0 if p.get("name") in must else 0.0)

            first = max(day_candidates, key=seed_key)
            selected.append(first)
            cluster_minutes += int(first.get("recommended_minutes") or 120)
            while len(selected) < target:
                remaining_cands = [p for p in day_candidates if p not in selected]
                if not remaining_cands:
                    break
                c_lat = sum(_safe_float(p["lat"]) for p in selected) / len(selected)
                c_lon = sum(_safe_float(p["lon"]) for p in selected) / len(selected)
                best_p, best_val = None, -1e9
                for p in remaining_cands:
                    dur = int(p.get("recommended_minutes") or 120)
                    if cluster_minutes + dur > limits["max_minutes"]:
                        continue
                    dist = haversine_km(c_lat, c_lon, _safe_float(p["lat"]), _safe_float(p["lon"]))
                    is_must = p.get("name") in must
                    # Strong geographic clustering: do not bolt far-away attractions onto a day.
                    if dist > 14.0 and not is_must:
                        continue
                    candidate_cluster = selected + [p]
                    transit_total = _cluster_transit_min(candidate_cluster, stay, sel_mode)
                    if transit_total > limits["max_transit"] and not (is_must and transit_total <= limits["max_transit"] * 1.25):
                        continue
                    bonus = 2.2 if dist <= 2.0 else 1.2 if dist <= 4.0 else 0.3 if dist <= 7.0 else -1.2 if dist <= 10.0 else -2.6
                    val = score_map[p["id"]] + bonus
                    if is_must:
                        val += 5.0
                    if val > best_val:
                        best_val, best_p = val, p
                if best_p is None:
                    break
                # For long trips allow lower-scoring nearby fillers; otherwise stop on clearly weak choices.
                if best_val < 1.2 and len(selected) >= 1:
                    break
                selected.append(best_p)
                cluster_minutes += int(best_p.get("recommended_minutes") or 120)

        # Evening POI: at most one, geographically close to the day's last anchor.
        evening_poi = None
        last_day_anchor = _order_daytime(selected, stay)[-1] if selected else None
        if remaining_days >= 1 and (day_pois_ids or selected):
            evening_poi = _pick_evening(evening_pool, evening_ids, cur_date, last_day_anchor, stay, style, constraints, personal, score_map)
            if evening_poi is not None and style == "relax" and len(selected) == 0:
                evening_poi = None

        ordered = _order_daytime(selected, stay)
        items = compose_day_items(
            day_pois=ordered, evening_poi=evening_poi, stay=stay, foods=foods, style=style,
            mode=constraints.get("transport") or "public_transit", pace=pace,
            dietary=constraints.get("dietary", ""), start_min=limits["start"], food_usage=usage,
        )
        scheduled_attr_ids = {i.get("poi_id") for i in items if i.get("type") == "attraction" and i.get("poi_id") is not None}
        scheduled_pois = [p for p in selected if p["id"] in scheduled_attr_ids]
        # Attractions dropped by the latest-end safety check stay available for later days.
        for p in scheduled_pois:
            day_pois_ids.add(p["id"])
        if evening_poi:
            evening_ids.add(evening_poi["id"])

        title, summary = _day_theme(_order_daytime(scheduled_pois, stay), evening_poi if evening_poi else None, dest["name"], d_idx)
        alts = []
        for p in sorted(filtered, key=lambda x: score_map[x["id"]], reverse=True):
            if p["id"] in scheduled_attr_ids or (evening_poi and p["id"] == evening_poi["id"]):
                continue
            reason = "雨天/高温室内备选" if p.get("indoor") else ("同片区备选" if scheduled_pois and haversine_km(_safe_float(scheduled_pois[0]["lat"]), _safe_float(scheduled_pois[0]["lon"]), _safe_float(p["lat"]), _safe_float(p["lon"])) <= 6 else "其他备选")
            alts.append({
                "poi_id": p["id"], "name": p["name"], "category": p.get("category", ""), "indoor": bool(p.get("indoor")),
                "lat": p["lat"], "lon": p["lon"], "cost": p.get("ticket_cost", 0), "reason": reason,
                "duration_min": p.get("recommended_minutes", 120),
            })
            if len(alts) >= 3:
                break

        days_out.append({
            "day": d_idx + 1, "date": cur_date.isoformat(), "weekday": WEEKDAYS_CN[weekday],
            "title": title, "summary": summary, "items": items, "alternatives": alts,
            "start_time": fmt_time(limits["start"]), "end_time": items[-1]["end_time"] if items else fmt_time(limits["start"]),
        })

    # Verify must-visit coverage; record unmet ones.
    scheduled_names = {i.get("title") for d in days_out for i in d["items"] if i.get("type") == "attraction"}
    unmet = [n for n in constraints.get("must_visit", []) if n not in scheduled_names]

    itinerary = {
        "days": days_out, "start_date": start_date.isoformat(), "days_count": days_count,
        "transport_mode": constraints.get("transport") or "public_transit", "pace": pace,
        "generated_at": date.today().isoformat(), "planner": "constraint-engine-v1", "ai_enhanced": False,
    }
    budget = compute_budget(days_out, style=style, stay=stay, constraints=constraints, dest=dest)
    analysis = analyze_plan(days_out, budget, constraints, style, dest)
    notes = _build_notes(days_out, dest, constraints, budget, style)
    if unmet:
        notes.insert(0, {"type": "must_visit", "title": "未能安排的必去点", "content": f"{'、'.join(unmet)} 在所选日期闭馆、被排除条件过滤或时间不足，未能排入本方案，请调整日期或偏好。"})
    highlights = []
    for d in days_out[:3]:
        names = [i["title"] for i in d["items"] if i.get("type") == "attraction"][:2]
        if names:
            highlights.append("第{}天：{}".format(d["day"], "、".join(names)))
    highlights.append(f"预计人均 ¥{budget['estimated_per_person']:.0f}（{budget['travelers_count']} 人总计约 ¥{budget['estimated_total']:.0f}）")
    if budget.get("within_budget") is True:
        highlights.append("预算控制：在设定预算内")
    accommodation = {
        "stay_area_id": stay.get("id"), "name": stay.get("name"), "reason": stay.get("reason"),
        "avg_price": stay.get("avg_price"), "price_level": stay.get("price_level"), "lat": stay.get("lat"), "lon": stay.get("lon"),
        "rooms": budget["accommodation_estimate"]["rooms"], "nights": budget["accommodation_estimate"]["nights"],
        "total": budget["accommodation_estimate"]["total"], "estimated": bool(stay.get("estimated")),
    }
    return {
        "code": scheme["code"], "name": scheme["name"], "style": style, "tagline": scheme["tagline"],
        "summary": scheme["summary"], "highlights": highlights, "analysis": analysis,
        "itinerary": itinerary, "budget": budget, "accommodation": accommodation, "notes": notes,
        "alternatives": [], "total_score": analysis["total_score"],
    }


def _item_to_poi(item: dict[str, Any]) -> dict[str, Any]:
    poi = {
        "id": item.get("poi_id"), "_item_id": item.get("id"), "name": item.get("title"),
        "lat": item.get("lat"), "lon": item.get("lon"), "recommended_minutes": item.get("duration_min") or 90,
        "ticket_cost": item.get("cost") or 0, "category": item.get("category", ""), "indoor": bool(item.get("indoor")),
        "booking_required": bool(item.get("booking_required")), "booking_note": item.get("booking_note", ""),
        "highlights": item.get("highlights", ""), "issues": item.get("issues", ""), "address": item.get("address", ""),
        "tags": item.get("tags") or [], "source_name": item.get("source_name", ""), "source_url": item.get("source_url", ""),
        "source_tier": item.get("source_tier"), "credibility": item.get("credibility", ""),
        "coord_approximate": bool(item.get("coord_approximate")), "is_custom": bool(item.get("is_custom")),
        "open_hours": item.get("open_hours", ""), "ticket_price": item.get("ticket_price", ""),
        "crowd_level": item.get("crowd_level") or 3,
    }
    for key in HIKING_ITEM_FIELDS:
        if item.get(key) is not None:
            poi[key] = item.get(key)
    return poi


def _meal_to_food(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": item.get("food_id"), "name": item.get("title", "用餐"), "area": item.get("area", ""),
        "lat": item.get("lat"), "lon": item.get("lon"), "avg_cost": item.get("cost") or 0,
        "description": item.get("note", ""),
    }


def replan_day(
    day: dict[str, Any], *, stay: dict[str, Any], style: str, mode: str, pace: str, dietary: str,
    start_min: int | None = None, preserve_order: bool = False,
) -> dict[str, Any]:
    """Rebuild a day's ordering, transport legs and timings while keeping chosen attractions/meals."""
    items = copy.deepcopy(day.get("items", []))
    if any(i.get("type") == "attraction" and i.get("kind") == "hiking" for i in items):
        # Dedicated hiking day: keep the hiking item and its meals/transfer legs intact; never drop it as "too long".
        day["items"] = items
        if items:
            day["start_time"] = items[0].get("time") or day.get("start_time")
            day["end_time"] = items[-1].get("end_time") or day.get("end_time")
        return day
    attrs_day = [i for i in items if i.get("type") == "attraction" and i.get("slot") != "evening"]
    ev = next((i for i in items if i.get("type") == "attraction" and i.get("slot") == "evening"), None)
    lunch = next((i for i in items if i.get("type") == "meal" and i.get("meal") == "lunch"), None)
    dinner = next((i for i in items if i.get("type") == "meal" and i.get("meal") == "dinner"), None)
    breakfast = next((i for i in items if i.get("type") == "meal" and i.get("meal") == "breakfast"), None)
    if start_min is None:
        if breakfast:
            start_min = to_min(breakfast.get("time"), PACE_LIMITS.get(pace, PACE_LIMITS["moderate"])["start"]) + 40
        else:
            start_min = to_min(day.get("start_time"), PACE_LIMITS.get(pace, PACE_LIMITS["moderate"])["start"])
    new_items = compose_day_items(
        day_pois=[_item_to_poi(i) for i in attrs_day],
        evening_poi=_item_to_poi(ev) if ev else None,
        stay=stay, foods=[], style=style, mode=mode, pace=pace, dietary=dietary,
        start_min=start_min,
        fixed_lunch=_meal_to_food(lunch) if lunch else None,
        fixed_dinner=_meal_to_food(dinner) if dinner else None,
        fixed_breakfast_cost=float(breakfast.get("cost")) if breakfast else None,
        pre_ordered=preserve_order,
    )
    day["items"] = new_items
    day["start_time"] = fmt_time(start_min)
    day["end_time"] = new_items[-1]["end_time"] if new_items else fmt_time(start_min)
    return day


def build_hiking_item(route: dict[str, Any], start_min: int, stay_loc: dict[str, Any]) -> dict[str, Any]:
    """Build an attraction-like itinerary item carrying hiking route metadata."""
    waypoints = route.get("waypoints") or []
    wp = waypoints[0] if waypoints else {}
    lat = _safe_float(wp.get("lat"), _safe_float(stay_loc.get("lat")))
    lon = _safe_float(wp.get("lon"), _safe_float(stay_loc.get("lon")))
    duration = max(60, min(540, int(round(_safe_float(route.get("duration_hours"), 3) * 60))))
    tags = ["徒步"] + [str(t) for t in (route.get("tags") or []) if isinstance(t, str)][:5]
    gain = route.get("elevation_gain_m")
    poi = {
        "name": f"徒步：{route['name']}", "lat": lat, "lon": lon, "recommended_minutes": duration,
        "ticket_cost": 0, "category": "徒步路线", "indoor": False, "booking_required": False,
        "highlights": route.get("highlights", ""), "issues": route.get("warnings", ""),
        "address": (f"{route.get('province', '')} {route.get('city', '')}".strip() or "轨迹起点（以现场标识为准）"),
        "tags": tags,
        "credibility": "路线数据来自 OpenStreetMap（ODbL）；里程/爬升/耗时为估算，出发前请核实",
        "source_name": route.get("source_name") or "OpenStreetMap", "source_url": route.get("source_url") or "",
        "source_tier": 3, "coord_approximate": False, "is_custom": True, "crowd_level": 3,
        "kind": "hiking", "hiking_route_id": route.get("id"), "hiking_slug": route.get("slug", ""),
        "hiking_distance_km": route.get("distance_km"), "hiking_elevation_gain_m": gain,
        "hiking_duration_hours": route.get("duration_hours"), "hiking_suggested_days": route.get("suggested_days", 1),
        "hiking_difficulty": route.get("difficulty"), "hiking_difficulty_label": route.get("difficulty_label"),
        "hiking_rating": route.get("rating"), "hiking_popularity": route.get("popularity"),
        "hiking_warnings": route.get("warnings", ""), "hiking_tips": route.get("tips", ""),
        "hiking_start_name": wp.get("name") or "起点",
    }
    item = _attraction_item(poi, start_min)
    gain_text = f"约 {gain} m" if gain is not None else "暂无数据"
    notes = (
        f"轨迹里程约 {route.get('distance_km')} km，累计爬升{gain_text}，参考耗时约 {route.get('duration_hours')} 小时（估算）。"
        f" 全天徒步，请自备午餐/能量补给与足量饮水。到达方式：{route.get('access', '请提前核实交通')}"
    )
    if route.get("tips"):
        notes += f" 提示：{route['tips']}"
    item["notes"] = notes
    return item


def _hiking_transfer(a: dict[str, Any], b: dict[str, Any], mode: str) -> dict[str, Any]:
    """Transfer between lodging and trailhead: city transit estimate nearby, road estimate for far trailheads."""
    straight = haversine_km(_safe_float(a.get("lat")), _safe_float(a.get("lon")), _safe_float(b.get("lat")), _safe_float(b.get("lon")))
    if straight > 20:
        dist = round(straight * 1.3, 2)
        minutes = int(math.ceil(dist / 55.0 * 60)) + 10
        return {
            "mode": "driving", "mode_label": "自驾/包车", "from_title": a.get("title") or a.get("name") or "住宿地",
            "to_title": b.get("title") or b.get("name") or "下一站",
            "from_lat": _safe_float(a.get("lat")), "from_lon": _safe_float(a.get("lon")),
            "to_lat": _safe_float(b.get("lat")), "to_lon": _safe_float(b.get("lon")),
            "distance_km": dist, "duration_min": minutes, "source": "estimate",
            "note": f"徒步起点距住宿地约 {round(straight)} km，按自驾/包车公路出行估算（55 km/h），实际请以导航与当地交通为准",
            "requested_mode": mode, "forced_change": False,
        }
    return _make_leg(a, b, mode)


def compose_hiking_day(
    day: dict[str, Any], route: dict[str, Any], *, stay: dict[str, Any], mode: str = "public_transit",
    pace: str = "moderate", start_min: int | None = None,
) -> dict[str, Any]:
    """Replace the day's attractions with a dedicated hiking day (keeps breakfast/dinner and adds transfers)."""
    existing = copy.deepcopy(day.get("items") or [])
    breakfast = next((i for i in existing if i.get("type") == "meal" and i.get("meal") == "breakfast"), None)
    dinner = next((i for i in existing if i.get("type") == "meal" and i.get("meal") == "dinner"), None)
    stay_loc = {
        "title": stay.get("name") or "住宿地",
        "lat": _safe_float(stay.get("lat"), 0.0), "lon": _safe_float(stay.get("lon"), 0.0),
    }
    begin = start_min if start_min is not None else 7 * 60 + 30
    items: list[dict[str, Any]] = []
    # Breakfast before departure.
    b_start = max(6 * 60, begin - 40)
    if breakfast:
        b = breakfast
        b["time"], b["end_time"], b["duration_min"] = fmt_time(b_start), fmt_time(b_start + 30), 30
        items.append(b)
    else:
        items.append(_meal_item(
            "breakfast", {"name": "酒店周边早餐", "area": stay.get("name", ""), "lat": stay_loc["lat"], "lon": stay_loc["lon"]},
            b_start, 30, 18, (stay_loc["lat"], stay_loc["lon"]),
        ))
    cursor = max(begin, b_start + 30)
    waypoints = route.get("waypoints") or []
    wp = waypoints[0] if waypoints else {}
    trailhead = {
        "title": f"{route['name']} · {wp.get('name') or '起点'}",
        "lat": _safe_float(wp.get("lat"), stay_loc["lat"]), "lon": _safe_float(wp.get("lon"), stay_loc["lon"]),
    }
    leg = _hiking_transfer(stay_loc, trailhead, mode)
    items.append(_leg_item(leg, cursor))
    cursor += int(leg.get("duration_min") or 0) + 10
    hike = build_hiking_item(route, cursor, stay_loc)
    items.append(hike)
    cursor += int(hike["duration_min"]) + 15
    ret = _hiking_transfer(trailhead, stay_loc, mode)
    items.append(_leg_item(ret, cursor))
    cursor += int(ret.get("duration_min") or 0) + 20
    # Dinner after returning (keeps existing dinner selection when present).
    d_start = max(cursor, 17 * 60 + 30)
    if dinner:
        d = dinner
        d["time"], d["end_time"], d["duration_min"] = fmt_time(d_start), fmt_time(d_start + 70), 70
        items.append(d)
    else:
        items.append(_meal_item(
            "dinner", {"name": "返回住宿地附近晚餐", "area": stay.get("name", ""), "avg_cost": 70,
                       "lat": stay_loc["lat"], "lon": stay_loc["lon"]},
            d_start, 70, 70, (stay_loc["lat"], stay_loc["lon"]),
        ))
    day["items"] = items
    day["start_time"] = items[0]["time"]
    day["end_time"] = items[-1]["end_time"]
    day["title"] = f"徒步日 · {route['name']}"
    summary = (
        f"全天徒步：{route['name']}（约 {route.get('distance_km')} km / 参考 {route.get('duration_hours')} 小时，"
        f"难度 {route.get('difficulty_label') or route.get('difficulty')}）。已用徒步路线替换当天原有景点，并重新安排接驳与餐食。"
    )
    if float(leg.get("distance_km") or 0) > 50:
        summary += f" 注意：徒步起点距住宿地约 {round(float(leg.get('duration_min') or 0) / 60, 1)} 小时车程，建议包车/自驾或提前调整住宿到登山口附近。"
    day["summary"] = summary
    return day


def recalculate_plan(plan: dict[str, Any], bundle: dict[str, Any], constraints: dict[str, Any]) -> dict[str, Any]:
    style = plan.get("style") or "classic"
    itinerary = plan.get("itinerary") or {"days": []}
    days = itinerary.get("days", [])
    acc = plan.get("accommodation") or {}
    stay = {
        "name": acc.get("name", "住宿区域"), "avg_price": acc.get("avg_price", 350),
        "lat": acc.get("lat") or bundle["destination"].get("lat"), "lon": acc.get("lon") or bundle["destination"].get("lon"),
    }
    budget = compute_budget(days, style=style, stay=stay, constraints=constraints, dest=bundle["destination"])
    analysis = analyze_plan(days, budget, constraints, style, bundle["destination"])
    plan["budget"] = budget
    plan["analysis"] = analysis
    plan["total_score"] = analysis["total_score"]
    itinerary["transport_mode"] = constraints.get("transport") or itinerary.get("transport_mode") or "public_transit"
    itinerary["pace"] = constraints.get("pace") or itinerary.get("pace") or "moderate"
    plan["itinerary"] = itinerary
    plan["notes"] = _build_notes(days, bundle["destination"], constraints, budget, style)
    return plan


def fuse_itineraries(source_plans: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge selected plans day by day (round-robin, keeping the first plan's dates)."""
    if len(source_plans) < 2:
        raise ValueError("至少选择两个方案进行融合")
    max_days = max(len(p["itinerary"].get("days", [])) for p in source_plans)
    fused_days: list[dict[str, Any]] = []
    for day_index in range(max_days):
        src = source_plans[day_index % len(source_plans)]
        days = src["itinerary"].get("days", [])
        if day_index < len(days):
            day = copy.deepcopy(days[day_index])
        else:
            fallback_days = source_plans[0]["itinerary"].get("days", [])
            if day_index >= len(fallback_days):
                continue
            day = copy.deepcopy(fallback_days[day_index])
        day["day"] = day_index + 1
        clean_title = re.sub(r"\s*·\s*\d+日\s*$", "", str(day.get("title", ""))).strip()
        day["title"] = f"融合 · {clean_title}" if clean_title else f"融合 · 第{day_index + 1}天"
        fused_days.append(day)
    base = source_plans[0]["itinerary"]
    return {
        "days": fused_days, "start_date": base.get("start_date"), "days_count": len(fused_days),
        "transport_mode": base.get("transport_mode", "public_transit"), "pace": base.get("pace", "moderate"),
        "generated_at": date.today().isoformat(), "planner": "fusion", "ai_enhanced": False,
    }


def choose_cheapest_stay(bundle: dict[str, Any], current: dict[str, Any] | None = None) -> dict[str, Any] | None:
    stays = bundle.get("stay_areas") or []
    if not stays:
        return None
    cheapest = min(stays, key=lambda s: _safe_float(s.get("avg_price"), 9999))
    if current and _safe_float(current.get("avg_price"), 0) <= _safe_float(cheapest.get("avg_price"), 0):
        return None
    return copy.deepcopy(cheapest)


def find_poi(bundle: dict[str, Any], name: str, poi_id: int | None = None) -> dict[str, Any] | None:
    for p in bundle.get("pois", []):
        if poi_id is not None and p.get("id") == poi_id:
            return p
        if name and (p.get("name") == name or name in p.get("name", "") or p.get("name", "") in name):
            return p
    return None


def select_daytime_poi_for_add(poi: dict[str, Any], start_min: int = 540) -> dict[str, Any]:
    return _attraction_item(copy.deepcopy(poi), start_min)
