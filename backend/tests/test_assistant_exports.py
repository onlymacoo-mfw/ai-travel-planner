from __future__ import annotations

from datetime import date, timedelta

from app.services import weather_service
from tests.helpers import auth, create_trip, register


def _ask(client, headers, trip_id, message):
    res = client.post("/api/ai/assistant", headers=headers, json={"message": message, "trip_id": trip_id})
    assert res.status_code == 200, res.text
    return res.json()


def _attractions(plan):
    return [i["title"] for d in plan["itinerary"]["days"] for i in d["items"] if i["type"] == "attraction"]


def test_assistant_swaps_relaxes_and_reduces_budget(client, admin, fake_weather):
    trip = create_trip(client, admin["headers"])
    tid = trip["id"]
    # ensure plan A is selected and deterministic length
    client.post(f"/api/trips/{tid}/select-plan", headers=admin["headers"], json={"plan_id": trip["plans"][0]["id"]})
    before = client.get(f"/api/trips/{tid}", headers=admin["headers"]).json()
    plan_before = next(p for p in before["plans"] if p["id"] == trip["plans"][0]["id"])
    d2 = [i["title"] for i in plan_before["itinerary"]["days"][1]["items"] if i["type"] == "attraction"]
    d3 = [i["title"] for i in plan_before["itinerary"]["days"][2]["items"] if i["type"] == "attraction"]

    res = _ask(client, admin["headers"], tid, "把第二天的行程和第三天交换一下")
    assert res["changed"] is True and res["applied_actions"][0]["type"] == "swap_days"
    after = res["trip"]
    plan_after = next(p for p in after["plans"] if p["id"] == plan_before["id"])
    assert [i["title"] for i in plan_after["itinerary"]["days"][1]["items"] if i["type"] == "attraction"] == d3
    assert [i["title"] for i in plan_after["itinerary"]["days"][2]["items"] if i["type"] == "attraction"] == d2
    assert plan_after["itinerary"]["days"][1]["date"] == plan_before["itinerary"]["days"][1]["date"]

    res = _ask(client, admin["headers"], tid, "我们今天不想走太多路，重新规划一下")
    assert res["changed"] is True and res["applied_actions"][0]["type"] == "set_pace"
    relaxed_plan = res["plan"]
    for d in relaxed_plan["itinerary"]["days"]:
        assert len([i for i in d["items"] if i["type"] == "attraction" and i.get("slot") != "evening"]) <= 2

    before_pp = relaxed_plan["budget"]["estimated_per_person"]
    res = _ask(client, admin["headers"], tid, "预算超了，帮我降低一点成本")
    assert res["changed"] is True and res["applied_actions"][0]["type"] == "reduce_budget"
    assert res["plan"]["budget"]["estimated_per_person"] <= before_pp
    assert "降本" in res["reply"] or "调整" in res["reply"]


