from __future__ import annotations

from datetime import date

from app.services import planner_engine, planner_parser
from tests.helpers import SAMPLE_PROMPT, auth, create_trip, register


def test_parse_example_prompt():
    r = planner_parser.parse_rules(SAMPLE_PROMPT, date(2026, 12, 27), destination_names=["杭州", "北京"])
    c = r["constraints"]
    assert c["destination"] == "杭州"
    assert c["days"] == 3
    assert c["start_date"] == "2027-01-01"
    assert c["travelers_count"] == 4
    assert c["budget_per_person"] == 1500.0
    assert c["pace"] == "relaxed"
    assert "长距离步行" in c["avoid"]
    assert {"商业化", "网红"}.issubset(set(c["avoid"]))
    assert "美食" in c["interests"] and "本地体验" in c["interests"]
    assert r["missing_fields"] == []
    assert r["method"] == "rules"


def test_parse_various_groups_and_dates():
    c = planner_parser.parse_rules("下个月和父母去北京玩4天，总预算8000元，节奏轻松，不吃辣。", date(2026, 12, 27), destination_names=["北京"])["constraints"]
    assert c["destination"] == "北京"
    assert c["days"] == 4
    assert c["travelers_count"] == 3
    assert c["elderly"] == 2
    assert c["budget_total"] == 8000.0
    assert c["pace"] == "relaxed"
    assert "不吃辣" in c["dietary"]

    c2 = planner_parser.parse_rules("我们三个去成都玩两天，预算3000元，可以打车", date(2026, 12, 27), destination_names=["成都"])["constraints"]
    assert c2["travelers_count"] == 3 and c2["days"] == 2 and c2["budget_total"] == 3000.0 and c2["transport"] == "rideshare"

    c3 = planner_parser.parse_rules("一家三口周末去上海，不去博物馆，不爬山", date(2026, 12, 27), destination_names=["上海"])["constraints"]
    assert c3["travelers_count"] == 3 and c3["days"] == 2
    assert c3["start_date"] == "2027-01-02"  # upcoming Saturday from Sunday 2026-12-27
    assert {"博物馆", "爬山"}.issubset(set(c3["avoid"]))
    assert c3["children"] == 0  # no explicit child keyword; "三口" alone is family of 3

    c4 = planner_parser.parse_rules("第二天去西湖，帮我改成9点出发", date(2026, 12, 27), destination_names=["杭州"])["constraints"]
    assert c4["days"] == 3  # default: "第二天" is not a duration
    assert "destination" in planner_parser.parse_rules("随便走走", date(2026, 12, 27))["missing_fields"]

    assert planner_parser.parse_rules("国庆去西安玩5天", date(2026, 12, 27), destination_names=["西安"])["constraints"]["start_date"] == "2027-10-01"


def test_parse_holiday_day_range_multi_group_and_address_interest():
    text = "元旦2-3号两天一晚 住在：假日酒店-西湖区学院路28号2号楼；成员：我和我儿子；儿子同学一家三口；酒店和火车票我们已经定了可hi不计入预算"
    r = planner_parser.parse_rules(text, date(2026, 12, 27), destination_names=["杭州"])
    c = r["constraints"]
    assert c["days"] == 2
    assert c["start_date"] == "2027-01-02"  # "元旦2-3号" starts on Jan 2, not Jan 1
    assert c["travelers_count"] == 5  # 我 + 儿子 + 儿子同学一家三口
    assert c["children"] == 2  # 儿子 + 儿子同学
    assert c["interests"] == []  # "西湖区" in the hotel address must not trigger 自然风光
    assert "start_date" in r["parsed_fields"] and "travelers_count" in r["parsed_fields"]
    assert "interests" not in r["parsed_fields"]
    assert "假日酒店" in c["notes"] and "不计入预算" in c["notes"]
    # A single family phrase is not double counted.
    same_group = planner_parser.parse_rules("我和我儿子一家三口周末去杭州", date(2026, 12, 27), destination_names=["杭州"])["constraints"]
    assert same_group["travelers_count"] == 3 and same_group["children"] == 1
    # Other fixed-date holidays with a day number.
    assert planner_parser.parse_rules("国庆2-3号去西安", date(2026, 12, 27), destination_names=["西安"])["constraints"]["start_date"] == "2027-10-02"
    # Negative clause "不爬山" must not be treated as a positive 自然风光 interest.
    c_neg = planner_parser.parse_rules("一家三口周末去上海，不去博物馆，不爬山", date(2026, 12, 27), destination_names=["上海"])["constraints"]
    assert "自然风光" not in c_neg["interests"]


