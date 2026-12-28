from __future__ import annotations

import io
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse

from ..deps import get_ctx, get_current_user
from ..services import budget_service, destination_service, export_service, knowledge_service, local_ai, trip_service, weather_service

router = APIRouter(prefix="/api/trips", tags=["旅行计划"])


@router.get("")
def list_trips(user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    items = trip_service.list_trips(ctx, user)
    return {"trips": items, "total": len(items)}


@router.post("")
async def create_trip(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return await trip_service.generate_trip(ctx, user, payload)


@router.get("/{trip_id}")
def get_trip(trip_id: int, user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.get_trip_detail(ctx, trip_id, user)


@router.put("/{trip_id}")
def update_trip(trip_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.update_trip(ctx, trip_id, user, payload)


@router.delete("/{trip_id}")
def delete_trip(trip_id: int, user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    trip_service.delete_trip(ctx, trip_id, user)
    return {"ok": True}


@router.post("/{trip_id}/select-plan")
def select_plan(trip_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    try:
        plan_id = int(payload.get("plan_id"))
    except (TypeError, ValueError):
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "plan_id 无效"})
    return trip_service.select_plan(ctx, trip_id, plan_id, user)


@router.put("/{trip_id}/plans/{plan_id}")
def update_plan(trip_id: int, plan_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.update_plan(ctx, trip_id, plan_id, user, payload)


@router.post("/{trip_id}/plans/{plan_id}/replan")
def replan_plan(trip_id: int, plan_id: int, payload: dict[str, Any] = Body(default={}), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.replan_plan(ctx, trip_id, plan_id, user, payload)


@router.post("/{trip_id}/plans/{plan_id}/items")
def add_plan_item(trip_id: int, plan_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.add_attraction_to_plan(ctx, trip_id, plan_id, user, payload)


@router.post("/{trip_id}/plans/{plan_id}/hiking")
def add_hiking_route(trip_id: int, plan_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.add_hiking_route_to_plan(ctx, trip_id, plan_id, user, payload)


@router.put("/{trip_id}/plans/{plan_id}/meals")
def replace_plan_meal(trip_id: int, plan_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.replace_meal_in_plan(ctx, trip_id, plan_id, user, payload)


@router.post("/{trip_id}/fuse")
def fuse_plans(trip_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.fuse_plans(ctx, trip_id, user, payload)


@router.post("/{trip_id}/members")
def add_member(trip_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.add_member(ctx, trip_id, user, payload)


@router.delete("/{trip_id}/members/{member_user_id}")
def remove_member(trip_id: int, member_user_id: int, user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.remove_member(ctx, trip_id, member_user_id, user)


@router.get("/{trip_id}/budget")
def budget_overview(trip_id: int, plan_id: int | None = Query(default=None), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return budget_service.get_budget_overview(ctx, trip_id, user, plan_id)


@router.post("/{trip_id}/expenses")
def add_expense(trip_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return budget_service.add_expense(ctx, trip_id, user, payload)


@router.delete("/{trip_id}/expenses/{expense_id}")
def delete_expense(trip_id: int, expense_id: int, user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"overview": budget_service.delete_expense(ctx, trip_id, expense_id, user)}


@router.get("/{trip_id}/export")
def export_trip(trip_id: int, format: str = Query(default="pdf"), plan_id: int | None = Query(default=None), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> StreamingResponse:
    detail = trip_service.get_trip_detail(ctx, trip_id, user)
    plans = detail.get("plans", [])
    plan = None
    if plan_id is not None:
        plan = next((p for p in plans if p["id"] == plan_id), None)
    if plan is None and detail.get("selected_plan_id"):
        plan = next((p for p in plans if p["id"] == detail["selected_plan_id"]), None)
    if plan is None and plans:
        plan = plans[0]
    if plan is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail={"code": "no_plan", "message": "该行程暂无方案可导出"})
    try:
        data, filename, media_type = export_service.export_plan(detail, plan, format)
    except export_service.ExportError as exc:
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail={"code": "export_error", "message": str(exc)}) from exc
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}
    return StreamingResponse(io.BytesIO(data), media_type=media_type, headers=headers)


@router.post("/{trip_id}/import-knowledge")
def import_knowledge(trip_id: int, user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"item": knowledge_service.import_trip(ctx, user["id"], trip_id)}


@router.get("/{trip_id}/weather")
async def trip_weather(trip_id: int, user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    detail = trip_service.get_trip_detail(ctx, trip_id, user)
    dest = destination_service.get_destination_row(ctx, detail["destination_id"]) if detail.get("destination_id") else None
    if not dest:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "目的地数据不存在"})
    return await weather_service.get_forecast(
        ctx, city=dest["name"], lat=dest.get("lat"), lon=dest.get("lon"),
        start_date=detail.get("start_date"), days=int(detail.get("days") or 3), best_season=dest.get("best_season", ""),
    )


def _build_day_narration(trip_title: str, day: dict[str, Any]) -> str:
    parts: list[str] = [f"欢迎收听{trip_title}的语音导览。"]
    date_text = str(day.get("date") or "")
    weekday = str(day.get("weekday") or "")
    parts.append(f"今天是第{day.get('day')}天，{date_text}，{weekday}。{day.get('title', '')}。")
    if day.get("summary"):
        parts.append(str(day["summary"]).rstrip("。") + "。")
    attrs = [i for i in day.get("items", []) if i.get("type") == "attraction"]
    for idx, item in enumerate(attrs, start=1):
        segment = f"第{idx}站，{item.get('title', '')}，建议游玩约{item.get('duration_min', 90)}分钟。"
        if item.get("highlights"):
            highlight = str(item["highlights"]).split("。")[0].strip()
            if highlight:
                segment += highlight + "。"
        if item.get("booking_required"):
            segment += "这个景点通常需要提前预约，请以官方公告为准。"
        parts.append(segment)
    for meal in ("lunch", "dinner"):
        m = next((i for i in day.get("items", []) if i.get("type") == "meal" and i.get("meal") == meal), None)
        if m:
            parts.append(f"{m.get('label', '用餐')}推荐{m.get('title', '')}，人均大约{m.get('cost', 0):.0f}元。")
    if day.get("end_time"):
        parts.append(f"预计下午或晚上{day.get('end_time')}结束当天行程。")
    parts.append("以上开放时间、门票与交通信息请以景区官方公告和地图导航为准。祝您旅途愉快。")
    text = "".join(parts)
    return text[:1500]


@router.post("/{trip_id}/plans/{plan_id}/audio-guide")
async def audio_guide(trip_id: int, plan_id: int, payload: dict[str, Any] = Body(default={}), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> Response:
    detail = trip_service.get_trip_detail(ctx, trip_id, user)
    plan = next((p for p in detail.get("plans", []) if p["id"] == plan_id), None)
    if not plan:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "方案不存在"})
    text = str(payload.get("text") or "").strip()
    if text:
        text = text[:1500]
    else:
        try:
            day_no = int(payload.get("day") or 1)
        except (TypeError, ValueError):
            day_no = 1
        day = next((d for d in plan.get("itinerary", {}).get("days", []) if int(d.get("day") or 0) == day_no), None)
        if not day:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "当天行程不存在"})
        text = _build_day_narration(detail.get("title", "旅行攻略"), day)
    try:
        speed = float(payload.get("speed") or 1.0)
    except (TypeError, ValueError):
        speed = 1.0
    result = await local_ai.speech(ctx, text, speed=speed, response_format="mp3")
    filename = f"audio-guide-{trip_id}-{plan_id}.mp3"
    return Response(
        content=result["audio"], media_type=result["content_type"],
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(filename)}", "Cache-Control": "no-store", "X-TTS-Model": result["model"]},
    )
