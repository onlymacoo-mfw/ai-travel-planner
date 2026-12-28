"""Natural-language travel requirement parsing (rules first, optional LLM refinement)."""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any

from . import llm

logger = logging.getLogger(__name__)

WEEKDAYS_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

EXTRA_CITIES = [
    "青岛", "大连", "三亚", "昆明", "大理", "丽江", "香格里拉", "西双版纳", "腾冲", "桂林", "阳朔",
    "广州", "深圳", "珠海", "汕头", "潮州", "佛山", "顺德", "武汉", "天津", "哈尔滨", "长春", "沈阳",
    "郑州", "济南", "洛阳", "开封", "太原", "平遥", "敦煌", "兰州", "西宁", "拉萨", "乌鲁木齐", "喀什",
    "呼和浩特", "呼伦贝尔", "贵阳", "遵义", "张家界", "凤凰", "南昌", "景德镇", "婺源", "黄山", "宏村",
    "福州", "泉州", "武夷山", "南宁", "北海", "海口", "万宁", "无锡", "扬州", "常州", "镇江", "绍兴",
    "宁波", "舟山", "温州", "嘉兴", "乌镇", "都江堰", "乐山", "峨眉山", "九寨沟", "稻城", "亚丁",
    "秦皇岛", "北戴河", "承德", "大同", "延安", "银川", "中卫", "伊犁", "阿勒泰", "呼伦湖",
]

ALLOWED_TRANSPORTS = ["public_transit", "walking", "driving", "rideshare", "bicycle", "mixed"]
TRANSPORT_LABELS = {
    "public_transit": "公交/地铁",
    "walking": "步行",
    "driving": "自驾",
    "rideshare": "打车",
    "bicycle": "骑行",
    "mixed": "智能混搭",
}
PACE_LABELS = {"relaxed": "轻松", "moderate": "适中", "intense": "紧凑"}

INTEREST_KEYWORDS: dict[str, list[str]] = {
    "美食": ["美食", "好吃", "小吃", "特色菜", "当地菜", "吃的", "探店", "苍蝇馆子"],
    "历史人文": ["历史", "文化", "古迹", "人文", "古镇", "古城", "寺庙", "书院", "遗迹"],
    "自然风光": ["自然", "山水", "风景", "湖泊", "湖景", "湖边", "湖畔", "游湖", "环湖", "湖光", "看海", "海边", "湿地", "徒步", "爬山", "山景"],
    "博物馆": ["博物馆", "展览", "美术馆", "文物", "纪念馆"],
    "摄影": ["拍照", "摄影", "出片", "打卡"],
    "亲子": ["亲子", "孩子", "小孩", "宝宝", "儿童", "遛娃"],
    "夜游": ["夜景", "夜游", "夜市", "晚上逛"],
    "购物": ["购物", "逛街", "商场", "买买买"],
    "艺术": ["艺术", "设计", "文创", "画廊"],
    "本地体验": ["当地特色", "本地", "市井", "小众", "烟火气", "深度游", "深度体验", "当地人"],
    "休闲": ["休闲", "度假", "慢生活", "放松", "躺平", "发呆", "喝茶"],
    "建筑": ["建筑", "园林", "民居"],
    "主题乐园": ["游乐园", "迪士尼", "乐园", "环球影城"],
    "宗教": ["祈福", "宗教", "佛教", "道教", "教堂"],
}

INTEREST_TAG_ALIASES: dict[str, list[str]] = {
    "历史人文": ["历史", "人文", "历史街区", "宗教", "古镇", "世界遗产", "近代史"],
    "自然风光": ["自然", "海景", "山景", "公园", "运河", "湿地"],
    "博物馆": ["博物馆"],
    "摄影": ["摄影"],
    "亲子": ["亲子"],
    "夜游": ["夜游"],
    "购物": ["购物", "商业"],
    "艺术": ["艺术", "文化"],
    "本地体验": ["本地", "小众", "市井", "街区", "城市公园", "美食"],
    "休闲": ["休闲", "公园", "园林", "骑行"],
    "建筑": ["建筑", "园林", "历史街区"],
    "主题乐园": ["主题乐园", "娱乐"],
    "宗教": ["宗教"],
    "美食": ["美食", "街区"],
}

