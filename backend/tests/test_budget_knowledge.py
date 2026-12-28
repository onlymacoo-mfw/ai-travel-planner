from __future__ import annotations

from tests.helpers import auth, create_trip, png_bytes, register


def test_budget_expenses_comparison_and_settlement(client, admin, fake_weather):
    trip = create_trip(client, admin["headers"])
    tid = trip["id"]
    ov = client.get(f"/api/trips/{tid}/budget", headers=admin["headers"]).json()
    sel = next(p for p in trip["plans"] if p["id"] == trip["selected_plan_id"])
    assert abs(ov["estimated"]["total"] - sel["budget"]["estimated_total"]) < 0.01
    assert ov["actual"]["total"] == 0 and len(ov["comparison"]) == 7
    assert ov["settlement"]["transfers"] == []
    # save traveler names
    r = client.put(f"/api/trips/{tid}", headers=admin["headers"], json={"travelers": {"member_names": ["我", "小王", "小李"]}})
    assert r.status_code == 200
    # add expenses
    r1 = client.post(f"/api/trips/{tid}/expenses", headers=admin["headers"], json={
        "category": "food", "title": "楼外楼晚餐", "amount": 300, "payer": "我", "participants": ["我", "小王", "小李"], "spent_at": "2027-01-01",
    })
    assert r1.status_code == 200, r1.text
    r2 = client.post(f"/api/trips/{tid}/expenses", headers=admin["headers"], json={
        "category": "transport", "title": "打车", "amount": 120, "payer": "小王", "participants": ["我", "小王"], "spent_at": "2027-01-02",
    })
    assert r2.status_code == 200, r2.text
    ov = r2.json()["overview"]
    assert ov["actual"]["total"] == 420 and ov["actual"]["count"] == 2
    assert ov["actual"]["by_category"]["food"] == 300 and ov["actual"]["by_category"]["transport"] == 120
    assert ov["member_names"] == ["我", "小王", "小李"]
    bal = ov["settlement"]["balances"]
    assert abs(bal["我"]["net"] - 140) < 0.01
    assert abs(bal["小王"]["net"] + 40) < 0.01
    assert abs(bal["小李"]["net"] + 100) < 0.01
    transfers = ov["settlement"]["transfers"]
    assert abs(sum(t["amount"] for t in transfers) - 140) < 0.01
    assert all(t["to"] == "我" for t in transfers)
    # comparison remaining per category
    food_row = next(c for c in ov["comparison"] if c["category"] == "food")
    assert abs(food_row["remaining"] - (food_row["planned"] - 300)) < 0.01
    # invalid expense
    assert client.post(f"/api/trips/{tid}/expenses", headers=admin["headers"], json={"category": "food", "title": "bad", "amount": 0}).status_code == 422
    assert client.post(f"/api/trips/{tid}/expenses", headers=admin["headers"], json={"category": "food", "title": "", "amount": 10}).status_code == 422
    # delete one expense and verify totals recalc
    exp_id = ov["expenses"][0]["id"]
    ov2 = client.delete(f"/api/trips/{tid}/expenses/{exp_id}", headers=admin["headers"]).json()["overview"]
    assert ov2["actual"]["count"] == 1 and ov2["actual"]["total"] in (300, 120)
    # over-budget detection with a huge expense
    client.post(f"/api/trips/{tid}/expenses", headers=admin["headers"], json={"category": "shopping", "title": "大额购物", "amount": 999999, "payer": "我", "participants": ["我"]})
    ov3 = client.get(f"/api/trips/{tid}/budget", headers=admin["headers"]).json()
    assert ov3["actual"]["over_budget"] is True and ov3["actual"]["remaining"] < 0


