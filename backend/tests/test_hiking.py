from __future__ import annotations

from tests.helpers import create_trip, register


def _admin(client):
    data = register(client, "hikadmin", "Admin12345", "徒步管理员")
    return {"Authorization": f"Bearer {data['token']}"}, data


def test_hiking_routes_seed_list_detail_and_recommendations(client):
    h, _ = _admin(client)
    res = client.get("/api/hiking/routes", headers=h)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["total"] == 28 and len(data["routes"]) == 28 and data["all_total"] == 28
    assert {f["key"] for f in data["facets"]["regions"]} >= {"华东", "华北", "华南", "西南", "西北"}
    assert len(data["facets"]["difficulties"]) == 4
    assert "OpenStreetMap" in data["data_note"] and "内置编辑推荐分" in data["data_note"]
    first = data["routes"][0]
    assert first["rating"] >= data["routes"][1]["rating"]
    assert all(r["suggested_days"] >= 1 for r in data["routes"])
    single = [r for r in data["routes"] if r["suggested_days"] == 1]
    assert len(single) >= 8

    # filters
    q = client.get("/api/hiking/routes?q=古道", headers=h).json()
    assert any(r["name"] == "徽杭古道" for r in q["routes"])
    assert all(r["name"] != "冈仁波齐外环" for r in q["routes"])
    east = client.get("/api/hiking/routes?region=华东&difficulty=moderate", headers=h).json()
    assert east["routes"] and all(r["region"] == "华东" and r["difficulty"] == "moderate" for r in east["routes"])
    pop = client.get("/api/hiking/routes?sort=popularity&limit=3", headers=h).json()["routes"]
    assert len(pop) == 3 and pop[0]["popularity"] >= pop[1]["popularity"] >= pop[2]["popularity"]

    # detail includes geometry, waypoints and elevation profile
    hui = next(r for r in data["routes"] if r["name"] == "徽杭古道")
    det = client.get(f"/api/hiking/routes/{hui['id']}", headers=h).json()
    assert det["slug"] == "huihang-ancient-road" and det["distance_km"] > 5 and det["elevation_gain_m"]
    assert len(det["segments"]) >= 1 and all(len(seg) >= 2 for seg in det["segments"])
    assert len(det["waypoints"]) >= 2 and det["waypoints"][0]["lat"] and det["waypoints"][0]["lon"]
    assert len(det["elevation_profile"]) >= 10
    assert det["source_url"].startswith("https://www.openstreetmap.org/relation/")
    assert "ODbL" in det["source_license"]
    assert client.get("/api/hiking/routes/99999", headers=h).status_code == 404

    # recommendations near a destination prefer local single-day routes
    rec = client.get("/api/hiking/recommendations?destination=杭州&single_day=true", headers=h).json()
    names = [r["name"] for r in rec["routes"]]
    assert len(names) == 3 and "徽杭古道" in names
    assert all(r["suggested_days"] == 1 and r["nearby"] for r in rec["routes"])
    assert "杭州" in rec["routes"][0]["reason"]
    # standalone (no destination) recommendation works too
    rec2 = client.get("/api/hiking/recommendations?limit=2", headers=h).json()
    assert len(rec2["routes"]) == 2 and rec2["routes"][0]["rating"] >= rec2["routes"][1]["rating"]