AVOID_KEYWORDS: dict[str, list[str]] = {
    "商业化": ["商业化", "太商业", "过度商业"],
    "网红": ["网红", "打卡店"],
    "拥挤": ["人太多", "人挤人", "太挤", "人山人海", "不想挤", "人多的地方", "拥挤"],
    "爬山": ["爬山", "登山", "爬坡"],
    "购物": ["购物", "逛商场", "买东西"],
    "博物馆": ["博物馆", "看展"],
    "长距离步行": ["走太多路", "走路太多", "走很多路", "太费脚", "暴走", "长距离步行"],
    "早起": ["早起", "太早出发"],
    "辣": ["吃辣", "辣的"],
}


def cn_to_int(text: str) -> int | None:
    text = text.strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if "十" in text:
        left, _, right = text.partition("十")
        tens = CN_DIGITS.get(left, 1) if left else 1
        ones = CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    if len(text) == 1 and text in CN_DIGITS:
        return CN_DIGITS[text]
    return None


def _next_holiday(name: str, today: date) -> date | None:
    if name == "元旦":
        target = date(today.year, 1, 1)
        return target if target >= today else date(today.year + 1, 1, 1)
    if name in ("国庆", "国庆节"):
        target = date(today.year, 10, 1)
        return target if target >= today else date(today.year + 1, 10, 1)
    if name in ("五一", "劳动节"):
        target = date(today.year, 5, 1)
        return target if target >= today else date(today.year + 1, 5, 1)
    if name == "春节":
        for y, m, d in [(2026, 2, 17), (2027, 2, 6), (2028, 1, 26), (2029, 2, 13), (2030, 2, 3), (2031, 1, 23)]:
            target = date(y, m, d)
            if target >= today:
                return target
    return None