def test_parse_requirements_with_llm_merge_and_no_budget_inference(client, monkeypatch):
    import asyncio
    import json as _json

    from app.services import llm

    captured: dict = {}

    def fake_resolve(ctx, fn):
        return [{"id": 1, "name": "mock"}] if fn == "requirement_parsing" else []

    async def fake_chat(ctx, fn, messages, **kw):
        captured["system"] = messages[0]["content"]
        return {
            "content": _json.dumps({
                "destination": "杭州", "days": 3, "start_date": None, "travelers_count": 4,
                "budget_per_person": 1500, "budget_total": 6000, "interests": ["美食"], "avoid": [],
                "transport": "public_transit", "pace": "moderate", "must_visit": [], "dietary": "", "notes": "",
            }, ensure_ascii=False),
            "model_name": "mock", "upstream_model": "mock",
        }

    monkeypatch.setattr(llm, "resolve_models", fake_resolve)
    monkeypatch.setattr(llm, "chat_with_fallback", fake_chat)
    ctx = client.app.state.ctx
    res = asyncio.run(planner_parser.parse_requirements(ctx, "我和三个朋友去杭州玩三天，人均1500元", today=date(2026, 12, 27), destination_names=["杭州"]))
    assert res["llm_used"] is True and res["method"] == "rules+llm"
    # Prompt formatting must not crash on JSON braces and must contain parsed date context.
    assert "今天是 2026-12-27（周日）" in captured["system"] and "输出字段" in captured["system"]
    assert res["constraints"]["travelers_count"] == 4 and res["constraints"]["budget_per_person"] == 1500.0
    # LLM-inferred total (4 x 1500 = 6000) must not be injected alongside an explicit per-person budget.
    assert res["constraints"]["budget_total"] is None


def test_planning_engine_direct_bundle(client, admin):
    """Direct engine check for budget math, opening-weekday guard and avoidance."""
    from app.context import AppContext  # noqa: F401
    from app.services import destination_service

    # Use the API's destination bundle via the test client app context
    resp = client.get("/api/destinations", headers=admin["headers"])
    hz = next(d for d in resp.json()["destinations"] if d["name"] == "杭州")
    bundle = client.get(f"/api/destinations/{hz['id']}", headers=admin["headers"]).json()
    # Closed-Monday museums: start Monday 2027-01-04
    c = planner_parser.parse_rules(SAMPLE_PROMPT, date(2026, 12, 27), destination_names=["杭州"])["constraints"]
    c["start_date"] = "2027-01-04"
    plan = planner_engine.build_scheme_plan(bundle, c, "A")
    closed = {p["name"]: p.get("closed_weekday") for p in bundle["pois"] if p.get("closed_weekday") is not None}
    monday_items = [i["title"] for d in plan["itinerary"]["days"] if d["date"] == "2027-01-04" for i in d["items"] if i["type"] == "attraction"]
    for name in monday_items:
        assert closed.get(name) != 0, f"{name} is closed on Monday but was scheduled"
    assert all("河坊街" not in d["title"] for d in plan["itinerary"]["days"])
    all_titles = [i["title"] for d in plan["itinerary"]["days"] for i in d["items"] if i["type"] == "attraction"]
    assert "河坊街与清河坊历史街区" not in all_titles
    b = plan["budget"]
    assert abs(b["estimated_total"] - sum(b["total"][k] for k in ("transport", "accommodation", "food", "tickets", "entertainment", "shopping", "other"))) < 0.05
    assert abs(b["estimated_per_person"] * b["travelers_count"] - b["estimated_total"]) < 1.0
    for d in plan["itinerary"]["days"]:
        for item in d["items"]:
            if item["type"] == "attraction" and item.get("slot") != "evening":
                assert item["time"] <= "18:00", f"daytime attraction scheduled too late: {item['title']} at {item['time']}"
    # Must-visit is honoured
    c_must = dict(c)
    c_must["start_date"] = "2027-01-05"
    c_must["must_visit"] = ["六和塔"]
    plan_must = planner_engine.build_scheme_plan(bundle, c_must, "B")
    titles = [i["title"] for d in plan_must["itinerary"]["days"] for i in d["items"] if i["type"] == "attraction"]
    assert any("六和塔" in t for t in titles)