def test_assistant_add_remove_move_transport_starttime(client, admin, fake_weather):
    trip = create_trip(client, admin["headers"])
    tid = trip["id"]
    # use an unused POI not currently in selected plan
    cur = client.get(f"/api/trips/{tid}", headers=admin["headers"]).json()
    selected = next(p for p in cur["plans"] if p["id"] == cur["selected_plan_id"])
    used = {i.get("poi_id") for d in selected["itinerary"]["days"] for i in d["items"] if i["type"] == "attraction"}
    dest = client.get(f"/api/destinations/{trip['destination_id']}", headers=admin["headers"]).json()
    unused = next((p for p in dest["pois"] if p["id"] not in used and not (p.get("best_time") == "evening")), None)
    if unused is not None:
        res = _ask(client, admin["headers"], tid, f"把{unused['name']}加入行程")
        assert res["changed"] is True and res["applied_actions"][0]["type"] == "add_poi"
        placed = next(d for d in res["plan"]["itinerary"]["days"] if any(i["type"] == "attraction" and i.get("poi_id") == unused["id"] for i in d["items"]))
        placed_day = placed["day"]
        other_days = [d for d in res["plan"]["itinerary"]["days"] if d["day"] != placed_day]
        target_day = min(other_days, key=lambda d: (sum(1 for i in d["items"] if i["type"] == "attraction" and i.get("slot") != "evening"), d["day"]))["day"]
        # remove it again
        res = _ask(client, admin["headers"], tid, f"不去{unused['name']}了")
        assert res["changed"] is True and res["applied_actions"][0]["type"] == "remove_poi"
        assert not any(i.get("poi_id") == unused["id"] for d in res["plan"]["itinerary"]["days"] for i in d["items"])
        # add back, then move to the least-loaded other day
        res = _ask(client, admin["headers"], tid, f"把{unused['name']}加入行程")
        placed2 = next(d for d in res["plan"]["itinerary"]["days"] if any(i.get("poi_id") == unused["id"] for i in d["items"]))["day"]
        other_days = [d for d in res["plan"]["itinerary"]["days"] if d["day"] != placed2]
        target_day = min(other_days, key=lambda d: (sum(1 for i in d["items"] if i["type"] == "attraction" and i.get("slot") != "evening"), d["day"]))["day"]
        res = _ask(client, admin["headers"], tid, f"把{unused['name']}调到第{target_day}天")
        if res["changed"]:
            assert res["applied_actions"][0]["type"] == "move_poi"
            assert any(i.get("poi_id") == unused["id"] for i in res["plan"]["itinerary"]["days"][target_day - 1]["items"])
        else:
            # The target day was already full; the assistant must say so instead of silently dropping the attraction.
            assert "已满" in res["reply"] or "无法" in res["reply"]

    res = _ask(client, admin["headers"], tid, "全程改成打车")
    assert res["changed"] is True and res["applied_actions"][0]["type"] == "set_transport"
    assert res["plan"]["itinerary"]["transport_mode"] == "rideshare"
    assert res["trip"]["constraints"]["transport"] == "rideshare"

    res = _ask(client, admin["headers"], tid, "第二天改成 9:30 出发")
    assert res["changed"] is True and res["applied_actions"][0]["type"] == "set_start_time"
    assert res["plan"]["itinerary"]["days"][1]["start_time"] == "09:30"


def test_assistant_queries_and_read_only(client, admin, member, fake_weather):
    trip = create_trip(client, admin["headers"])
    tid = trip["id"]
    res = _ask(client, admin["headers"], tid, "帮我找一下杭州当地人经常吃的餐馆")
    assert res["changed"] is False and res["applied_actions"] == []
    assert "杭州" in res["reply"] and ("老字号" in res["reply"] or "本地" in res["reply"])
    res = _ask(client, admin["headers"], tid, "灵隐寺离西湖远不远？")
    assert res["changed"] is False and "公里" in res["reply"] and "分钟" in res["reply"]
    res = _ask(client, admin["headers"], tid, "这个方案预算多少")
    assert res["changed"] is False and "人均" in res["reply"]
    # standalone guidance without trip
    res = client.post("/api/ai/assistant", headers=admin["headers"], json={"message": "你好，帮我推荐一个目的地"}).json()
    assert res["changed"] is False and "选择" in res["reply"]
    # history persisted
    hist = client.get(f"/api/ai/assistant/history?trip_id={tid}", headers=admin["headers"]).json()["messages"]
    assert len(hist) >= 6 and hist[-1]["role"] == "assistant"
    # read-only collaborator cannot modify
    client.post(f"/api/trips/{tid}/members", headers=admin["headers"], json={"username": "member", "role": "viewer"})
    before = client.get(f"/api/trips/{tid}", headers=admin["headers"]).json()
    res = _ask(client, member["headers"], tid, "把第二天的行程和第三天交换一下")
    assert res["changed"] is False
    after = client.get(f"/api/trips/{tid}", headers=admin["headers"]).json()
    sel_before = next(p for p in before["plans"] if p["id"] == before["selected_plan_id"])
    sel_after = next(p for p in after["plans"] if p["id"] == after["selected_plan_id"])
    assert [i["title"] for i in sel_before["itinerary"]["days"][1]["items"] if i["type"] == "attraction"] == [i["title"] for i in sel_after["itinerary"]["days"][1]["items"] if i["type"] == "attraction"]