def parse_start_date(text: str, today: date) -> tuple[str | None, str]:
    """Return (iso_date, source_label)."""
    m = re.search(r"(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*[日号]?", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat(), "explicit"
        except ValueError:
            pass
    m = re.search(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", text)
    if m:
        try:
            target = date(today.year, int(m.group(1)), int(m.group(2)))
            if target < today:
                target = date(today.year + 1, int(m.group(1)), int(m.group(2)))
            return target.isoformat(), "month_day"
        except ValueError:
            pass
    # "元旦2-3号" / "国庆 2 号" — a holiday keyword followed by day-of-month picks that day instead of the holiday's first day.
    m = re.search(
        r"(元旦|国庆节|国庆|劳动节|五一|春节)\s*(?:假期|放假|期间)?\s*(?:的)?\s*"
        r"(?:(\d{1,2})\s*[-—–~～到至]\s*(\d{1,2})\s*[日号]|(\d{1,2})\s*[日号])",
        text,
    )
    if m:
        name = m.group(1)
        day_raw = m.group(2) or m.group(4)
        holiday = _next_holiday(name, today)
        if holiday and day_raw and name != "春节":
            try:
                target = date(holiday.year, holiday.month, int(day_raw))
                if target >= today:
                    return target.isoformat(), f"holiday:{name}"
            except ValueError:
                pass
    for name in ("元旦", "春节", "国庆节", "国庆", "劳动节", "五一"):
        if name in text:
            target = _next_holiday(name, today)
            if target:
                return target.isoformat(), f"holiday:{name}"
    if "周末" in text:
        days_ahead = (5 - today.weekday()) % 7
        target = today + timedelta(days=days_ahead)
        return target.isoformat(), "weekend"
    for kw, offset in (("后天", 2), ("明天", 1), ("今天", 0)):
        if kw in text:
            return (today + timedelta(days=offset)).isoformat(), kw
    return None, ""


def parse_days(text: str) -> int | None:
    if re.search(r"周末", text) and not re.search(r"[一二两三四五六七八九十\d]+\s*天", text):
        return 2
    if re.search(r"一周|一个星期|一整周", text):
        return 7
    # Remove phrases that reference a day index rather than a duration.
    cleaned = re.sub(r"第[一二三四五六七八九十\d]+天", " ", text)
    cleaned = re.sub(r"(?:每|全|半|明|今|后|改|前|当|次)天", " ", cleaned)
    m = re.search(r"(?<![第每全半明今后改前当次])(\d+|[一二两三四五六七八九十]+)\s*天", cleaned)
    if m:
        n = cn_to_int(m.group(1))
        if n and 1 <= n <= 30:
            return n
    m = re.search(r"(\d+|[一二两三四五六七八九十]+)\s*日游", cleaned)
    if m:
        n = cn_to_int(m.group(1))
        if n and 1 <= n <= 30:
            return n
    return None


def parse_group(text: str) -> dict[str, Any]:
    total: int | None = None
    children = 0
    elderly = 0
    group_type = "solo"
    num = r"(?:\d+|[一二两三四五六七八九十]+)"

    # "我和我儿子/女儿" — self plus one family member (not "我和三个朋友").
    m_self_child = re.search(r"我(?:和|跟|与|同)我?(儿子|女儿)", text)
    if m_self_child:
        total = 2
        children = 1
        group_type = "family"

    m = re.search(rf"我(?:和|跟|与|同)({num})(?:个|位|名)?(?:朋友|同学|同事)", text)
    if not m:
        # "我准备元旦和三个朋友去…" — the pronoun and "和…朋友" are in the same clause.
        m = re.search(rf"我[^。；;，,\n]{{0,14}}?(?:和|跟|与)({num})(?:个|位|名)?(?:朋友|同学|同事)", text)
    if m and total is None:
        n = cn_to_int(m.group(1))
        if n:
            total = 1 + n
            group_type = "friends"
    m2 = re.search(rf"我们\s*({num})\s*(?:个|位|名)?\s*(?:人|朋友|同学|同事)?", text)
    if m2 and total is None:
        n = cn_to_int(m2.group(1))
        if n:
            total = n
            group_type = "friends" if n > 1 else "solo"
    m3 = re.search(rf"一家\s*({num})\s*口", text)
    if m3:
        n = cn_to_int(m3.group(1))
        if n:
            if m_self_child and total is not None:
                # "我和我儿子；儿子同学一家三口" is two groups (add), while
                # "我和我儿子一家三口" describes the same group (do not double count).
                between = text[m_self_child.end():m3.start()]
                total = total + n if re.search(r"[；;。\n、]", between) else max(total, n)
            else:
                total = n
            group_type = "family"
    m_schoolmate = re.search(r"(?:儿子|女儿)(?:的)?(?:同学|朋友)", text)
    if m_schoolmate:
        # e.g. "儿子同学一家三口": the classmate is one of the children.
        children += 1
    if re.search(r"情侣|夫妻|二人世界|两口子|小两口", text):
        total = total or 2
        group_type = "couple"
    if re.search(r"独自|一个人去|单人|solo", text, re.IGNORECASE):
        if total is None:
            total = 1
            group_type = "solo"
    m4 = re.search(rf"(?<!每)({num})\s*(?:个|位|名)?\s*(?:人|朋友|同学|同事)(?!均)", text)
    if m4:
        n = cn_to_int(m4.group(1))
        if n and total is None:
            total = n
            if group_type == "solo":
                group_type = "friends" if n > 1 else "solo"

    m_child = re.search(rf"(?:带|有|还有)\s*({num})?\s*(?:个|位|名)?\s*(?:孩子|小孩|宝宝|儿童|娃)", text)
    if m_child:
        n = cn_to_int(m_child.group(1) or "一") or 1
        children = min(n, 6)
    m_eld = re.search(r"(?:带|和|与|还有)\s*(父母|爸妈|老人|长辈|爷爷|奶奶|外公|外婆)", text)
    if m_eld:
        word = m_eld.group(1)
        elderly = 2 if word in ("父母", "爸妈") else 1
        if total is None and word in ("父母", "爸妈"):
            total = 3
            group_type = "family"
    if children or elderly:
        if group_type in ("solo", "friends") and (children or elderly):
            group_type = "family"

    if total is None:
        total = 1 + children + elderly
    total = max(total, children + elderly + (0 if (children + elderly) == total else 1))
    total = max(1, min(total, 20))
    return {
        "travelers_count": total,
        "children": min(children, total - 1 if total > 1 else 0),
        "elderly": min(elderly, total),
        "group_type": group_type,
    }


def _find_destination(text: str, destination_names: list[str]) -> tuple[str | None, list[str]]:
    names = sorted(set(destination_names) | set(EXTRA_CITIES), key=len, reverse=True)
    found: list[tuple[int, str]] = []
    for name in names:
        pos = text.find(name)
        if pos >= 0 and not any(pos == p and name == n for p, n in found):
            # Avoid substring duplicates (e.g. 杭州 inside 杭州东); longer names are checked first.
            if not any(p <= pos < p + len(n) for p, n in found):
                found.append((pos, name))
    found.sort(key=lambda x: x[0])
    if found:
        return found[0][1], [n for _, n in found]
    m = re.search(r"(?:去|到|在|游|飞往|前往)\s*([\u4e00-\u9fa5]{2,5}?)(?:玩|旅游|旅行|度假|自由行|逛|待|呆|，|。|,|\s|$)", text)
    if m:
        return m.group(1), [m.group(1)]
    return None, []


def parse_budget(text: str) -> dict[str, Any]:
    normalized = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    per_person: float | None = None
    total: float | None = None
    num = r"(\d+(?:\.\d+)?)"
    patterns_person = [
        rf"(?:人均|每人|每位|每个人|一个人)\s*(?:预算|花费|大概|约|控制在|不超过|最多|控制在)?\s*{num}\s*(?:元|块|rmb|RMB)?",
        rf"预算\s*(?:每人|人均|每位)\s*(?:约|大概|控制在|不超过)?\s*{num}\s*(?:元|块)?",
        rf"{num}\s*(?:元|块)?\s*(?:/人|每人|人均)",
    ]
    for pat in patterns_person:
        m = re.search(pat, normalized)
        if m:
            per_person = float(m.group(1))
            break
    if per_person is None:
        m = re.search(rf"(?:总预算|总共|一共|总计|合计)\s*(?:预算|约|大概)?\s*{num}\s*(?:元|块)?", normalized)
        if not m:
            m = re.search(rf"预算\s*(?:约|大概|控制在|不超过)?\s*{num}\s*(?:元|块)?", normalized)
        if m:
            total = float(m.group(1))
    return {"budget_per_person": per_person, "budget_total": total}


def parse_rules(text: str, today: date | None = None, *, destination_names: list[str] | None = None, dest_pois: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    today = today or date.today()
    raw = (text or "").strip()
    warnings: list[str] = []
    parsed_fields: list[str] = []

    destination, mentioned_cities = _find_destination(raw, destination_names or [])
    if destination:
        parsed_fields.append("destination")
        if len(mentioned_cities) > 1:
            warnings.append(f"识别到多个城市（{'、'.join(mentioned_cities[:3])}），V1.0 每次规划一个目的地，已选择先提到的“{destination}”。")

    start_date, date_source = parse_start_date(raw, today)
    if start_date:
        parsed_fields.append("start_date")
        if date_source.startswith("holiday:"):
            warnings.append(f"按输入的节假日/日期推算出发日期为 {start_date}，具体放假安排请以国务院办公厅公告为准。")

    days = parse_days(raw)
    if days:
        parsed_fields.append("days")

    group = parse_group(raw)
    if group["travelers_count"] > 1 or re.search(r"独自|一个人|单人|solo", raw, re.IGNORECASE):
        parsed_fields.append("travelers_count")

    budget = parse_budget(raw)
    if budget["budget_per_person"] is not None:
        parsed_fields.append("budget_per_person")
    if budget["budget_total"] is not None:
        parsed_fields.append("budget_total")

    # Negative clauses should not contribute positive interests/transport.
    positive_text = re.sub(r"(?:不想|不要|不去|别去|避免|拒绝|讨厌|不要太|不太喜欢|不喜欢|不(?:想|要|去)?(?:爬山|登山|购物|逛商场|看展|吃辣))[^。；;，,\n]*", " ", raw)
    interests: list[str] = []
    for label, keywords in INTEREST_KEYWORDS.items():
        if any(k in positive_text for k in keywords):
            interests.append(label)
    if interests:
        parsed_fields.append("interests")

    avoid: list[str] = []
    negative_clause = re.search(
        r"(?:不想|不要|不去|别去|避免|拒绝|讨厌|不要太|不太喜欢|不喜欢|太|过于)([^。；;，,\n]{0,16})", raw
    )
    for clause in re.findall(r"(?:不想|不要|不去|别去|避免|拒绝|讨厌|不要太|不太喜欢|不喜欢)([^。；;，,\n]*)", raw):
        for label, keywords in AVOID_KEYWORDS.items():
            if any(k in clause for k in keywords) and label not in avoid:
                avoid.append(label)
    for label in ("商业化", "网红"):
        if label in positive_text and re.search(rf"(?:太|很|过于|比较){label}|{label}(?:景点)?(?:太多|太重|严重)", raw):
            if label not in avoid:
                avoid.append(label)
    if re.search(r"(?:人少|清静|安静|不要人多|不想挤)", raw) and "拥挤" not in avoid:
        avoid.append("拥挤")
    if re.search(r"不想走太多路|不要(?:每天)?走太多|别走太多|少走路|不想多走路|不要太累|别太累|不想太累|不费脚", raw):
        if "长距离步行" not in avoid:
            avoid.append("长距离步行")
    if re.search(r"不(?:想)?爬山|不想登山|不要爬山", raw):
        if "爬山" not in avoid:
            avoid.append("爬山")
    if avoid:
        parsed_fields.append("avoid")

    pace = "moderate"
    if re.search(r"轻松|休闲|不累|不要太累|别太累|不想走太多路|不要(?:每天)?走太多|别走太多|慢慢|慢节奏|躺平|宽松|少走路|悠闲|养老", raw):
        pace = "relaxed"
        parsed_fields.append("pace")
    if re.search(r"特种兵|紧凑|尽可能多|打卡多|暴走|多去几个|高强度|满满当当", raw):
        pace = "intense"
        parsed_fields.append("pace")

    transport = "public_transit"
    if re.search(r"自驾|开车|租车|驾车", positive_text):
        transport = "driving"
    elif re.search(r"打车|网约车|出租车|滴滴|叫车", positive_text):
        transport = "rideshare"
    elif re.search(r"骑行|自行车|骑车", positive_text):
        transport = "bicycle"
    elif re.search(r"步行|走路|徒步", positive_text):
        transport = "walking"
    elif re.search(r"公交|地铁|公共交通", positive_text):
        transport = "public_transit"
    elif re.search(r"混搭|都行|随便|不限|结合", positive_text):
        transport = "mixed"
    if transport != "public_transit" or re.search(r"公交|地铁|公共交通", positive_text):
        parsed_fields.append("transport")

    origin = ""
    m_origin = re.search(r"从([\u4e00-\u9fa5]{2,8}?)(?:出发|过去|飞|坐高铁|坐火车|坐飞机)", raw)
    if m_origin:
        candidate = m_origin.group(1)
        if candidate != destination:
            origin = candidate
            parsed_fields.append("origin")

    dietary = ""
    dietary_patterns = [
        (r"不吃辣|不能吃辣|忌辣|不要辣", "不吃辣，请点餐时说明微辣或不辣"),
        (r"清淡", "口味清淡，少油少辣"),
        (r"素食|吃素", "素食"),
        (r"清真", "清真饮食"),
        (r"海鲜过敏", "海鲜过敏，避免海鲜类餐食"),
        (r"不吃海鲜", "不吃海鲜"),
    ]
    for pat, note in dietary_patterns:
        if re.search(pat, raw):
            dietary = (dietary + "；" + note).strip("；")
    if dietary:
        parsed_fields.append("dietary")

    must_visit: list[str] = []
    for poi in dest_pois or []:
        name = poi.get("name", "")
        if name and name in raw:
            if name not in must_visit:
                must_visit.append(name)
    if must_visit:
        parsed_fields.append("must_visit")

    notes_parts: list[str] = []
    m_stay = re.search(r"(?:住在|住宿|入住)\s*[:：]?\s*([^；;。\n]+)", raw)
    if m_stay and m_stay.group(1).strip():
        notes_parts.append(f"住宿：{m_stay.group(1).strip()}")
    m_prepaid = re.search(r"[^；;。\n]*(?:不计入预算|不计预算|不算预算|不纳入预算)[^；;。\n]*", raw)
    if m_prepaid and m_prepaid.group(0).strip():
        notes_parts.append(m_prepaid.group(0).strip())
    notes = "；".join(dict.fromkeys(notes_parts))[:300]
    if notes:
        parsed_fields.append("notes")

    constraints: dict[str, Any] = {
        "destination": destination,
        "days": days or 3,
        "start_date": start_date,
        "travelers_count": group["travelers_count"],
        "children": group["children"],
        "elderly": group["elderly"],
        "group_type": group["group_type"],
        "budget_per_person": budget["budget_per_person"],
        "budget_total": budget["budget_total"],
        "interests": interests,
        "avoid": avoid,
        "transport": transport,
        "pace": pace,
        "origin": origin,
        "must_visit": must_visit,
        "dietary": dietary,
        "notes": notes,
        "intercity_budget_per_person": 0,
        "budget_style": "balanced",
    }
    if re.search(r"穷游|省钱|预算有限|经济|性价比", raw):
        constraints["budget_style"] = "budget"
    elif re.search(r"豪华|高端|奢华|不差钱", raw):
        constraints["budget_style"] = "premium"

    missing: list[str] = []
    if not destination:
        missing.append("destination")
    if not start_date:
        missing.append("start_date")
    if "days" not in parsed_fields:
        missing.append("days")
    if budget["budget_per_person"] is None and budget["budget_total"] is None:
        missing.append("budget")

    return {
        "constraints": constraints,
        "parsed_fields": parsed_fields,
        "missing_fields": missing,
        "warnings": warnings,
        "method": "rules",
        "raw_prompt": raw,
    }


LLM_PARSE_PROMPT = """你是旅游需求解析器。请从用户的中文需求中抽取结构化信息，只输出 JSON 对象，不要解释。
输出字段：
{
  "destination": "城市名或null",
  "days": "整数或null",
  "start_date": "YYYY-MM-DD 或 null",
  "travelers_count": "整数或null",
  "children": "整数或null",
  "elderly": "整数或null",
  "budget_per_person": "数字或null（元）",
  "budget_total": "数字或null（元）",
  "interests": ["仅限用户原文明确提到的兴趣；从 美食,历史人文,自然风光,博物馆,摄影,亲子,夜游,购物,艺术,本地体验,休闲,建筑,主题乐园,宗教 中选择；未提到输出 []"],
  "avoid": ["仅限用户原文明确提到的忌好；从 商业化,网红,拥挤,爬山,购物,博物馆,长距离步行,早起,辣 中选择；未提到输出 []"],
  "transport": "仅限用户原文明确提到的交通方式：public_transit|walking|driving|rideshare|bicycle|mixed 之一；未提到填 null",
  "pace": "仅限用户原文明确提到的节奏：relaxed|moderate|intense 之一；未提到填 null",
  "origin": "出发城市或空字符串",
  "must_visit": ["用户明确要求去的景点名"],
  "dietary": "饮食禁忌或空字符串",
  "notes": "用户明确提到的其他要求（住宿地址、已订票、费用不计入预算等），简短；未提到填空字符串"
}
规则：不确定或用户未明确提到的字段填 null（列表填 []）；除 destination 外，不要根据目的地、常规攻略或规则初解析参考猜测 interests、transport、pace；不要编造用户没说的预算、人数或日期；今天是 %TODAY%（%WEEKDAY%）。已知城市参考：%CITIES%。"""


async def parse_requirements(
    ctx: Any, text: str, *, today: date | None = None, destination_names: list[str] | None = None,
    dest_pois: list[dict[str, Any]] | None = None, use_llm: bool = True,
) -> dict[str, Any]:
    today = today or date.today()
    rules = parse_rules(text, today, destination_names=destination_names, dest_pois=dest_pois)
    result = dict(rules)
    result["llm_used"] = False
    if not use_llm or not text.strip():
        return result
    if not llm.resolve_models(ctx, "requirement_parsing"):
        return result
    city_list = list(dict.fromkeys((destination_names or []) + EXTRA_CITIES))[:60]
    prompt_text = (
        LLM_PARSE_PROMPT.replace("%TODAY%", today.isoformat())
        .replace("%WEEKDAY%", WEEKDAYS_CN[today.weekday()])
        .replace("%CITIES%", "、".join(city_list))
    )
    messages = [
        {"role": "system", "content": prompt_text},
        {"role": "user", "content": f"用户需求：{text}\n\n规则初解析参考：{rules['constraints']}"},
    ]
    try:
        out = await llm.chat_with_fallback(ctx, "requirement_parsing", messages, temperature=0.1, max_tokens=800)
        data = llm.extract_json(out["content"])
        if not isinstance(data, dict):
            raise ValueError("LLM parse output is not an object")
    except (llm.ModelError, ValueError) as exc:
        result["warnings"] = list(result["warnings"]) + [f"大模型需求解析不可用，已使用规则解析：{exc}"]
        return result

    c = result["constraints"]
    changed: list[str] = []
    if isinstance(data.get("destination"), str) and data["destination"].strip() and not c.get("destination"):
        c["destination"] = data["destination"].strip()[:12]
        changed.append("destination")
    try:
        if data.get("days") and 1 <= int(data["days"]) <= 15:
            if "days" not in result["parsed_fields"]:
                c["days"] = int(data["days"])
                changed.append("days")
    except (TypeError, ValueError):
        pass
    if isinstance(data.get("start_date"), str) and re.match(r"^20\d{2}-\d{2}-\d{2}$", data["start_date"]):
        try:
            date.fromisoformat(data["start_date"])
            if not c.get("start_date"):
                c["start_date"] = data["start_date"]
                changed.append("start_date")
        except ValueError:
            pass
    for key in ("travelers_count", "children", "elderly"):
        try:
            if data.get(key) is not None:
                val = int(data[key])
                if key == "travelers_count" and 1 <= val <= 20 and "travelers_count" not in result["parsed_fields"]:
                    c["travelers_count"] = val
                    changed.append("travelers_count")
                elif key == "children" and 0 <= val <= 8:
                    c[key] = max(c.get(key, 0), val)
                elif key == "elderly" and 0 <= val <= 8:
                    c[key] = max(c.get(key, 0), val)
        except (TypeError, ValueError):
            pass
    # Only let the LLM fill budget when rules found no budget at all; never let it
    # convert/infer between per-person and total (e.g. multiplying by group size).
    if c.get("budget_per_person") is None and c.get("budget_total") is None:
        for key in ("budget_per_person", "budget_total"):
            try:
                if data.get(key) is not None:
                    val = float(data[key])
                    if 0 < val <= 10_000_000:
                        c[key] = val
                        changed.append(key)
                        break
            except (TypeError, ValueError):
                pass
    valid_interests = set(INTEREST_KEYWORDS.keys())
    llm_interests = [x for x in data.get("interests", []) if isinstance(x, str) and x in valid_interests] if isinstance(data.get("interests"), list) else []
    if llm_interests:
        merged = list(dict.fromkeys(list(c.get("interests", [])) + llm_interests))
        if merged != c.get("interests"):
            c["interests"] = merged
            changed.append("interests")
    valid_avoid = set(AVOID_KEYWORDS.keys())
    llm_avoid = [x for x in data.get("avoid", []) if isinstance(x, str) and x in valid_avoid] if isinstance(data.get("avoid"), list) else []
    if llm_avoid:
        merged = list(dict.fromkeys(list(c.get("avoid", [])) + llm_avoid))
        if merged != c.get("avoid"):
            c["avoid"] = merged
            changed.append("avoid")
    if data.get("transport") in ALLOWED_TRANSPORTS and "transport" not in result["parsed_fields"]:
        c["transport"] = data["transport"]
        changed.append("transport")
    if data.get("pace") in PACE_LABELS and "pace" not in result["parsed_fields"]:
        c["pace"] = data["pace"]
        changed.append("pace")
    if isinstance(data.get("origin"), str) and data["origin"].strip() and not c.get("origin"):
        c["origin"] = data["origin"].strip()[:12]
        changed.append("origin")
    if isinstance(data.get("must_visit"), list):
        for name in data["must_visit"]:
            if isinstance(name, str) and name.strip() and name.strip() not in c["must_visit"]:
                c["must_visit"].append(name.strip()[:60])
    if isinstance(data.get("dietary"), str) and data["dietary"].strip() and not c.get("dietary"):
        c["dietary"] = data["dietary"].strip()[:100]
        changed.append("dietary")
    if isinstance(data.get("notes"), str) and data["notes"].strip() and not c.get("notes"):
        # Deterministic rule extraction (lodging address / prepaid exclusions) wins over LLM rewording.
        c["notes"] = data["notes"].strip()[:300]
        changed.append("notes")
    if data.get("travelers_count") and not any(k in changed for k in ("travelers_count",)):
        pass
    result["parsed_fields"] = list(dict.fromkeys(result["parsed_fields"] + changed))
    result["missing_fields"] = [f for f in result["missing_fields"] if not (f == "destination" and c.get("destination"))]
    result["method"] = "rules+llm"
    result["llm_used"] = True
    result["llm_model"] = out["model_name"]
    return result