def test_knowledge_crud_vector_search_photo_and_preferences(client, admin, member):
    h = admin["headers"]
    # create items
    r = client.post("/api/knowledge", headers=h, json={
        "type": "restaurant", "title": "大马弄早餐街", "content": "本地人常去的早餐街，葱包桧和素烧鹅很地道，早上七点前去人少。",
        "destination": "杭州", "tags": ["早餐", "本地", "性价比"], "rating": 4.5,
    })
    assert r.status_code == 200, r.text
    item1 = r.json()["item"]
    assert item1["embedding"] if "embedding" in item1 else True
    assert "embedding" not in item1
    r2 = client.post("/api/knowledge", headers=h, json={"type": "poi", "title": "上海外滩夜景", "content": "晚上七点亮灯，江边风大，人很多。", "destination": "上海", "tags": ["夜景", "摄影"], "rating": 4})
    assert r2.status_code == 200
    client.post("/api/knowledge", headers=h, json={"type": "note", "title": "带父母出行经验", "content": "每天安排不超过两个景点，中午回酒店休息，找有电梯的地铁口。", "destination": "", "tags": ["父母", "节奏"], "rating": None})
    # vector search ranks relevant first
    res = client.get("/api/knowledge?q=杭州本地人爱去的早餐", headers=h).json()
    assert res["retrieval"] == "local_hash_vector_cosine"
    assert res["items"][0]["title"] == "大马弄早餐街" and res["items"][0]["score"] > 0
    # type filter
    res_rest = client.get("/api/knowledge?type=restaurant", headers=h).json()
    assert len(res_rest["items"]) == 1 and res_rest["items"][0]["type"] == "restaurant"
    # update
    r = client.put(f"/api/knowledge/{item1['id']}", headers=h, json={"content": "更新：周末排队久，建议工作日早上去。", "tags": "早餐、本地、避峰"})
    assert r.status_code == 200 and "周末" in r.json()["item"]["content"] and "避峰" in r.json()["item"]["tags"]
    # photo upload
    up = client.post("/api/knowledge/upload-photo", headers=h, files={"file": ("trip.png", png_bytes(20, 20), "image/png")})
    assert up.status_code == 200 and up.json()["image_path"].startswith("/uploads/knowledge/kb/")
    assert client.get(up.json()["image_path"]).status_code == 200
    bad = client.post("/api/knowledge/upload-photo", headers=h, files={"file": ("evil.png", b"not an image", "image/png")})
    assert bad.status_code == 422
    # create photo record
    r = client.post("/api/knowledge", headers=h, json={"type": "photo", "title": "西湖清晨", "content": "断桥边的清晨", "destination": "杭州", "image_path": up.json()["image_path"]})
    assert r.status_code == 200 and r.json()["item"]["image_path"] == up.json()["image_path"]
    # preferences
    pref = client.put("/api/knowledge/preferences", headers=h, json={"likes": "博物馆、本地小吃", "dislikes": "商业化、爬山", "pace": "relaxed", "dietary": "不吃辣", "notes": "带老人少走路"})
    assert pref.status_code == 200
    p = client.get("/api/knowledge/preferences", headers=h).json()["preferences"]
    assert p["likes"] == ["博物馆", "本地小吃"] and "爬山" in p["dislikes"] and p["pace"] == "relaxed"
    # stats
    st = client.get("/api/knowledge/stats", headers=h).json()
    assert st["total"] == 4 and "杭州" in st["cities"] and st["by_type"]["restaurant"] == 1
    # user isolation
    assert client.get("/api/knowledge", headers=member["headers"]).json()["items"] == []
    assert client.put(f"/api/knowledge/{item1['id']}", headers=member["headers"], json={"title": "hack"}).status_code == 404
    assert client.delete(f"/api/knowledge/{item1['id']}", headers=member["headers"]).status_code == 404
    # delete
    assert client.delete(f"/api/knowledge/{item1['id']}", headers=h).status_code == 200
    assert client.get("/api/knowledge?type=restaurant", headers=h).json()["items"] == []


def test_import_trip_to_knowledge(client, admin, fake_weather):
    trip = create_trip(client, admin["headers"])
    tid = trip["id"]
    r = client.post(f"/api/knowledge/import-trip/{tid}", headers=admin["headers"])
    assert r.status_code == 200, r.text
    item = r.json()["item"]
    assert item["type"] == "trip" and item["metadata"]["trip_id"] == tid and "杭州" in item["destination"]
    # duplicate import rejected
    assert client.post(f"/api/knowledge/import-trip/{tid}", headers=admin["headers"]).status_code == 409
    # personalisation affects planning: add a "dislike" preference for a specific attraction and ensure planner scoring reflects it
    client.put("/api/knowledge/preferences", headers=admin["headers"], json={"likes": ["美食"], "dislikes": ["商业化", "爬山"], "pace": "relaxed"})
    trip2 = create_trip(client, admin["headers"], prompt="去杭州玩两天，预算每人1200元，节奏轻松")
    assert trip2["id"] != tid
    # generated plans should avoid 河坊街 (商业/网红) only if preference is applied through dislikes scoring; check constraints flag
    assert trip2["constraints"].get("personal_knowledge_used", 0) >= 1
