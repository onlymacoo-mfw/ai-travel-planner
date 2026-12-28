"""Actual expense tracking, budget comparison and group settlement."""
from __future__ import annotations

from datetime import date
from typing import Any

from ..db import now_iso
from . import planner_engine, trip_service

CATEGORIES = ["transport", "accommodation", "food", "tickets", "entertainment", "shopping", "other"]
CATEGORY_LABELS = {
    "transport": "交通", "accommodation": "住宿", "food": "餐饮", "tickets": "景点门票",
    "entertainment": "娱乐消费", "shopping": "购物", "other": "其他支出",
}


class BudgetError(RuntimeError):
    def __init__(self, message: str, *, code: str = "budget_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _expense_rows(ctx: Any, trip_id: int) -> list[dict[str, Any]]:
    import json
    conn = ctx.db.connect()
    try:
        rows = conn.execute("SELECT * FROM expenses WHERE trip_id = ? ORDER BY spent_at DESC, id DESC", (trip_id,)).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["participants"] = json.loads(d.get("participants") or "[]")
        except json.JSONDecodeError:
            d["participants"] = []
        out.append(d)
    return out


def _compute_settlement(expenses: list[dict[str, Any]], default_names: list[str]) -> dict[str, Any]:
    paid: dict[str, float] = {}
    owed: dict[str, float] = {}
    for exp in expenses:
        amount = float(exp.get("amount") or 0)
        payer = str(exp.get("payer") or "未指定").strip() or "未指定"
        paid[payer] = paid.get(payer, 0.0) + amount
        participants = exp.get("participants") or []
        if isinstance(participants, list) and participants:
            names = [str(x).strip() for x in participants if str(x).strip()]
        elif default_names:
            names = list(default_names)
        else:
            names = [payer]
        if not names:
            names = [payer]
        share = amount / len(names)
        for name in names:
            owed[name] = owed.get(name, 0.0) + share
    names_set = sorted(set(paid) | set(owed) | set(default_names))
    balances = {n: round(paid.get(n, 0.0) - owed.get(n, 0.0), 2) for n in names_set}
    creditors = sorted([[n, v] for n, v in balances.items() if v > 0.009], key=lambda x: -x[1])
    debtors = sorted([[n, -v] for n, v in balances.items() if v < -0.009], key=lambda x: -x[1])
    transfers: list[dict[str, Any]] = []
    i = j = 0
    while i < len(debtors) and j < len(creditors):
        amt = min(debtors[i][1], creditors[j][1])
        if amt > 0.009:
            transfers.append({"from": debtors[i][0], "to": creditors[j][0], "amount": round(amt, 2)})
        debtors[i][1] -= amt
        creditors[j][1] -= amt
        if debtors[i][1] <= 0.009:
            i += 1
        if creditors[j][1] <= 0.009:
            j += 1
    return {
        "balances": {n: {"paid": round(paid.get(n, 0.0), 2), "owed": round(owed.get(n, 0.0), 2), "net": balances[n]} for n in names_set},
        "transfers": transfers,
    }


def get_budget_overview(ctx: Any, trip_id: int, user: dict[str, Any], plan_id: int | None = None) -> dict[str, Any]:
    detail = trip_service.get_trip_detail(ctx, trip_id, user)
    plans = detail.get("plans", [])
    plan = None
    if plan_id is not None:
        plan = next((p for p in plans if p["id"] == plan_id), None)
    if plan is None and detail.get("selected_plan_id"):
        plan = next((p for p in plans if p["id"] == detail["selected_plan_id"]), None)
    if plan is None and plans:
        plan = plans[0]
    expenses = _expense_rows(ctx, trip_id)
    member_names = [str(x).strip() for x in (detail.get("travelers") or {}).get("member_names", []) if str(x).strip()]
    count = int((detail.get("travelers") or {}).get("count") or 1)
    if not member_names:
        member_names = [f"同行人{i + 1}" for i in range(count)]

    planned_total = (plan or {}).get("budget", {}).get("total", {}) if plan else {}
    planned_per = (plan or {}).get("budget", {}).get("per_person", {}) if plan else {}
    actual_by_cat = {c: 0.0 for c in CATEGORIES}
    for exp in expenses:
        cat = exp.get("category") if exp.get("category") in CATEGORIES else "other"
        actual_by_cat[cat] = round(actual_by_cat.get(cat, 0.0) + float(exp.get("amount") or 0), 2)
    actual_total = round(sum(float(e.get("amount") or 0) for e in expenses), 2)
    comparison = []
    for cat in CATEGORIES:
        planned = float(planned_total.get(cat) or 0)
        actual = actual_by_cat[cat]
        comparison.append({
            "category": cat, "label": CATEGORY_LABELS[cat], "planned": round(planned, 2), "actual": actual,
            "remaining": round(planned - actual, 2),
            "over": round(max(0.0, actual - planned), 2),
        })
    planned_grand = float(planned_total.get("total") or 0)
    return {
        "trip_id": trip_id,
        "plan_id": plan.get("id") if plan else None,
        "plan_name": plan.get("name") if plan else None,
        "estimated": {
            "total": planned_grand, "per_person": float(planned_per.get("total") or 0),
            "by_category": {c: float(planned_total.get(c) or 0) for c in CATEGORIES},
        },
        "actual": {
            "total": actual_total, "per_person": round(actual_total / max(1, count), 2), "by_category": actual_by_cat,
            "count": len(expenses), "remaining": round(planned_grand - actual_total, 2) if planned_grand else None,
            "over_budget": bool(planned_grand and actual_total > planned_grand),
        },
        "comparison": comparison,
        "expenses": expenses,
        "settlement": _compute_settlement(expenses, member_names),
        "member_names": member_names,
        "categories": [{"key": c, "label": CATEGORY_LABELS[c]} for c in CATEGORIES],
    }


def add_expense(ctx: Any, trip_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    _, role = trip_service.get_trip_access(ctx, trip_id, user)
    if role not in ("owner", "editor"):
        raise BudgetError("没有编辑该行程的权限", code="forbidden", status=403)
    category = payload.get("category") if payload.get("category") in CATEGORIES else "other"
    title = str(payload.get("title") or "").strip()[:80]
    if not title:
        raise BudgetError("请填写消费项目名称", code="validation_error", status=422)
    try:
        amount = float(payload.get("amount"))
    except (TypeError, ValueError):
        raise BudgetError("金额格式不正确", code="validation_error", status=422)
    if not (0 < amount <= 10_000_000):
        raise BudgetError("金额必须大于 0 且不超过 1000 万", code="validation_error", status=422)
    payer = str(payload.get("payer") or user.get("display_name") or user.get("username") or "").strip()[:40]
    raw_parts = payload.get("participants") or []
    if isinstance(raw_parts, str):
        import re
        raw_parts = [p.strip() for p in re.split(r"[,，、]", raw_parts) if p.strip()]
    participants = [str(p).strip()[:40] for p in raw_parts if str(p).strip()][:20] if isinstance(raw_parts, list) else []
    spent_at = str(payload.get("spent_at") or date.today().isoformat())
    try:
        date.fromisoformat(spent_at)
    except ValueError:
        spent_at = date.today().isoformat()
    note = str(payload.get("note") or "").strip()[:300]
    plan_id = payload.get("plan_id")
    try:
        plan_id = int(plan_id) if plan_id not in (None, "") else None
    except (TypeError, ValueError):
        plan_id = None
    conn = ctx.db.connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO expenses (trip_id, plan_id, category, title, amount, payer, participants, note, spent_at, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (trip_id, plan_id, category, title, round(amount, 2), payer, __import__("json").dumps(participants, ensure_ascii=False), note, spent_at, user["id"], now_iso()),
        )
        conn.execute("UPDATE trips SET updated_at = ? WHERE id = ?", (now_iso(), trip_id))
        conn.commit()
        expense_id = int(cur.lastrowid)
    finally:
        conn.close()
    return {"expense_id": expense_id, "overview": get_budget_overview(ctx, trip_id, user, plan_id)}


def delete_expense(ctx: Any, trip_id: int, expense_id: int, user: dict[str, Any]) -> dict[str, Any]:
    _, role = trip_service.get_trip_access(ctx, trip_id, user)
    if role not in ("owner", "editor"):
        raise BudgetError("没有编辑该行程的权限", code="forbidden", status=403)
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT id FROM expenses WHERE id = ? AND trip_id = ?", (expense_id, trip_id)).fetchone()
        if not row:
            raise BudgetError("消费记录不存在", code="not_found", status=404)
        conn.execute("DELETE FROM expenses WHERE id = ? AND trip_id = ?", (expense_id, trip_id))
        conn.commit()
    finally:
        conn.close()
    return get_budget_overview(ctx, trip_id, user)