def test_generate_trip_api(client, admin, fake_weather):
    trip = create_trip(client, admin["headers"])
    assert trip["title"].startswith("杭州")
    plans = trip["plans"]
    assert [p["code"] for p in plans] == ["A", "B", "C"]
    assert len({p["name"] for p in plans}) == 3
    for p in plans:
        assert len(p["itinerary"]["days"]) == 3
        assert p["total_score"] > 0
        assert p["budget"]["estimated_per_person"] <= 1500, p["budget"]["estimated_per_person"]
        assert p["budget"]["within_budget"] is True
        assert p["budget"]["travelers_count"] == 4
        assert len(p["notes"]) >= 4
        for d in p["itinerary"]["days"]:
            assert d["weekday"] in ("周五", "周六", "周日")
            assert any(i["type"] == "attraction" for i in d["items"])
            assert any(i["type"] == "meal" and i["meal"] == "lunch" for i in d["items"])
            assert any(i["type"] == "meal" and i["meal"] == "dinner" for i in d["items"])
    # schemes should not be identical
    signatures = {tuple(i["title"] for d in p["itinerary"]["days"] for i in d["items"] if i["type"] == "attraction") for p in plans}
    assert len(signatures) >= 2
    selected = trip["selected_plan_id"]
    assert selected in [p["id"] for p in plans]
    assert trip["generation"]["ai_enhanced"] is False
    assert any("天气" in w or "日期" in w or "节假日" in w for w in trip["generation"]["warnings"] + [trip["title"]])