def test_assistant_hiking_recommendation_and_insertion(client):
    h, _ = _admin(client)
    trip = create_trip(client, h, prompt="去杭州玩三天，预算每人1500元，节奏轻松")
    tid = trip["id"]
    pid = trip["selected_plan_id"]

    # recommendation without fabricated wild trails
    r = client.post("/api/ai/assistant", headers=h, json={"trip_id": tid, "message": "帮我规划加入山野徒步行程，最好是野道"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"] is False and body["applied_actions"] == []
    assert "野道" in body["reply"] and "徽杭古道" in body["reply"] and "内置编辑推荐分" in body["reply"]
    assert "徒步专题" in body["reply"]

    # specific route info (no modification)
    info = client.post("/api/ai/assistant", headers=h, json={"trip_id": tid, "message": "虎跳峡徒步怎么样"}).json()
    assert info["changed"] is False and "虎跳峡徒步" in info["reply"] and "OpenStreetMap" in info["reply"]

    # inserting a single-day route replaces the day's attractions and persists
    add = client.post("/api/ai/assistant", headers=h, json={"trip_id": tid, "message": "把徽杭古道加到第2天"}).json()
    assert add["changed"] is True and add["applied_actions"][0]["type"] == "add_hiking_route"
    assert "第 2 天" in add["reply"] and "徽杭古道" in add["reply"]
    plan = next(p for p in add["trip"]["plans"] if p["id"] == pid)
    day2 = next(d for d in plan["itinerary"]["days"] if d["day"] == 2)
    assert day2["title"].startswith("徒步日") and "徽杭古道" in day2["title"]
    hikes = [i for i in day2["items"] if i.get("kind") == "hiking" and i.get("type") == "attraction"]
    assert len(hikes) == 1
    hike = hikes[0]
    assert hike["hiking_route_id"] == next(r["id"] for r in client.get("/api/hiking/routes", headers=h).json()["routes"] if r["name"] == "徽杭古道")
    assert hike["hiking_distance_km"] > 5 and hike["hiking_difficulty_label"] in ("入门", "进阶", "挑战", "专业")
    assert "OpenStreetMap" in hike["source_name"] and hike["source_url"].startswith("https://www.openstreetmap.org/relation/")
    assert any(i.get("type") == "meal" and i.get("meal") == "breakfast" for i in day2["items"])
    assert any(i.get("type") == "meal" and i.get("meal") == "dinner" for i in day2["items"])
    legs = [i for i in day2["items"] if i.get("type") == "transport"]
    assert len(legs) >= 2 and all(l.get("distance_km", 0) > 0 for l in legs)
    assert all(i.get("title") != "苏堤春晓" for i in day2["items"] if i.get("type") == "attraction")

    # persisted after reload and kept after a generic day replan
    detail = client.get(f"/api/trips/{tid}", headers=h).json()
    d2 = next(d for d in next(p for p in detail["plans"] if p["id"] == pid)["itinerary"]["days"] if d["day"] == 2)
    assert any(i.get("kind") == "hiking" for i in d2["items"])
    rp = client.post(f"/api/trips/{tid}/plans/{pid}/replan", headers=h, json={"day": 2})
    assert rp.status_code == 200, rp.text
    d2b = next(d for d in rp.json()["plan"]["itinerary"]["days"] if d["day"] == 2)
    assert any(i.get("kind") == "hiking" for i in d2b["items"])

    # duplicate insertion is rejected without modifying data
    dup = client.post("/api/ai/assistant", headers=h, json={"trip_id": tid, "message": "把徽杭古道加到第3天"}).json()
    assert dup["changed"] is False and "已经在第 2 天" in dup["reply"]

    # multi-day route cannot be squeezed into a single day; alternatives are offered
    multi = client.post("/api/ai/assistant", headers=h, json={"trip_id": tid, "message": "把梅里外转加到第3天"}).json()
    assert multi["changed"] is False and "多日徒步路线" in multi["reply"] and "可改选单日路线" in multi["reply"]

    # removing the hiking day restores a normal day
    rm = client.post("/api/ai/assistant", headers=h, json={"trip_id": tid, "message": "不去徽杭古道了"}).json()
    assert rm["changed"] is True and "移除" in rm["reply"]
    d2c = next(d for d in next(p for p in rm["trip"]["plans"] if p["id"] == pid)["itinerary"]["days"] if d["day"] == 2)
    assert not any(i.get("kind") == "hiking" for i in d2c["items"])


def test_hiking_add_api_permissions_and_standalone_recommendation(client):
    h, admin = _admin(client)
    other = register(client, "hikviewer", "Member12345", "只读成员")
    vh = {"Authorization": f"Bearer {other['token']}"}
    trip = create_trip(client, h, prompt="去杭州玩三天，预算每人1500元，节奏轻松")
    tid = trip["id"]
    pid = trip["selected_plan_id"]
    routes = client.get("/api/hiking/routes", headers=h).json()["routes"]
    hui = next(r for r in routes if r["name"] == "徽杭古道")
    jiufeng = next(r for r in routes if r["name"] == "九峰山徒步路线")
    meili = next(r for r in routes if r["name"] == "梅里外转徒步")

    # API add-hiking works for the owner and returns the inserted hiking item
    res = client.post(f"/api/trips/{tid}/plans/{pid}/hiking", headers=h, json={"route_id": hui["id"], "day": 2})
    assert res.status_code == 200, res.text
    saved = res.json()
    assert saved["hiking_insert"]["day"] == 2 and "徽杭古道" in saved["hiking_insert"]["title"]
    d2 = next(d for d in saved["plan"]["itinerary"]["days"] if d["day"] == 2)
    assert any(i.get("kind") == "hiking" and i.get("hiking_route_id") == hui["id"] for i in d2["items"])

    # duplicate via API → 409; multi-day via API → 422; missing route → 422/404
    assert client.post(f"/api/trips/{tid}/plans/{pid}/hiking", headers=h, json={"route_id": hui["id"], "day": 3}).status_code == 409
    md = client.post(f"/api/trips/{tid}/plans/{pid}/hiking", headers=h, json={"route_id": meili["id"], "day": 3})
    assert md.status_code == 422 and md.json()["detail"]["code"] == "multiday_route"
    assert client.post(f"/api/trips/{tid}/plans/{pid}/hiking", headers=h, json={"route_id": 99999, "day": 3}).status_code == 404
    assert client.post(f"/api/trips/{tid}/plans/{pid}/hiking", headers=h, json={"day": 3}).status_code == 422

    # second route can be added to another day
    res3 = client.post(f"/api/trips/{tid}/plans/{pid}/hiking", headers=h, json={"route_id": jiufeng["id"], "day": 3})
    assert res3.status_code == 200, res3.text

    # viewer cannot add via API or assistant
    add_member = client.post(f"/api/trips/{tid}/members", headers=h, json={"username": "hikviewer", "role": "viewer"})
    assert add_member.status_code == 200, add_member.text
    blocked = client.post(f"/api/trips/{tid}/plans/{pid}/hiking", headers=vh, json={"route_id": hui["id"], "day": 1})
    assert blocked.status_code == 403
    a = client.post("/api/ai/assistant", headers=vh, json={"trip_id": tid, "message": "把徽杭古道加到第1天"})
    assert a.status_code == 200 and "只读" in a.json()["reply"] and a.json()["changed"] is False

    # standalone assistant gives nationwide hiking recommendations without a trip
    st = client.post("/api/ai/assistant", headers=h, json={"message": "推荐几条热门徒步路线"}).json()
    assert "徒步专题" in st["reply"] and "推荐分" in st["reply"] and "内置编辑推荐分" in st["reply"]
    st2 = client.post("/api/ai/assistant", headers=h, json={"message": "虎跳峡徒步"}).json()
    assert "虎跳峡徒步" in st2["reply"] and "虎跳峡" in st2["reply"]
