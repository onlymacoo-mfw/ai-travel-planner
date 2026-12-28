"""Conversational travel assistant that both answers and mutates the active plan."""
from __future__ import annotations

import copy
import json
import logging
import re
from datetime import date, timedelta
from typing import Any

from ..db import now_iso
from . import destination_service, hiking_service, llm, planner_engine, trip_service, weather_service
from .maps_service import MODE_LABELS, estimate_leg, haversine_km
from .planner_parser import cn_to_int

logger = logging.getLogger(__name__)


class AssistantError(RuntimeError):
    def __init__(self, message: str, *, code: str = "assistant_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _num_cn(token: str) -> int | None:
    return cn_to_int(token)


def _find_attractions(plan: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    out = []
    for day in plan.get("itinerary", {}).get("days", []):
        for item in day.get("items", []):
            if item.get("type") == "attraction":
                out.append((day, item))
    return out


def _mentioned_days(message: str) -> list[int]:
    days: list[int] = []
    for m in re.finditer(r"第\s*([一二两三四五六七八九十\d]+)\s*天", message):
        n = _num_cn(m.group(1))
        if n and n not in days:
            days.append(n)
    return days


def _match_day_items(plan: dict[str, Any], message: str, verbs: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Find attractions referenced in the message, preferring explicit names after a verb."""
    matches: list[tuple[dict[str, Any], dict[str, Any]]] = []
    all_attr = _find_attractions(plan)
    for day, item in all_attr:
        title = str(item.get("title") or "")
        if not title:
            continue
        if title in message or (len(title) >= 3 and title[:3] in message and any(v in message for v in verbs.split("|"))):
            matches.append((day, item))
    if matches:
        return matches
    m = re.search(rf"(?:{verbs})\s*[「“\"']?([^，。,.!?！？\s]{{2,18}})", message)
    if m:
        cand = m.group(1).strip()
        cand = re.sub(r"(?:这个|那个)?(?:景点|行程|安排)$", "", cand).strip()
        if cand and not re.fullmatch(r"第?[一二两三四五六七八九十\d]+天?", cand):
            for day, item in all_attr:
                title = str(item.get("title") or "")
                if cand in title or title in cand or (len(cand) >= 2 and any(cand[i:i + 2] in title for i in range(len(cand) - 1))):
                    matches.append((day, item))
                    break
    return matches


def _normalize_plan_copy(plan: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(plan)


class AssistantSession:
    def __init__(self, ctx: Any, user: dict[str, Any], trip: dict[str, Any], role: str, plan: dict[str, Any] | None):
        self.ctx = ctx
        self.user = user
        self.trip = trip
        self.role = role
        self.plan = _normalize_plan_copy(plan) if plan else None
        self.constraints = copy.deepcopy(trip.get("constraints") or {})
        self.bundle = destination_service.get_bundle(ctx, trip["destination_id"]) if trip.get("destination_id") else None
        self.changed = False
        self.actions: list[dict[str, Any]] = []
        self.notes: list[str] = []
        self.persisted_detail: dict[str, Any] | None = None
        self.persisted_plan: dict[str, Any] | None = None

    @property
    def can_edit(self) -> bool:
        return self.role in ("owner", "editor")

    def _require_edit(self) -> None:
        if not self.can_edit:
            raise AssistantError("你对该行程只有只读权限，无法修改。请让行程创建者授予“可编辑”权限。", code="forbidden", status=403)
        if not self.plan or not self.bundle:
            raise AssistantError("当前没有可编辑的行程方案。", code="no_plan", status=422)

    def _stay(self) -> dict[str, Any]:
        acc = (self.plan or {}).get("accommodation") or {}
        dest = (self.bundle or {}).get("destination", {})
        return {"name": acc.get("name", "住宿区域"), "lat": acc.get("lat") or dest.get("lat") or 0, "lon": acc.get("lon") or dest.get("lon") or 0}

    def _used_poi_ids(self) -> set[int]:
        used: set[int] = set()
        for _, item in _find_attractions(self.plan or {}):
            if item.get("poi_id") is not None:
                used.add(int(item["poi_id"]))
        return used

    def _day_by_no(self, day_no: int) -> dict[str, Any] | None:
        for day in (self.plan or {}).get("itinerary", {}).get("days", []):
            if int(day.get("day") or 0) == int(day_no):
                return day
        return None

    def _replan_days(self, day_nos: list[int] | None = None, start_min: int | None = None) -> None:
        if not self.plan:
            return
        mode = self.constraints.get("transport") or self.plan["itinerary"].get("transport_mode") or "public_transit"
        pace = self.constraints.get("pace") or self.plan["itinerary"].get("pace") or "moderate"
        stay = self._stay()
        for day in self.plan["itinerary"].get("days", []):
            if day_nos is not None and int(day.get("day") or 0) not in day_nos:
                continue
            planner_engine.replan_day(
                day, stay=stay, style=self.plan.get("style", "classic"), mode=mode, pace=pace,
                dietary=self.constraints.get("dietary", ""), start_min=start_min,
            )
        self.plan["itinerary"]["transport_mode"] = mode
        self.plan["itinerary"]["pace"] = pace

    def persist(self) -> None:
        if not self.changed or not self.plan:
            return
        result = trip_service.update_plan(
            self.ctx, self.trip["id"], self.plan["id"], self.user,
            {"itinerary": self.plan["itinerary"], "accommodation": self.plan.get("accommodation")},
        )
        self.persisted_detail = result["trip"]
        self.persisted_plan = result["plan"]
        self.trip = result["trip"]
        self.plan = _normalize_plan_copy(result["plan"])
        self.constraints = copy.deepcopy(result["trip"].get("constraints") or {})

    def _record(self, action_type: str, description: str, detail: Any = None) -> None:
        self.changed = True
        self.actions.append({"type": action_type, "description": description, "detail": detail})

    # ---------- mutating actions ----------

    def swap_days(self, a: int, b: int) -> str:
        self._require_edit()
        days = self.plan["itinerary"]["days"]  # type: ignore[index]
        ia = next((i for i, d in enumerate(days) if int(d.get("day") or 0) == a), None)
        ib = next((i for i, d in enumerate(days) if int(d.get("day") or 0) == b), None)
        if ia is None or ib is None or a == b:
            return f"未找到第 {a} 天和第 {b} 天的有效行程，无法交换。"
        slots = [(d.get("date"), d.get("weekday")) for d in days]
        content_a, content_b = copy.deepcopy(days[ia]), copy.deepcopy(days[ib])
        days[ia], days[ib] = content_b, content_a
        for idx, d in enumerate(days):
            d["day"] = idx + 1
            d["date"], d["weekday"] = slots[idx]
        # Times stay valid; transport legs stay within their own day. Just recalc budget.
        self._record("swap_days", f"交换第 {a} 天与第 {b} 天的全部行程内容（日期位置保持不变）", {"day_a": a, "day_b": b})
        return f"已将第 {a} 天和第 {b} 天的行程互换（日期保持不变，内容整体对调）。"

    def remove_poi(self, name: str, matched: list[tuple[dict[str, Any], dict[str, Any]]] | None = None) -> str:
        self._require_edit()
        targets = matched or []
        if not targets:
            _, item = next(((d, i) for d, i in _find_attractions(self.plan) if i.get("title") == name), (None, None))
            if item:
                day = next(d for d, i in _find_attractions(self.plan) if i is item)
                targets = [(day, item)]
        if not targets:
            return f"当前方案中没有找到景点“{name}”，未做修改。"
        removed_days = []
        titles = []
        for day, item in targets[:3]:
            if item.get("title") not in [i.get("title") for i in day.get("items", [])]:
                continue
            day["items"] = [i for i in day.get("items", []) if i.get("id") != item.get("id")]
            removed_days.append(int(day.get("day") or 0))
            titles.append(item.get("title", ""))
        if not removed_days:
            return "未做修改。"
        for dno in removed_days:
            self._replan_days([dno])
            day = self._day_by_no(dno)
            if day and not any(i.get("type") == "attraction" for i in day.get("items", [])):
                day["summary"] = (day.get("summary") or "") + "（已移除部分景点，保留自由活动时间）"
        desc = f"移除景点：{'、'.join(titles)}"
        self._record("remove_poi", desc, {"names": titles, "days": removed_days})
        return f"已从方案中移除：{'、'.join(titles)}，并重新计算了当天路线与预算。"

    def add_poi(self, poi: dict[str, Any], day_no: int | None = None, display_name: str | None = None) -> str:
        self._require_edit()
        name = poi.get("name") or display_name or ""
        used = self._used_poi_ids()
        if poi.get("id") in used:
            return f"「{name}」已经在当前行程中了，无需重复添加。"
        days = self.plan["itinerary"]["days"]  # type: ignore[index]
        original = copy.deepcopy(days)

        def load_key(d: dict[str, Any]) -> tuple[int, int]:
            count = sum(1 for i in d.get("items", []) if i.get("type") == "attraction" and i.get("slot") != "evening")
            return count, int(d.get("day") or 0)

        requested = self._day_by_no(day_no) if day_no else None
        if requested is not None:
            candidates = [(int(requested.get("day") or 0), True)] + [(int(d.get("day") or 0), False) for d in sorted(days, key=load_key) if d.get("day") != requested.get("day")]
        else:
            candidates = [(int(d.get("day") or 0), True) for d in sorted(days, key=load_key)]

        placed_day: int | None = None
        for cand_day_no, is_requested in candidates:
            self.plan["itinerary"]["days"] = copy.deepcopy(original)
            day = self._day_by_no(cand_day_no)
            if not day:
                continue
            item = planner_engine.select_daytime_poi_for_add(poi, 600)
            item["slot"] = "evening" if planner_engine._is_evening(poi) else "day"
            day["items"].append(item)
            self._replan_days([cand_day_no])
            check_day = self._day_by_no(cand_day_no)
            scheduled = bool(check_day and any(i.get("type") == "attraction" and i.get("poi_id") == poi.get("id") for i in check_day.get("items", [])))
            if scheduled:
                placed_day = cand_day_no
                break
        if placed_day is None:
            self.plan["itinerary"]["days"] = original
            return f"当前行程每天的时间都已排满，无法在不超时/不过晚的情况下加入「{name}」。请先移除或缩短当天其他景点后再添加。"
        desc = f"在第 {placed_day} 天加入「{name}」并重排路线"
        if day_no and placed_day != day_no:
            desc = f"第 {day_no} 天时间已满，改在第 {placed_day} 天加入「{name}」并重排路线"
        self._record("add_poi", desc, {"poi_id": poi.get("id"), "name": name, "day": placed_day})
        if day_no and placed_day != day_no:
            return f"第 {day_no} 天时间已排满（继续加入会超过合理游览时间），已改为把「{name}」加入第 {placed_day} 天，并重新规划了当天顺序、交通时间与预算。"
        return f"已把「{name}」加入第 {placed_day} 天，并重新规划了当天顺序、交通时间与预算。"

    def add_hiking_route(self, route: dict[str, Any], day_no: int | None = None) -> str:
        self._require_edit()
        if not route.get("waypoints") and route.get("id") is not None:
            try:
                route = hiking_service.get_route(self.ctx, int(route["id"]))
            except (hiking_service.HikingError, TypeError, ValueError):
                pass
        name = route.get("name") or "徒步路线"
        if int(route.get("suggested_days") or 1) > 1:
            dest = self.trip.get("destination_name") or ""
            alt = hiking_service.recommend_routes(
                self.ctx, destination=dest, limit=2, single_day_only=True, exclude_slugs={route.get("slug")}
            )
            alt_text = ""
            if alt:
                alt_text = " 可改选单日路线：" + "；".join(
                    f"{r['name']}（约 {r['distance_km']} km / 参考 {r['duration_hours']} 小时 / 推荐分 {r['rating']}）" for r in alt
                ) + "。"
            return (
                f"「{name}」为多日徒步路线（建议 {route.get('suggested_days')} 天，参考 {route.get('duration_hours')} 小时），"
                "不适合按单日塞进行程；可在「徒步专题」查看完整轨迹。" + alt_text
            )
        original = copy.deepcopy(self.plan["itinerary"]["days"])  # type: ignore[index]
        try:
            res = trip_service.insert_hiking_route_into_plan(self.plan, self.bundle, self.constraints, route, day_no)
        except trip_service.TripError as exc:
            self.plan["itinerary"]["days"] = original  # type: ignore[index]
            return str(exc)
        day_no_used = res["day"]
        replaced_note = ""
        if res.get("replaced"):
            replaced_note = f"，并替换了当天原有景点（{'、'.join(res['replaced'][:3])}）"
        self._record(
            "add_hiking_route",
            f"第 {day_no_used} 天改为「{name}」徒步日（约 {route.get('distance_km')} km / 参考 {route.get('duration_hours')} 小时）",
            {"hiking_route_id": route.get("id"), "name": name, "day": day_no_used, "replaced": res.get("replaced", [])},
        )
        return (
            f"已把第 {day_no_used} 天安排为「{name}」徒步日（约 {route.get('distance_km')} km / 参考 {route.get('duration_hours')} 小时 / "
            f"难度 {route.get('difficulty_label') or route.get('difficulty')}）{replaced_note}；已补上往返接驳与早晚餐，并重新计算预算与评分。"
            "详细轨迹、海拔剖面与离线示意图可在底部“徒步专题”查看，出发前请核实天气与开放信息。"
        )

    def move_poi(self, item: dict[str, Any], source_day: dict[str, Any], target_day_no: int) -> str:
        self._require_edit()
        target = self._day_by_no(target_day_no)
        if not target:
            return f"未找到第 {target_day_no} 天。"
        if target.get("day") == source_day.get("day"):
            return f"「{item.get('title')}」已经在第 {target_day_no} 天了。"
        if any(i.get("poi_id") == item.get("poi_id") and item.get("poi_id") is not None for i in target.get("items", [])):
            return f"第 {target_day_no} 天已经包含「{item.get('title')}」。"
        source_day["items"] = [i for i in source_day.get("items", []) if i.get("id") != item.get("id")]
        moved = copy.deepcopy(item)
        moved["slot"] = "evening" if item.get("slot") == "evening" else "day"
        target["items"].append(moved)
        self._replan_days([int(source_day.get("day") or 0), int(target_day_no)])
        self._record("move_poi", f"将「{item.get('title')}」从第 {source_day.get('day')} 天移到第 {target_day_no} 天", {"name": item.get("title"), "from_day": source_day.get("day"), "to_day": target_day_no})
        return f"已将「{item.get('title')}」从第 {source_day.get('day')} 天移到第 {target_day_no} 天，并重新规划了这两天的路线。"

    def relax_plan(self) -> str:
        self._require_edit()
        self.constraints["pace"] = "relaxed"
        self.plan["itinerary"]["pace"] = "relaxed"  # type: ignore[index]
        removed: list[str] = []
        must = set(self.constraints.get("must_visit", []))
        for day in self.plan["itinerary"]["days"]:  # type: ignore[index]
            day_attrs = [i for i in day.get("items", []) if i.get("type") == "attraction" and i.get("slot") != "evening"]
            while len(day_attrs) > 2:
                removable = [i for i in reversed(day_attrs) if i.get("title") not in must]
                if not removable:
                    break
                victim = removable[0]
                day["items"] = [i for i in day.get("items", []) if i.get("id") != victim.get("id")]
                day_attrs.remove(victim)
                removed.append(victim.get("title", ""))
        self._replan_days()
        desc = "切换为轻松节奏并减少每日景点数量"
        if removed:
            desc += f"（移出：{'、'.join(removed)}）"
        self._record("set_pace", desc, {"pace": "relaxed", "removed": removed})
        reply = "已按“轻松节奏”重新规划：每天白天最多保留 2 个主要景点，留出午餐、休息和自由活动时间"
        if removed:
            reply += f"，并移出了：{'、'.join(removed)}（仍可在每日行程页手动加回）"
        return reply + "。"

    def intense_plan(self) -> str:
        self._require_edit()
        self.constraints["pace"] = "intense"
        self.plan["itinerary"]["pace"] = "intense"  # type: ignore[index]
        # Try to add one nearby unused POI per day, closing days respected.
        added: list[str] = []
        if self.bundle:
            pois = planner_engine._prepare_pois(self.bundle["destination"], self.bundle["pois"])
            used = self._used_poi_ids()
            for day in self.plan["itinerary"]["days"]:  # type: ignore[index]
                day_attrs = [i for i in day.get("items", []) if i.get("type") == "attraction" and i.get("slot") != "evening"]
                if len(day_attrs) >= 4:
                    continue
                try:
                    wd = date.fromisoformat(day.get("date", "")).weekday()
                except ValueError:
                    wd = None
                cands = [p for p in pois if p["id"] not in used and not planner_engine._is_evening(p) and not planner_engine._hard_excluded(p, self.constraints.get("avoid", [])) and not (wd is not None and p.get("closed_weekday") is not None and int(p["closed_weekday"]) == wd)]
                if not cands:
                    continue
                anchor = day_attrs[-1] if day_attrs else self._stay()
                best = min(cands, key=lambda p: haversine_km(planner_engine._safe_float(anchor.get("lat")), planner_engine._safe_float(anchor.get("lon")), p["lat"], p["lon"]) - planner_engine._poi_score(p, self.plan.get("style", "classic"), self.constraints, {}, set()) * 2.0)
                if haversine_km(planner_engine._safe_float(anchor.get("lat")), planner_engine._safe_float(anchor.get("lon")), best["lat"], best["lon"]) > 8:
                    continue
                day["items"].append(planner_engine.select_daytime_poi_for_add(best, 600))
                used.add(best["id"])
                added.append(best["name"])
        self._replan_days()
        desc = "切换为紧凑节奏"
        if added:
            desc += f"并增加：{'、'.join(added)}"
        self._record("set_pace", desc, {"pace": "intense", "added": added})
        return "已切换为紧凑节奏并重排时间" + (f"，新增了：{'、'.join(added)}。" if added else "；没有找到合适的顺路新增景点。")

    def set_transport(self, mode: str) -> str:
        self._require_edit()
        if mode not in planner_parser_modes():
            return "不支持的交通方式。"
        self.constraints["transport"] = mode
        self.plan["itinerary"]["transport_mode"] = mode  # type: ignore[index]
        self._replan_days()
        label = MODE_LABELS.get(mode, mode)
        self._record("set_transport", f"交通方式切换为「{label}」并重排全部交通接驳", {"mode": mode})
        return f"已将全程交通方式切换为「{label}」，并重新计算了每天的接驳方式、在途时间与市内交通预算。"

    def set_start_time(self, day_nos: list[int], new_start_min: int) -> str:
        self._require_edit()
        targets = day_nos or [int(d.get("day") or 0) for d in self.plan["itinerary"]["days"]]  # type: ignore[index]
        valid = [n for n in targets if self._day_by_no(n)]
        if not valid:
            return "未找到对应天数，未做修改。"
        self._replan_days(valid, new_start_min)
        hhmm = planner_engine.fmt_time(new_start_min)
        self._record("set_start_time", f"将第 {'、'.join(map(str, valid))} 天的出发时间调整为 {hhmm} 并重排时间线", {"days": valid, "start_time": hhmm})
        return f"已将第 {'、'.join(map(str, valid))} 天的开始游览时间调整为 {hhmm}，并顺延了当天各站时间。"

    def reduce_budget(self) -> str:
        self._require_edit()
        changes: list[str] = []
        if not self.bundle:
            return "目的地数据缺失，无法优化预算。"
        # 1) cheaper stay area
        cheaper = planner_engine.choose_cheapest_stay(self.bundle, self.plan.get("accommodation") or {})
        if cheaper:
            old_name = (self.plan.get("accommodation") or {}).get("name", "原住宿片区")
            acc = self.plan.setdefault("accommodation", {})
            acc.update({
                "stay_area_id": cheaper.get("id"), "name": cheaper.get("name"), "reason": cheaper.get("reason"),
                "avg_price": cheaper.get("avg_price"), "price_level": cheaper.get("price_level"),
                "lat": cheaper.get("lat"), "lon": cheaper.get("lon"),
            })
            changes.append(f"住宿片区由「{old_name}」改为更实惠的「{cheaper.get('name')}」（参考均价 ¥{float(cheaper.get('avg_price') or 0):.0f}/间/晚）")
        # 2) cheaper meals where possible
        foods = self.bundle.get("foods") or []
        style = self.plan.get("style", "classic")
        meal_changes = 0
        for day in self.plan["itinerary"]["days"]:  # type: ignore[index]
            used_titles = {i.get("title") for i in day.get("items", []) if i.get("type") == "meal"}
            for item in day.get("items", []):
                if item.get("type") != "meal" or item.get("meal") not in ("lunch", "dinner"):
                    continue
                cur_cost = planner_engine._safe_float(item.get("cost"))
                if cur_cost <= 25:
                    continue
                cands = [
                    f for f in foods
                    if planner_engine._safe_float(f.get("avg_cost"), 99) <= max(20.0, cur_cost * 0.72)
                    and f"{f.get('name')}（{f.get('area')}）" not in used_titles and f.get("name") not in used_titles
                ]
                if not cands:
                    continue
                if item.get("meal") == "lunch":
                    cands.sort(key=lambda f: (0 if any(k in str(f.get("kind")) for k in ("本地小吃", "面馆", "市井")) else 1, planner_engine._safe_float(f.get("avg_cost"), 50)))
                else:
                    cands.sort(key=lambda f: (0 if any(k in str(f.get("kind")) for k in ("美食街", "本地小吃", "市井")) else 1, planner_engine._safe_float(f.get("avg_cost"), 50)))
                new_food = cands[0]
                new_cost = planner_engine._safe_float(new_food.get("avg_cost"), cur_cost)
                old_title = item.get("title", "")
                area = new_food.get("area") or ""
                item["title"] = f"{new_food.get('name')}（{area}）" if area and area not in str(new_food.get("name")) else new_food.get("name")
                item["cost"] = round(new_cost, 2)
                item["food_id"] = new_food.get("id")
                item["area"] = area
                if planner_engine._has_coords(new_food):
                    item["lat"], item["lon"] = planner_engine._safe_float(new_food["lat"]), planner_engine._safe_float(new_food["lon"])
                item["note"] = (item.get("note") or "") + "（预算优化：已替换为更经济的本地选择）"
                used_titles.add(item["title"])
                meal_changes += 1
                if meal_changes <= 3:
                    changes.append(f"第{day.get('day')}天{item.get('label', '用餐')}由「{old_title}」改为更实惠的「{item['title']}」（¥{cur_cost:.0f} → ¥{new_cost:.0f}/人）")
        # 3) replace up to one expensive paid attraction per day with an unused cheaper sight.
        if self.bundle:
            pois = planner_engine._prepare_pois(self.bundle["destination"], self.bundle["pois"])
            used_ids = self._used_poi_ids()
            used_names = {i.get("title") for _, i in _find_attractions(self.plan)}
            replaced_days: list[int] = []
            for day in self.plan["itinerary"]["days"]:  # type: ignore[index]
                paid = sorted(
                    [i for i in day.get("items", []) if i.get("type") == "attraction" and i.get("slot") != "evening" and planner_engine._safe_float(i.get("cost")) > 0],
                    key=lambda i: planner_engine._safe_float(i.get("cost")), reverse=True,
                )
                if not paid:
                    continue
                victim = paid[0]
                cur_cost = planner_engine._safe_float(victim.get("cost"))
                try:
                    wd = date.fromisoformat(day.get("date", "")).weekday()
                except ValueError:
                    wd = None
                cands = [
                    p for p in pois if p["id"] not in used_ids and p["id"] is not None
                    and planner_engine._safe_float(p.get("ticket_cost")) < cur_cost
                    and not planner_engine._is_evening(p) and not planner_engine._hard_excluded(p, self.constraints.get("avoid", []))
                    and not (wd is not None and p.get("closed_weekday") is not None and int(p["closed_weekday"]) == wd)
                    and int(p.get("recommended_minutes") or 120) <= 170
                ]
                if not cands:
                    continue
                indoor_side = victim.get("indoor")
                cands.sort(key=lambda p: (0 if bool(p.get("indoor")) == bool(indoor_side) else 1, planner_engine._safe_float(p.get("ticket_cost")), -planner_engine._poi_score(p, style, self.constraints, {}, set())))
                new_p = cands[0]
                if new_p["name"] in used_names:
                    continue
                new_item = planner_engine.select_daytime_poi_for_add(new_p, 600)
                idx = next((k for k, i in enumerate(day["items"]) if i.get("id") == victim.get("id")), None)
                if idx is None:
                    continue
                new_item["slot"] = "day"
                day["items"][idx] = new_item
                used_ids.add(new_p["id"])
                used_names.add(new_p["name"])
                replaced_days.append(int(day.get("day") or 0))
                changes.append(f"第{day.get('day')}天景点「{victim.get('title')}」（门票约 ¥{cur_cost:.0f}）替换为更省钱的「{new_p['name']}」（门票约 ¥{planner_engine._safe_float(new_p.get('ticket_cost')):.0f}）")
            if replaced_days:
                self._replan_days(replaced_days)
        if not changes:
            return "当前方案已经比较精简，没有找到合适的降本替换项。你可以在预算管理页手动调整住宿标准，或减少付费景点/餐饮预算。"
        self._replan_days() if not any("替换为更省钱" in c for c in changes) else None
        self._record("reduce_budget", "；".join(changes), {"changes": changes})
        return "已执行降本调整：" + "；".join(changes) + "。已重新计算总预算，详见预算管理页。"

    async def forecast_days(self) -> tuple[list[dict[str, Any]], str]:
        if not self.bundle:
            return [], "缺少目的地信息"
        dest = self.bundle["destination"]
        try:
            fc = await weather_service.get_forecast(
                self.ctx, city=dest["name"], lat=dest.get("lat"), lon=dest.get("lon"),
                start_date=self.constraints.get("start_date"), days=int(self.constraints.get("days") or 3),
                best_season=dest.get("best_season", ""),
            )
            if fc.get("days"):
                return fc["days"], fc.get("source", "天气服务")
        except (weather_service.WeatherError, Exception) as exc:
            logger.warning("Assistant weather fetch failed: %s", exc)
        # Fallback to weather attached when the plan was generated.
        days = []
        for day in (self.plan or {}).get("itinerary", {}).get("days", []):
            w = day.get("weather")
            if isinstance(w, dict) and w.get("weather"):
                days.append({
                    "date": day.get("date"), "weather": w.get("weather"), "alerts": w.get("alerts", []),
                    "temp_max": w.get("temp_max"), "temp_min": w.get("temp_min"), "advice": w.get("advice", ""),
                })
        return days, "行程生成时缓存的天气"

    async def weather_adjust(self, day_nos: list[int] | None = None, condition_hint: str = "") -> str:
        self._require_edit()
        if not self.bundle:
            return "缺少目的地数据，无法查找室内备选。"
        forecast_days, source_label = await self.forecast_days()
        by_date = {d.get("date"): d for d in forecast_days if d.get("date")}
        today = date.today()
        targets: list[int] = []
        notes: list[str] = []

        if day_nos:
            targets = [n for n in day_nos if self._day_by_no(n)]
        else:
            # "明天/今天/后天" maps to an absolute date, then to a trip day if within range.
            for kw, offset in (("后天", 2), ("明天", 1), ("今天", 0)):
                if kw in condition_hint:
                    target_date = (today + timedelta(days=offset)).isoformat()
                    for day in self.plan["itinerary"]["days"]:  # type: ignore[index]
                        if day.get("date") == target_date:
                            targets.append(int(day.get("day") or 0))
                    if not targets:
                        return f"{kw}（{target_date}）不在本次行程日期（{self.constraints.get('start_date')} 起 {self.constraints.get('days')} 天）内，因此未修改行程。"
                    break
            if not targets:
                alert_types = set()
                if any(k in condition_hint for k in ("下雨", "雨天", "降雨", "暴雨")):
                    alert_types.add("rain")
                if any(k in condition_hint for k in ("高温", "太热", "热")):
                    alert_types.add("heat")
                if any(k in condition_hint for k in ("太冷", "低温", "寒潮")):
                    alert_types.add("cold")
                if any(k in condition_hint for k in ("大风", "台风")):
                    alert_types.update({"wind", "rain"})
                for day in self.plan["itinerary"]["days"]:  # type: ignore[index]
                    w = by_date.get(day.get("date"))
                    if not w:
                        continue
                    alerts = w.get("alerts") or []
                    if alert_types:
                        if any(a.get("type") in alert_types for a in alerts):
                            targets.append(int(day.get("day") or 0))
                    elif alerts:
                        targets.append(int(day.get("day") or 0))
        if not targets:
            if forecast_days:
                summary = "；".join(f"{d.get('date')} {d.get('weather')}" for d in forecast_days[:4])
                return f"根据{source_label}（{summary}），当前行程日期内没有识别到需要强制调整的降雨/高温/大风天气，因此未改动行程。如你仍想改为室内路线，可以告诉我具体第几天。"
            return "所选日期暂无可用天气预报，无法按天气自动判断。请指定需要调整的天数（例如“把第二天改成室内行程”），或出发前 7 天再试。"

        pois = planner_engine._prepare_pois(self.bundle["destination"], self.bundle["pois"])
        used_ids = self._used_poi_ids()
        replaced_all: list[str] = []
        unfilled: list[str] = []
        affected_days: list[int] = []
        for dno in targets:
            day = self._day_by_no(dno)
            if not day:
                continue
            w = by_date.get(day.get("date")) or {}
            used_names = {i.get("title") for _, i in _find_attractions(self.plan)}
            try:
                wd = date.fromisoformat(day.get("date", "")).weekday()
            except ValueError:
                wd = None
            outdoor = sorted(
                [i for i in day.get("items", []) if i.get("type") == "attraction" and not i.get("indoor")],
                key=lambda i: int(i.get("duration_min") or 0), reverse=True,
            )
            indoor_cands = [
                p for p in pois if p.get("indoor") and p["id"] not in used_ids and p["name"] not in used_names
                and not planner_engine._hard_excluded(p, self.constraints.get("avoid", []))
                and not (wd is not None and p.get("closed_weekday") is not None and int(p["closed_weekday"]) == wd)
            ]
            day_attr = [i for i in day.get("items", []) if i.get("type") == "attraction"]
            ref_lat = sum(planner_engine._safe_float(i.get("lat")) for i in day_attr) / len(day_attr) if day_attr else planner_engine._safe_float(self._stay().get("lat"))
            ref_lon = sum(planner_engine._safe_float(i.get("lon")) for i in day_attr) / len(day_attr) if day_attr else planner_engine._safe_float(self._stay().get("lon"))
            indoor_cands.sort(key=lambda p: (haversine_km(ref_lat, ref_lon, p["lat"], p["lon"]) - planner_engine._poi_score(p, self.plan.get("style", "classic"), self.constraints, {}, set()) * 1.5))
            replaced_here = False
            for victim in outdoor:
                if not indoor_cands:
                    unfilled.append(victim.get("title", ""))
                    victim["notes"] = ((victim.get("notes") or "") + " 雨天提示：室内备选不足，请携带雨具并根据天气酌情取舍。").strip()
                    continue
                cand = indoor_cands.pop(0)
                new_item = planner_engine.select_daytime_poi_for_add(cand, 600)
                new_item["slot"] = victim.get("slot", "day")
                idx = next((k for k, i in enumerate(day["items"]) if i.get("id") == victim.get("id")), None)
                if idx is None:
                    continue
                day["items"][idx] = new_item
                used_ids.add(cand["id"])
                used_names.add(cand["name"])
                replaced_here = True
                replaced_all.append(f"第{dno}天「{victim.get('title')}」→「{cand['name']}」（室内）")
            if replaced_here:
                self._replan_days([dno])
                affected_days.append(dno)
                wdesc = f"{w.get('weather', '天气变化')}"
                self._record("rain_adjust", f"第{dno}天（{wdesc}）户外景点替换为室内备选", {"day": dno, "weather": w.get("weather"), "date": day.get("date")})
        if not affected_days:
            return "没有找到可用的室内替代景点（可能室内场馆已在行程中、闭馆或被偏好排除），未修改行程。" + (" 已保留原户外安排并添加雨天提示。" if unfilled else "")
        msg = f"已根据天气（{source_label}）调整行程：" + "；".join(replaced_all) + "。已重排当天路线与时间。"
        if unfilled:
            msg += f" 由于室内备选不足，{'、'.join(dict.fromkeys(unfilled))} 暂未替换，请携带雨具并酌情取舍。"
        return msg

    async def apply_named_action(self, action: dict[str, Any]) -> str | None:
        """Execute an LLM-proposed action after strict whitelist validation."""
        if not self.can_edit:
            return None
        atype = action.get("type")
        try:
            if atype == "swap_days":
                return self.swap_days(int(action.get("day_a")), int(action.get("day_b")))
            if atype == "remove_poi":
                name = str(action.get("name", ""))
                matches = _match_day_items(self.plan, name, "不去|删除|去掉|取消|移除|删掉")
                return self.remove_poi(name, matches)
            if atype == "add_poi":
                if not self.bundle:
                    return None
                poi = planner_engine.find_poi(self.bundle, str(action.get("name", "")))
                if not poi:
                    return None
                day = action.get("day")
                return self.add_poi(poi, int(day) if day else None)
            if atype == "move_poi":
                name = str(action.get("name", ""))
                target = int(action.get("day"))
                matches = _match_day_items(self.plan, name, "把|将|移到|调到|换到|改到|挪到")
                if not matches:
                    return None
                day, item = matches[0]
                return self.move_poi(item, day, target)
            if atype == "set_transport":
                return self.set_transport(str(action.get("mode", "")))
            if atype == "set_pace":
                pace = action.get("pace")
                if pace == "relaxed":
                    return self.relax_plan()
                if pace == "intense":
                    return self.intense_plan()
                if pace == "moderate":
                    self.constraints["pace"] = "moderate"
                    self.plan["itinerary"]["pace"] = "moderate"  # type: ignore[index]
                    self._replan_days()
                    self._record("set_pace", "切换为适中节奏", {"pace": "moderate"})
                    return "已切换为适中节奏并重排时间。"
                return None
            if atype == "reduce_budget":
                return self.reduce_budget()
            if atype == "rain_adjust":
                days = [int(x) for x in action.get("days", []) if str(x).isdigit()] if isinstance(action.get("days"), list) else None
                return await self.weather_adjust(days or None)
            if atype == "set_start_time":
                st = str(action.get("start_time", ""))
                if not re.match(r"^\d{1,2}:\d{2}$", st):
                    return None
                days = [int(x) for x in action.get("days", []) if str(x).isdigit()] if isinstance(action.get("days"), list) else []
                return self.set_start_time(days, planner_engine.to_min(st))
            if atype == "add_hiking_route":
                name = str(action.get("name", ""))
                route = hiking_service.find_route_by_name(self.ctx, name)
                if not route:
                    return None
                day = action.get("day")
                return self.add_hiking_route(route, int(day) if day else None)
        except (AssistantError, ValueError, TypeError) as exc:
            logger.warning("LLM action %s failed: %s", atype, exc)
            return None
        return None


def planner_parser_modes() -> set[str]:
    from .planner_parser import ALLOWED_TRANSPORTS
    return set(ALLOWED_TRANSPORTS)


def _kb_answer_foods(session: AssistantSession, message: str) -> str | None:
    if not re.search(r"餐馆|餐厅|好吃的|吃什么|美食|小吃|老字号|本地人.*吃|当地人.*吃|去哪吃", message):
        return None
    dest_name = session.trip.get("destination_name") or "目的地"
    foods = (session.bundle or {}).get("foods") or []
    if not foods:
        return f"当前“{dest_name}”的餐饮数据不足，无法给出本地餐馆建议。请先在目的地研究页执行实时研究，或补充知识库。"
    prefer_local = bool(re.search(r"当地人|本地人|经常吃|本地.*吃", message))
    style_pref = (session.plan or {}).get("style", "local")

    def score(f: dict[str, Any]) -> float:
        s = 0.0
        kind = str(f.get("kind", ""))
        if prefer_local or style_pref == "local":
            if any(k in kind for k in ("本地", "市井", "美食街", "小吃", "面馆")):
                s += 3
            if "老字号" in kind:
                s += 1.5
        else:
            if "老字号" in kind:
                s += 2.5
        if str(f.get("credibility", "")).startswith("高"):
            s += 0.5
        return s + planner_engine._safe_float(f.get("avg_cost"), 50) / 500.0

    ranked = sorted(foods, key=score, reverse=True)[:5]
    lines = [f"根据本地知识库与可信度整理，{dest_name}值得考虑的餐饮（优先本地日常与老字号，而非纯网红店）："]
    for idx, f in enumerate(ranked, 1):
        lines.append(f"{idx}. **{f.get('name')}**（{f.get('kind', '餐饮')}，{f.get('area', '')}，{f.get('price_range', '价格以现场为准')}）：{f.get('description', '')}")
    lines.append("提示：口味与营业时间可能变化，出发前请用地图确认营业状态；热门老字号建议错峰。以上建议不会自动改动行程，如需加入可告诉我“把某店加到第X天”。")
    return "\n".join(lines)


def _kb_answer_distance(session: AssistantSession, message: str) -> str | None:
    if not re.search(r"远不远|多远|距离|离.*(?:近|远|多久)|到.*(?:多久|怎么走)", message):
        return None
    if not session.bundle:
        return None
    poi_names: list[tuple[str, dict[str, Any]]] = [(p["name"], p) for p in session.bundle.get("pois", []) if p.get("lat") is not None]
    stay = session._stay()
    mentioned: list[tuple[str, dict[str, Any]]] = []
    # Prefer the full POI title; fall back to the short name before "（…）" (e.g. "灵隐寺").
    candidates: list[tuple[str, str, dict[str, Any]]] = []
    for name, p in poi_names:
        candidates.append((name, name, p))
        short = re.split(r"[（(]", name)[0].strip()
        if short and short != name and len(short) >= 2:
            candidates.append((short, name, p))
    for token, full_name, p in sorted(candidates, key=lambda x: len(x[0]), reverse=True):
        if token in message and not any(full_name in m[0] or m[0] in full_name for m in mentioned) and not any(token in m[0] for m in mentioned):
            mentioned.append((full_name, p))
    if not mentioned and "这个景点" in message:
        attrs = _find_attractions(session.plan or {})
        if attrs:
            _, item = attrs[0]
            mentioned.append((item.get("title", "当前景点"), {"name": item.get("title"), "lat": item.get("lat"), "lon": item.get("lon")}))
            message_for_match = message
        else:
            message_for_match = message
    else:
        message_for_match = message
    if re.search(r"酒店|住宿|住的地方|住处", message_for_match):
        mentioned.append(("住宿区域", {"name": stay.get("name"), "lat": stay.get("lat"), "lon": stay.get("lon")}))
    if len(mentioned) < 2:
        return None
    a_name, a = mentioned[0]
    b_name, b = mentioned[1]
    straight = haversine_km(planner_engine._safe_float(a.get("lat")), planner_engine._safe_float(a.get("lon")), planner_engine._safe_float(b.get("lat")), planner_engine._safe_float(b.get("lon")))
    mode = session.constraints.get("transport") or "public_transit"
    leg = estimate_leg(mode, {"lat": a["lat"], "lon": a["lon"]}, {"lat": b["lat"], "lon": b["lon"]})
    walk = estimate_leg("walking", {"lat": a["lat"], "lon": a["lon"]}, {"lat": b["lat"], "lon": b["lon"]})
    return (
        f"「{a_name}」到「{b_name}」直线约 {straight:.1f} 公里；按当前选择的“{MODE_LABELS.get(mode, mode)}”估算约 {leg['distance_km']:.1f} 公里、{leg['duration_min']} 分钟"
        f"（步行约 {walk['duration_min']} 分钟）。这是按直线距离与道路系数估算，实际导航请以地图 App 为准。"
    )


def _kb_answer_plan(session: AssistantSession, message: str) -> str | None:
    if not session.plan:
        return None
    m = re.search(r"第\s*([一二两三四五六七八九十\d]+)\s*天.*(?:安排|行程|去哪|怎么玩|玩什么|怎么样|计划)", message)
    if m:
        n = _num_cn(m.group(1))
        day = session._day_by_no(n or 0)
        if not day:
            return f"当前方案没有第 {n} 天。"
        attrs = [f"{i.get('time')} {i.get('title')}（约 {i.get('duration_min')} 分钟）" for i in day.get("items", []) if i.get("type") == "attraction"]
        meals = [f"{i.get('label', '用餐')}：{i.get('title')}" for i in day.get("items", []) if i.get("type") == "meal"]
        w = day.get("weather")
        wtext = f" 天气：{w.get('weather')}（{w.get('temp_min')}~{w.get('temp_max')}℃）。" if isinstance(w, dict) and w.get("weather") else ""
        return f"第 {day.get('day')} 天（{day.get('date')} {day.get('weekday')}）{day.get('title')}：{day.get('summary', '')}{wtext}\n景点：{'；'.join(attrs) or '无固定景点'}。\n餐饮：{'；'.join(meals)}。\n结束时间约 {day.get('end_time')}。"
    if re.search(r"预算.*(?:多少|超|够|剩)|花了多少|人均多少|总计多少", message):
        b = session.plan.get("budget") or {}
        pp = planner_engine._safe_float(b.get("estimated_per_person"))
        total = planner_engine._safe_float(b.get("estimated_total"))
        status = "在预算内" if b.get("within_budget") is True else f"超出预算约 ¥{planner_engine._safe_float(b.get('over_budget_amount')):.0f}" if b.get("within_budget") is False else "未设置预算上限"
        return f"方案「{session.plan.get('name')}」预计人均 ¥{pp:.0f}，{b.get('travelers_count', 1)} 人总计约 ¥{total:.0f}（{status}）。其中住宿 ¥{planner_engine._safe_float((b.get('total') or {}).get('accommodation')):.0f}、餐饮 ¥{planner_engine._safe_float((b.get('total') or {}).get('food')):.0f}、门票 ¥{planner_engine._safe_float((b.get('total') or {}).get('tickets')):.0f}。"
    return None


def _kb_answer_weather(session: AssistantSession, message: str) -> str | None:
    if not re.search(r"天气|下雨|下雪|温度|穿什么|冷不冷|热不热", message):
        return None
    return None  # handled in async flow so forecast can be awaited


_MOD_ACTION_RE = re.compile(
    r"交换|调换|互换|对调|删|去掉|移除|添加|新增|增加|换|改|调整|重排|重新规划|规划|降低|减少|压缩|省钱|便宜|替换|轻松|少走|不要走|下雨|雨天|推迟|提前|晚点|早点|出发|开始时间"
    r"|少一点|多一些|多一点|太赶|太累|舒缓|放松|安排|优化|不想|别去|太贵|预算|超支|控制|删掉|换掉"
)
_QUESTION_RE = re.compile(r"[?？]|吗|呢|几|多少|什么|哪|怎么|如何|为什么|是否|能不能|可不可以|介绍|推荐|说说|讲讲")


def _is_answer_only_question(message: str) -> bool:
    """Small local models often answer direct questions in plain text instead of the requested JSON."""
    return bool(_QUESTION_RE.search(message)) and not bool(_MOD_ACTION_RE.search(message))


async def _classify_with_llm(session: AssistantSession, message: str, history: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not llm.resolve_models(session.ctx, "assistant"):
        return None
    context = {
        "trip": {
            "id": session.trip["id"], "title": session.trip["title"], "destination": session.trip.get("destination_name"),
            "start_date": session.trip.get("start_date"), "days": session.trip.get("days"),
            "constraints": {k: v for k, v in session.constraints.items() if k not in ("raw_prompt",)},
        },
        "active_plan": {
            "id": session.plan.get("id"), "name": session.plan.get("name"), "code": session.plan.get("code"),
            "estimated_per_person": (session.plan.get("budget") or {}).get("estimated_per_person"),
            "budget_within": (session.plan.get("budget") or {}).get("within_budget"),
            "days": [
                {"day": d.get("day"), "date": d.get("date"), "title": d.get("title"), "weather": d.get("weather"),
                 "items": [{"time": i.get("time"), "end_time": i.get("end_time"), "type": i.get("type"), "title": i.get("title"), "cost": i.get("cost")} for i in d.get("items", [])]}
                for d in (session.plan or {}).get("itinerary", {}).get("days", [])
            ],
        } if session.plan else None,
        "destination_facts": {
            "name": (session.bundle or {}).get("destination", {}).get("name"),
            "tips": (session.bundle or {}).get("destination", {}).get("tips"),
            "transport_overview": (session.bundle or {}).get("destination", {}).get("transport_overview"),
            "foods": [f"{f.get('name')}（{f.get('kind')}，{f.get('area')}，{f.get('price_range')}）" for f in (session.bundle or {}).get("foods", [])[:8]],
        } if session.bundle else None,
        "can_edit": session.can_edit,
    }
    system = """你是 AI 旅行助手。你可以基于给定上下文回答问题，并在需要时通过白名单动作真正修改当前行程。
只能依据给定上下文回答，不要编造价格、时间、营业信息；不确定时说明不确定。
如果用户要求修改行程，必须在 actions 中给出动作，不能只在 reply 中声称已修改。可用动作（仅这些）：
- {"type":"swap_days","day_a":2,"day_b":3}
- {"type":"remove_poi","name":"景点名"}
- {"type":"add_poi","name":"知识库中存在的景点名","day":2}
- {"type":"move_poi","name":"景点名","day":3}
- {"type":"set_transport","mode":"public_transit|walking|driving|rideshare|bicycle|mixed"}
- {"type":"set_pace","pace":"relaxed|moderate|intense"}
- {"type":"reduce_budget"}
- {"type":"rain_adjust","days":[2]}
- {"type":"set_start_time","days":[2],"start_time":"09:30"}
- {"type":"add_hiking_route","name":"内置徒步路线名（如 徽杭古道）","day":2}
- {"type":"answer_only"}
如果 can_edit=false，不要给修改类动作，只回答。
只输出 JSON：{"reply":"给用户的中文回复","actions":[...]}"""
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": "当前上下文（JSON）：\n" + json.dumps(context, ensure_ascii=False)},
    ]
    for msg in history[-6:]:
        messages.append({"role": "user" if msg.get("role") == "user" else "assistant", "content": str(msg.get("content", ""))[:800]})
    messages.append({"role": "user", "content": message})
    try:
        result = await llm.chat_with_fallback(session.ctx, "assistant", messages, temperature=0.2, max_tokens=1000)
        model_label = f"{result['model_name']} ({result['upstream_model']})"
        try:
            data = llm.extract_json(result["content"])
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("reply"), str):
            return {"reply": data["reply"], "actions": data.get("actions") if isinstance(data.get("actions"), list) else [], "model": model_label}
        plain = str(result.get("content") or "").strip()
        if plain and _is_answer_only_question(message):
            # Plain-text answer to a pure question: no actions are applied, so nothing is claimed to be modified.
            return {"reply": plain[:2000], "actions": [], "model": model_label}
        logger.warning("LLM assistant reply was not valid JSON and message is not answer-only; using built-in help reply")
        return None
    except (llm.ModelError, ValueError) as exc:
        logger.warning("LLM assistant fallback failed: %s", exc)
        return None


_HIKING_KW_RE = re.compile(r"徒步|爬山|登山|山野|古道|穿越|hiking|trail", re.I)
_HIKING_ADD_RE = re.compile(r"加上|加入|加到|加进|加个|加一个|放到|放进|插入|排进|排到|安排进|安排到|换成|改为|改成")
_HIKING_REMOVE_RE = re.compile(r"不去|删除|删掉|去掉|取消|移除|不要安排|别去")
_HIKING_WILD_RE = re.compile(r"野道|野路|野线|未开发")


def _hiking_route_line(route: dict[str, Any], idx: int) -> str:
    gain = f"累计爬升约 {route['elevation_gain_m']} m" if route.get("elevation_gain_m") is not None else "爬升暂无数据"
    days = int(route.get("suggested_days") or 1)
    day_text = "单日可安排" if days <= 1 else f"建议 {days} 天"
    return (
        f"{idx}. {route['name']}（{route.get('province', '')} · {route.get('city', '')}）— 约 {route['distance_km']} km，"
        f"{gain}，参考 {route['duration_hours']} 小时，难度{route.get('difficulty_label') or route.get('difficulty')}，"
        f"{day_text}，推荐分 {route['rating']}（热度 {route['popularity']}）。\n"
        f"   亮点：{route.get('highlights', '')}\n"
        f"   适宜季节：{route.get('best_season', '')}；注意：{route.get('warnings', '')[:90]}"
    )


def hiking_recommendation_text(
    ctx: Any, *, destination: str = "", message: str = "", limit: int = 3, single_day_only: bool = True, intro: str | None = None
) -> str:
    routes = hiking_service.recommend_routes(ctx, destination=destination, limit=limit, single_day_only=single_day_only)
    if not routes and single_day_only:
        routes = hiking_service.recommend_routes(ctx, destination=destination, limit=limit, single_day_only=False)
    if not routes:
        return "内置徒步专题暂时没有可用路线数据。"
    where = f"靠近本次目的地「{destination}」与全国口碑" if destination else "全国口碑与推荐分"
    lines = [intro or f"我从内置徒步专题里按「{where}」筛选了 {len(routes)} 条路线（评分/热度为内置编辑推荐分，非平台实时榜单）："]
    for i, r in enumerate(routes, 1):
        lines.append(_hiking_route_line(r, i))
    if _HIKING_WILD_RE.search(message or ""):
        lines.append("说明：没有经过核实的“野道/野路”我不会编造或推荐；以上均为公开轨迹整理的路线，请勿擅自进入未开放区域或自然保护区核心区。")
    single = [r for r in routes if int(r.get("suggested_days") or 1) <= 1]
    if single:
        lines.append(
            f"想安排进当前行程，直接说“把{single[0]['name']}加到第2天”（会替换当天原有景点并补上往返接驳与餐食）；"
            "完整轨迹、海拔剖面和离线示意图可在左侧「徒步专题」查看。"
        )
    lines.append("路线数据来自 OpenStreetMap（ODbL），里程/爬升/耗时为估算，出发前请核实天气、交通、开放与管控信息。")
    return "\n".join(lines)


def _handle_hiking_intent(session: AssistantSession, message: str, days_mentioned: list[int]) -> str | None:
    matched = hiking_service.match_routes_in_text(session.ctx, message)
    if not _HIKING_KW_RE.search(message) and not matched:
        return None
    if not session.plan:
        return hiking_recommendation_text(session.ctx, message=message, limit=4, single_day_only=False)
    dest = session.trip.get("destination_name") or ""
    remove_intent = bool(_HIKING_REMOVE_RE.search(message))
    add_intent = bool(_HIKING_ADD_RE.search(message)) or bool(days_mentioned)
    if remove_intent:
        targets = []
        if matched:
            route_id = matched[0].get("id")
            targets = [(d, i) for d, i in _find_attractions(session.plan) if i.get("kind") == "hiking" and i.get("hiking_route_id") == route_id]
        else:
            targets = [(d, i) for d, i in _find_attractions(session.plan) if i.get("kind") == "hiking"]
        if not targets:
            return "当前方案中没有找到对应的徒步行程，未做修改。"
        if not session.can_edit:
            return "你对该行程只有只读权限，无法移除徒步行程。"
        day, item = targets[0]
        return session.remove_poi(item.get("title", ""), [(day, item)])
    if matched:
        route = matched[0]
        if int(route.get("suggested_days") or 1) > 1 and add_intent:
            single = [r for r in matched if int(r.get("suggested_days") or 1) <= 1]
            if single:
                route = single[0]
        if add_intent:
            if not session.can_edit:
                return "你对该行程只有只读权限，无法插入徒步行程。"
            day_no = days_mentioned[0] if days_mentioned else None
            return session.add_hiking_route(route, day_no)
        detail = hiking_service.find_route_by_name(session.ctx, route["name"]) or route
        lines = [_hiking_route_line(detail, 1)]
        if detail.get("description"):
            lines.append(f"说明：{detail['description']}")
        if detail.get("access"):
            lines.append(f"到达：{detail['access']}")
        if detail.get("tips"):
            lines.append(f"提示：{detail['tips']}")
        lines.append("数据来源：OpenStreetMap（ODbL 1.0）；里程/爬升/耗时为估算，评分与热度为内置编辑推荐分，出发前请核实天气与开放信息。")
        if int(detail.get("suggested_days") or 1) <= 1 and session.can_edit:
            lines.append(f"需要的话可以说“把{detail['name']}加到第2天”。")
        return "\n".join(lines)
    if _HIKING_WILD_RE.search(message):
        return (
            "没有经过核实的“野道/野路”我不会编造或推荐。下面给你几条公开轨迹整理、口碑较好的徒步路线"
            "（可在左侧「徒步专题」查看完整轨迹与离线示意图，出发前请核实当地开放与管控信息）：\n"
            + hiking_recommendation_text(session.ctx, destination=dest, message=message, limit=3, single_day_only=True, intro="")
        )
    return hiking_recommendation_text(session.ctx, destination=dest, message=message, limit=3, single_day_only=True)


async def chat(ctx: Any, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    message = str(payload.get("message") or "").strip()
    if not message:
        raise AssistantError("请输入消息内容", code="validation_error", status=422)
    if len(message) > 1500:
        raise AssistantError("消息过长，请控制在 1500 字以内", code="validation_error", status=422)
    trip_id = payload.get("trip_id")
    history_rows: list[dict[str, Any]] = []
    trip = None
    role = "owner"
    plan = None
    if trip_id not in (None, "", 0, "0"):
        try:
            trip_id = int(trip_id)
        except (TypeError, ValueError):
            raise AssistantError("trip_id 无效", code="validation_error", status=422)
        detail = trip_service.get_trip_detail(ctx, trip_id, user)
        trip = detail
        role = detail["access_role"]
        plans = detail.get("plans", [])
        requested_plan_id = payload.get("plan_id")
        if requested_plan_id:
            plan = next((p for p in plans if p["id"] == requested_plan_id), None)
        if plan is None and detail.get("selected_plan_id"):
            plan = next((p for p in plans if p["id"] == detail["selected_plan_id"]), None)
        if plan is None and plans:
            plan = plans[0]
        history_rows = list_history(ctx, user["id"], trip_id=trip_id, limit=8)
    else:
        trip_id = None
        history_rows = list_history(ctx, user["id"], trip_id=None, limit=8, standalone_only=True)

    session = AssistantSession(ctx, user, trip, role, plan) if trip else None
    reply = ""
    model_used: str | None = None

    # ----- deterministic, auditable intents first -----
    if session:
        can_edit = session.can_edit and session.plan is not None
        days_mentioned = _mentioned_days(message)
        handled = False

        try:
            # 0) Hiking routes: recommend from built-in trail data or insert a dedicated hiking day.
            if _HIKING_KW_RE.search(message) or hiking_service.match_routes_in_text(ctx, message):
                hiking_reply = _handle_hiking_intent(session, message, days_mentioned)
                if hiking_reply:
                    reply = hiking_reply
                    handled = True
            if can_edit and not handled:
                # 1) Swap days
                m_swap = re.search(r"第\s*([一二两三四五六七八九十\d]+)\s*天.*?(?:和|与|跟|同).*?第\s*([一二两三四五六七八九十\d]+)\s*天.*?(?:交换|调换|互换|对调|换一下|换换)", message)
                if m_swap and re.search(r"交换|调换|互换|对调", message):
                    a, b = _num_cn(m_swap.group(1)), _num_cn(m_swap.group(2))
                    if a and b:
                        reply = session.swap_days(a, b); handled = True

                # 2) Move a POI to another day
                if not handled:
                    m_move = re.search(r"(?:把|将|将把)?\s*[「“\"']?([^，。,.!?！？\s]{2,20}?)[」”\"']?\s*(?:调|移|换|改|挪)(?:到|去)?\s*第\s*([一二两三四五六七八九十\d]+)\s*天", message)
                    if m_move and not re.search(r"交换|对调", message):
                        name_raw, target_raw = m_move.group(1), _num_cn(m_move.group(2)) or 0
                        matches = _match_day_items(session.plan, name_raw, "把|将|调|移|换|改|挪")
                        if matches and target_raw:
                            day, item = matches[0]
                            reply = session.move_poi(item, day, target_raw); handled = True

                # 3) Remove a POI
                if not handled and re.search(r"不去|删除|删掉|去掉|取消|移除|不要安排|别去", message) and not re.search(r"取消.*(?:预约|订单|酒店|门票)", message):
                    matches = _match_day_items(session.plan, message, "不去|删除|删掉|去掉|取消|移除|不要安排|别去")
                    if matches:
                        reply = session.remove_poi(matches[0][1].get("title", ""), matches[:1]); handled = True

                # 4) Add a POI
                if not handled and re.search(r"加上|加入|加到|加进|放到|添加|增加|安排进去|安排在|想去|补上|加入行程", message) and session.bundle:
                    target_poi = planner_engine.find_poi(session.bundle, "")
                    # Prefer longest matching POI name contained in the message.
                    best_name = None
                    for p in session.bundle.get("pois", []):
                        name = p.get("name", "")
                        if name and (name in message or (len(name) >= 4 and name[:4] in message)):
                            if best_name is None or len(name) > len(best_name):
                                best_name = name
                    if best_name:
                        target_poi = planner_engine.find_poi(session.bundle, best_name)
                    if target_poi:
                        day_no = days_mentioned[0] if days_mentioned else None
                        reply = session.add_poi(target_poi, day_no); handled = True

                # 5) Weather-driven adjustment
                if not handled and re.search(r"下雨|雨天|降雨|暴雨|高温|太热|太冷|寒潮|大风|台风|天气", message) and re.search(r"调整|改一下|改改|换一下|换|怎么办|重新规划|室内|别晒|不想淋雨", message):
                    reply = await session.weather_adjust(days_mentioned or None, message); handled = True

                # 6) Budget reduction
                if not handled and re.search(r"预算超|超支|超预算|降低.{0,4}(?:成本|预算|花费)|省钱|便宜点|太贵|控制.{0,2}预算|减少.{0,3}花费|降本", message):
                    reply = session.reduce_budget(); handled = True

                # 7) Fewer walks / relaxed pace
                if not handled and re.search(r"不想走太多路|不要走太多路|少走路|少走点|太累|走不动|轻松一点|轻松点|不要那么赶|别太赶|放慢节奏|舒缓|休闲一点", message):
                    reply = session.relax_plan(); handled = True

                # 8) More packed pace
                if not handled and re.search(r"紧凑一点|紧凑点|多安排|多去几个|特种兵一点|再充实", message):
                    reply = session.intense_plan(); handled = True

                # 9) Transport mode changes
                if not handled and re.search(r"改成|换成|改为|改用|全部用|都坐|都打车|都步行|不自驾|不走路|不想走路", message):
                    mode = None
                    if re.search(r"自驾|开车", message):
                        mode = "driving"
                    elif re.search(r"打车|网约车|出租|滴滴", message):
                        mode = "rideshare"
                    elif re.search(r"骑行|自行车", message):
                        mode = "bicycle"
                    elif re.search(r"步行|走路", message):
                        mode = "walking" if not re.search(r"不(?:想)?走路|不要走路", message) else None
                    elif re.search(r"公交|地铁|公共交通", message):
                        mode = "public_transit"
                    elif re.search(r"混搭", message):
                        mode = "mixed"
                    if mode:
                        reply = session.set_transport(mode); handled = True

                # 10) Start time change
                if not handled and re.search(r"出发|开始|起床|晚点|早点|推迟|提前", message) and (re.search(r"\d{1,2}\s*[:：点]|\d{1,2}\s*点半|[一二两三四五六七八九十]\s*点", message) or re.search(r"推迟|提前|晚点|早点", message)):
                    start_min: int | None = None
                    m_abs = re.search(r"(\d{1,2})\s*[:：点]\s*(半|\d{1,2})?", message)
                    if m_abs:
                        hour = int(m_abs.group(1))
                        minute = 30 if m_abs.group(2) == "半" else int(m_abs.group(2)) if m_abs.group(2) else 0
                        if 0 <= hour <= 23 and 0 <= minute <= 59:
                            start_min = hour * 60 + minute
                    if start_min is None:
                        first_day = session._day_by_no(days_mentioned[0]) if days_mentioned else (session.plan["itinerary"]["days"][0] if session.plan["itinerary"]["days"] else None)
                        if first_day is not None:
                            cur_start = planner_engine.to_min(first_day.get("start_time"), 540)
                            m_delta = re.search(r"(推迟|晚点|晚|提前|早)\s*([一二两三四五六七八九十\d]+)?\s*(个)?\s*(小时|钟头|分钟|分)", message)
                            if m_delta:
                                n = _num_cn(m_delta.group(2) or "一") or 1
                                delta = n * 60 if "小时" in m_delta.group(4) or "钟头" in m_delta.group(4) else n
                                sign = -1 if m_delta.group(1).startswith("提") or m_delta.group(1) == "早" else 1
                                start_min = max(300, min(14 * 60, cur_start + sign * delta))
                    if start_min is not None:
                        reply = session.set_start_time(days_mentioned or [], start_min); handled = True

            if not handled:
                # Questions answered straight from structured data (no LLM needed, fully grounded).
                ans = _kb_answer_plan(session, message) or _kb_answer_distance(session, message) or _kb_answer_foods(session, message)
                if ans:
                    reply = ans; handled = True

            if not handled and re.search(r"天气|下雨|下雪|温度|穿什么|冷不冷|热不热", message):
                forecast_days, source_label = await session.forecast_days()
                if forecast_days:
                    lines = [f"根据{source_label}，行程期间天气预报："]
                    for d in forecast_days:
                        lines.append(f"- {d.get('date')}：{d.get('weather')}，{d.get('temp_min')}~{d.get('temp_max')}℃，{d.get('advice', '')}")
                    lines.append("如需我把某天户外景点换成室内备选，直接说“把第X天改成雨天方案”。")
                    reply = "\n".join(lines)
                else:
                    reply = "当前所选日期暂无逐日天气预报（通常仅覆盖未来 15 天），建议出发前 7 天再查询。"
                handled = True

            if not handled and session.constraints.get("start_date"):
                # If the user says "明天" but the trip hasn't started, make that clear for modification requests.
                if re.search(r"明天|今天|后天", message) and re.search(r"调整|修改|换", message) and not re.search(r"天气|下雨", message):
                    pass

            if not handled:
                llm_out = await _classify_with_llm(session, message, history_rows)
                if llm_out:
                    model_used = llm_out.get("model")
                    action_results: list[str] = []
                    for action in llm_out.get("actions", [])[:3]:
                        if not isinstance(action, dict) or action.get("type") == "answer_only":
                            continue
                        res = await session.apply_named_action(action)
                        if res:
                            action_results.append(res)
                    if action_results:
                        reply = llm_out["reply"].strip() + "\n\n" + "\n".join(action_results)
                    else:
                        reply = llm_out["reply"].strip()
                    handled = True
        except AssistantError as exc:
            # Permission errors should be surfaced directly; other errors fall through to a helpful message.
            if exc.code == "forbidden":
                reply = str(exc); handled = True

        if not handled:
            reply = (
                "我可以帮你查询行程、天气和本地餐馆，也能直接修改当前方案。你可以试试：\n"
                "· “把第二天的行程和第三天交换一下”\n"
                "· “我们今天不想走太多路，重新规划一下”\n"
                "· “预算超了，帮我降低一点成本”\n"
                "· “明天杭州下雨，帮我调整一下行程”\n"
                "· “帮我找一下当地人经常吃的餐馆”\n"
                "· “推荐一条适合单日安排的徒步路线”\n"
                "（如需更自由的对话式问答，请在“模型管理”配置并启用对话模型。）"
            )

        if session.changed:
            try:
                session.persist()
            except trip_service.TripError as exc:
                reply = f"调整已生成但保存失败：{exc}"
                session.changed = False
    else:
        # Standalone assistant (no trip context): hiking recommendations first, then LLM or knowledge base.
        if _HIKING_KW_RE.search(message) or hiking_service.match_routes_in_text(ctx, message):
            reply = hiking_recommendation_text(ctx, message=message, limit=4, single_day_only=False)
        else:
            llm_out = await _classify_with_llm_empty(ctx, user, message, history_rows)
            if llm_out:
                reply, model_used = llm_out["reply"], llm_out["model"]
            else:
                reply = (
                    "当前未选择行程。我可以在具体行程里查询天气、距离、本地餐馆，并直接修改路线、预算和交通方式；"
                    "也可以问我“推荐徒步路线”查看内置的全国热门徒步路线。\n"
                    "请先在左侧选择一个行程再提问；模型管理里配置对话模型后，也可以在这里进行通用的旅行问答。"
                )

    # Persist conversation
    now = now_iso()
    conn = ctx.db.connect()
    try:
        conn.execute(
            "INSERT INTO assistant_messages (user_id, trip_id, role, content, actions, model, created_at) VALUES (?, ?, 'user', ?, '[]', NULL, ?)",
            (user["id"], trip_id, message, now),
        )
        conn.execute(
            "INSERT INTO assistant_messages (user_id, trip_id, role, content, actions, model, created_at) VALUES (?, ?, 'assistant', ?, ?, ?, ?)",
            (user["id"], trip_id, reply, json.dumps(session.actions if session else [], ensure_ascii=False), model_used, now),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "reply": reply,
        "changed": bool(session and session.changed),
        "applied_actions": session.actions if session else [],
        "model": model_used,
        "trip_id": trip_id,
        "plan_id": session.plan.get("id") if session and session.plan else None,
        "trip": session.persisted_detail if session else None,
        "plan": session.persisted_plan if session else None,
        "suggestions": [
            "把第二天的行程和第三天交换一下",
            "我们今天不想走太多路，重新规划一下",
            "预算超了，帮我降低一点成本",
            "帮我找一下当地人经常吃的餐馆",
        ],
    }


async def _classify_with_llm_empty(ctx: Any, user: dict[str, Any], message: str, history: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not llm.resolve_models(ctx, "assistant"):
        return None
    messages = [
        {"role": "system", "content": "你是 AI 旅行助手。当前没有绑定具体行程，只能提供通用旅行建议，不能声称修改了任何行程。回答简洁、诚实，不编造实时价格/开放信息，必要时提醒用户在具体行程中提问。用中文回答。"},
    ]
    for msg in history[-6:]:
        messages.append({"role": "user" if msg.get("role") == "user" else "assistant", "content": str(msg.get("content", ""))[:600]})
    messages.append({"role": "user", "content": message})
    try:
        res = await llm.chat_with_fallback(ctx, "assistant", messages, temperature=0.4, max_tokens=600)
        return {"reply": res["content"].strip(), "model": f"{res['model_name']} ({res['upstream_model']})"}
    except llm.ModelError as exc:
        logger.warning("Standalone assistant LLM failed: %s", exc)
        return None


def list_history(ctx: Any, user_id: int, *, trip_id: int | None = None, limit: int = 50, standalone_only: bool = False) -> list[dict[str, Any]]:
    conn = ctx.db.connect()
    try:
        if standalone_only:
            rows = conn.execute(
                "SELECT * FROM assistant_messages WHERE user_id = ? AND trip_id IS NULL ORDER BY id DESC LIMIT ?",
                (user_id, max(1, min(limit, 200))),
            ).fetchall()
        elif trip_id is not None:
            rows = conn.execute(
                "SELECT * FROM assistant_messages WHERE user_id = ? AND trip_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, trip_id, max(1, min(limit, 200))),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM assistant_messages WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, max(1, min(limit, 200))),
            ).fetchall()
    finally:
        conn.close()
    out = []
    for r in reversed(rows):
        d = dict(r)
        try:
            d["actions"] = json.loads(d.get("actions") or "[]")
        except json.JSONDecodeError:
            d["actions"] = []
        out.append(d)
    return out