def test_plan_lifecycle_and_permissions(client, admin, member, fake_weather):
    trip = create_trip(client, admin["headers"])
    tid = trip["id"]
    plans = trip["plans"]
    plan = plans[0]
    # select plan
    r = client.post(f"/api/trips/{tid}/select-plan", headers=admin["headers"], json={"plan_id": plans[1]["id"]})
    assert r.status_code == 200 and r.json()["selected_plan_id"] == plans[1]["id"]
    # update plan notes/duration then replan
    itin = plan["itinerary"]
    day = itin["days"][0]
    attr = next(i for i in day["items"] if i["type"] == "attraction")
    attr["duration_min"] = 45
    attr["notes"] = "测试备注"
    r = client.put(f"/api/trips/{tid}/plans/{plan['id']}", headers=admin["headers"], json={"itinerary": itin})
    assert r.status_code == 200, r.text
    saved = r.json()["plan"]
    saved_attr = next(i for i in saved["itinerary"]["days"][0]["items"] if i.get("poi_id") == attr.get("poi_id"))
    assert saved_attr["duration_min"] == 45 and saved_attr["notes"] == "测试备注"
    # replan day with different start time and transport
    r = client.post(f"/api/trips/{tid}/plans/{plan['id']}/replan", headers=admin["headers"], json={"day": 1, "mode": "rideshare", "start_time": "10:30"})
    assert r.status_code == 200, r.text
    rp = r.json()["plan"]
    assert rp["itinerary"]["days"][0]["start_time"] == "10:30"
    assert rp["itinerary"]["transport_mode"] == "rideshare"
    assert rp["budget"]["total"]["transport"] > 0
    # manual reorder within a day is preserved when replan uses preserve_order=true
    import copy as _copy
    itin_manual = _copy.deepcopy(rp["itinerary"])
    day2_items = next(d for d in itin_manual["days"] if d["day"] == 2)["items"]
    attr_positions = [idx for idx, i in enumerate(day2_items) if i["type"] == "attraction" and i.get("slot") != "evening"]
    if len(attr_positions) >= 2:
        reversed_items = [day2_items[idx] for idx in attr_positions][::-1]
        for idx, it in zip(attr_positions, reversed_items):
            day2_items[idx] = it
        expected_order = [it.get("poi_id") for it in reversed_items]
        r_put = client.put(f"/api/trips/{tid}/plans/{plan['id']}", headers=admin["headers"], json={"itinerary": itin_manual})
        assert r_put.status_code == 200, r_put.text
        r_order = client.post(f"/api/trips/{tid}/plans/{plan['id']}/replan", headers=admin["headers"], json={"day": 2, "preserve_order": True})
        assert r_order.status_code == 200, r_order.text
        d2_after = next(d for d in r_order.json()["plan"]["itinerary"]["days"] if d["day"] == 2)
        actual_order = [i.get("poi_id") for i in d2_after["items"] if i["type"] == "attraction" and i.get("slot") != "evening"]
        assert actual_order == expected_order
        rp = r_order.json()["plan"]
    # add POI (pick one not already in plan)
    dest = client.get(f"/api/destinations/{trip['destination_id']}", headers=admin["headers"]).json()
    used = {i.get("poi_id") for d in rp["itinerary"]["days"] for i in d["items"] if i["type"] == "attraction"}
    unused = next(p for p in dest["pois"] if p["id"] not in used)
    r = client.post(f"/api/trips/{tid}/plans/{plan['id']}/items", headers=admin["headers"], json={"day": 2, "poi_id": unused["id"]})
    assert r.status_code == 200, r.text
    added_titles = [i["title"] for d in r.json()["plan"]["itinerary"]["days"] if d["day"] == 2 for i in d["items"] if i["type"] == "attraction"]
    assert unused["name"] in added_titles
    # duplicate POI is rejected even on another day
    r_dup = client.post(f"/api/trips/{tid}/plans/{plan['id']}/items", headers=admin["headers"], json={"day": 3, "poi_id": unused["id"]})
    assert r_dup.status_code == 409
    # replace meal
    food = dest["foods"][0]
    r = client.put(f"/api/trips/{tid}/plans/{plan['id']}/meals", headers=admin["headers"], json={"day": 1, "meal": "dinner", "food_id": food["id"]})
    assert r.status_code == 200, r.text
    dinner = next(i for i in r.json()["plan"]["itinerary"]["days"][0]["items"] if i["type"] == "meal" and i["meal"] == "dinner")
    assert food["name"] in dinner["title"]
    # fuse two plans
    r = client.post(f"/api/trips/{tid}/fuse", headers=admin["headers"], json={"plan_ids": [plans[0]["id"], plans[2]["id"]]})
    assert r.status_code == 200, r.text
    fused = r.json()["plan"]
    assert fused["code"] == "F" and fused["name"].startswith("融合方案")
    assert len(fused["itinerary"]["days"]) == 3
    assert fused["budget"]["estimated_total"] > 0
    # all-day duplicate check after fusion
    seen = []
    for d in fused["itinerary"]["days"]:
        for i in d["items"]:
            if i["type"] == "attraction":
                assert i["poi_id"] not in seen, f"duplicate POI {i['title']} in fused plan"
                seen.append(i["poi_id"])
    # member cannot see trip before collaboration
    assert client.get(f"/api/trips/{tid}", headers=member["headers"]).status_code == 404
    # add viewer collaborator
    r = client.post(f"/api/trips/{tid}/members", headers=admin["headers"], json={"username": "member", "role": "viewer"})
    assert r.status_code == 200
    assert client.get(f"/api/trips/{tid}", headers=member["headers"]).status_code == 200
    r = client.put(f"/api/trips/{tid}/plans/{plan['id']}", headers=member["headers"], json={"itinerary": itin})
    assert r.status_code == 403
    # upgrade to editor
    client.post(f"/api/trips/{tid}/members", headers=admin["headers"], json={"username": "member", "role": "editor"})
    r = client.put(f"/api/trips/{tid}", headers=member["headers"], json={"title": "协作修改后的标题"})
    assert r.status_code == 200 and r.json()["title"] == "协作修改后的标题"
    # member cannot delete (owner only)
    assert client.delete(f"/api/trips/{tid}", headers=member["headers"]).status_code == 403
    assert client.delete(f"/api/trips/{tid}", headers=admin["headers"]).status_code == 200
    assert client.get(f"/api/trips/{tid}", headers=admin["headers"]).status_code == 404