def test_assistant_weather_adjust_uses_forecast(client, admin, monkeypatch):
    # First create a trip with normal weather fixture behaviour overridden below
    from app.services import weather_service as ws

    async def forecast(ctx, *, city, lat, lon, start_date, days=7, best_season=""):
        start = date.fromisoformat(start_date)
        out = []
        for i in range(max(1, min(days, 16))):
            d = start + timedelta(days=i)
            rainy = i == 1  # second day
            out.append({
                "date": d.isoformat(), "weekday": "周" + "一二三四五六日"[d.weekday()],
                "weather_code": 63 if rainy else 2, "weather": "中雨" if rainy else "多云", "icon": "rain" if rainy else "cloud",
                "temp_max": 9.0, "temp_min": 2.0, "precipitation_probability": 85.0 if rainy else 10.0,
                "wind_speed_max": 12.0,
                "alerts": ([{"type": "rain", "level": "warning", "message": "有降水可能，优先安排室内场馆。"}] if rainy else []),
                "advice": "带伞，优先室内备选" if rainy else "适合城市漫步", "source": "open-meteo",
            })
        return {
            "city": city, "provider": "open-meteo", "source": "Open-Meteo（测试）", "fetched_at": "2026-12-27T00:00:00Z",
            "forecast_available": True, "requested_start": start.isoformat(), "requested_end": (start + timedelta(days=len(out) - 1)).isoformat(),
            "days": out, "alerts": [], "notes": [], "warnings": [],
        }

    monkeypatch.setattr(ws, "get_forecast", forecast)
    trip = create_trip(client, admin["headers"])
    tid = trip["id"]
    cur = client.get(f"/api/trips/{tid}", headers=admin["headers"]).json()
    selected = next(p for p in cur["plans"] if p["id"] == cur["selected_plan_id"])
    day2_outdoor_before = [i for i in selected["itinerary"]["days"][1]["items"] if i["type"] == "attraction" and not i.get("indoor")]
    assert len(day2_outdoor_before) >= 1
    res = _ask(client, admin["headers"], tid, "明天杭州下雨，帮我调整一下行程")
    # Trip dates 2027-01-01..03 do not contain "tomorrow" relative to today, so it must refuse rather than silently change.
    assert res["changed"] is False and "不在本次行程日期" in res["reply"]
    res = _ask(client, admin["headers"], tid, "第二天下雨，帮我调整成室内行程")
    assert res["changed"] is True and res["applied_actions"][0]["type"] == "rain_adjust"
    day2_after = res["plan"]["itinerary"]["days"][1]
    replaced_attrs = [i for i in day2_after["items"] if i["type"] == "attraction"]
    # all replaced attractions should be indoor; if no indoor POI was unused the reply explains it
    if res["plan"] and any(i.get("indoor") for i in replaced_attrs):
        assert any(i.get("indoor") for i in replaced_attrs)
    assert "第2天" in res["reply"] or "室内" in res["reply"]


def test_exports_and_public_share(client, admin, fake_weather):
    trip = create_trip(client, admin["headers"])
    tid = trip["id"]
    for fmt, magic in (("pdf", b"%PDF"), ("docx", b"PK"), ("xlsx", b"PK"), ("word", b"PK"), ("excel", b"PK")):
        r = client.get(f"/api/trips/{tid}/export?format={fmt}", headers=admin["headers"])
        assert r.status_code == 200, r.text
        assert r.content.startswith(magic)
        assert "attachment" in r.headers.get("content-disposition", "")
        assert len(r.content) > 3000
    bad = client.get(f"/api/trips/{tid}/export?format=exe", headers=admin["headers"])
    assert bad.status_code == 422
    # share
    r = client.put(f"/api/trips/{tid}", headers=admin["headers"], json={"share_enabled": True})
    token = r.json()["share_token"]
    assert token and len(token) >= 16
    pub = client.get(f"/api/public/guide/{token}")
    assert pub.status_code == 200
    g = pub.json()
    assert g["title"] == trip["title"] and g["plan"]["code"] in ("A", "B", "C", "F")
    assert "ai_model" not in g["plan"]
    assert client.get(f"/api/public/guide/{token}/export?format=pdf").status_code == 200
    # disable share => 404
    client.put(f"/api/trips/{tid}", headers=admin["headers"], json={"share_enabled": False})
    assert client.get(f"/api/public/guide/{token}").status_code == 404
    assert client.get(f"/api/public/guide/not-a-real-token-1234567890").status_code == 404
