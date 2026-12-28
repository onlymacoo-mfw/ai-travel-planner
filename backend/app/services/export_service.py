"""Export itineraries to PDF / Word / Excel with Chinese font support."""
from __future__ import annotations

import io
from datetime import datetime
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONT_CN = "STSong-Light"
pdfmetrics.registerFont(UnicodeCIDFont(FONT_CN))

BUDGET_LABELS = {
    "transport": "交通", "accommodation": "住宿", "food": "餐饮", "tickets": "景点门票",
    "entertainment": "娱乐消费", "shopping": "购物", "other": "其他支出",
}


class ExportError(RuntimeError):
    pass


def _fmt_money(value: Any) -> str:
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        v = 0.0
    return f"¥{v:,.0f}"


def _date_range(trip: dict[str, Any]) -> str:
    start = trip.get("start_date") or ""
    days = int(trip.get("days") or 0)
    if not start:
        return f"{days} 天"
    try:
        from datetime import date, timedelta
        s = date.fromisoformat(start)
        e = s + timedelta(days=max(days - 1, 0))
        return f"{s.isoformat()} 至 {e.isoformat()}（{days} 天 {max(days - 1, 0)} 晚）"
    except ValueError:
        return f"{start} 起 {days} 天"


def _item_label(item: dict[str, Any]) -> str:
    t = item.get("type")
    if t == "attraction":
        return "景点"
    if t == "meal":
        return {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐"}.get(item.get("meal"), "用餐")
    if t == "transport":
        return "交通"
    return "活动"


def _item_line(item: dict[str, Any]) -> tuple[str, str]:
    label = _item_label(item)
    time_text = f"{item.get('time', '')}-{item.get('end_time', '')}".strip("-")
    title = str(item.get("title") or "")
    t = item.get("type")
    if t == "transport":
        detail = f"{item.get('mode_label', '')}，约 {item.get('distance_km', 0)} 公里 / {item.get('duration_min', 0)} 分钟（{('估算' if item.get('source') == 'estimate' else '路径规划')}）"
    elif t == "attraction":
        parts = [f"游览约 {item.get('duration_min', 0)} 分钟", f"门票 {_fmt_money(item.get('cost'))}"]
        if item.get("booking_required"):
            parts.append("需预约：" + (item.get("booking_note") or "以官方为准"))
        if item.get("notes"):
            parts.append("备注：" + str(item.get("notes")))
        detail = "；".join(parts)
    elif t == "meal":
        detail = f"人均参考 {_fmt_money(item.get('cost'))}"
        if item.get("note"):
            detail += "；" + str(item.get("note"))
    else:
        detail = str(item.get("note") or f"约 {item.get('duration_min', 0)} 分钟")
    cost = ""
    if t in ("attraction", "meal") and float(item.get("cost") or 0) > 0:
        cost = f"（人均 {_fmt_money(item.get('cost'))}）"
    return f"[{label}] {time_text}  {title}{cost}", detail


def _sources(plan: dict[str, Any]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for day in plan.get("itinerary", {}).get("days", []):
        for item in day.get("items", []):
            if item.get("type") != "attraction":
                continue
            name = str(item.get("source_name") or "").strip()
            url = str(item.get("source_url") or "").strip()
            if name and name not in seen:
                seen.add(name)
                out.append(f"{name}（{url}；可信度：{item.get('credibility', '未标注')}）" if url else f"{name}（可信度：{item.get('credibility', '未标注')}）")
    return out


def _summary_rows(trip: dict[str, Any], plan: dict[str, Any]) -> list[tuple[str, str]]:
    b = plan.get("budget") or {}
    acc = plan.get("accommodation") or {}
    travelers = trip.get("travelers") or {}
    within = b.get("within_budget")
    if within is True:
        budget_state = "在预算内"
    elif within is False:
        budget_state = f"超出预算约 {_fmt_money(b.get('over_budget_amount'))}"
    else:
        budget_state = "未设置预算上限"
    return [
        ("目的地", str(trip.get("destination_name") or "")),
        ("出行日期", _date_range(trip)),
        ("出行人数", f"{b.get('travelers_count', travelers.get('count', 1))} 人"),
        ("选定方案", f"{plan.get('name', '')}（综合评分 {plan.get('total_score', 0)}/10）"),
        ("预计花费", f"人均 {_fmt_money(b.get('estimated_per_person'))} / 总计 {_fmt_money(b.get('estimated_total'))}（{budget_state}）"),
        ("推荐住宿片区", f"{acc.get('name', '未定')}，参考均价 {_fmt_money(acc.get('avg_price'))}/间/晚 × {acc.get('nights', 0)} 晚 × {acc.get('rooms', 1)} 间"),
    ]


def _pdf_paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    safe = xml_escape(str(text)).replace("\n", "<br/>")
    return Paragraph(safe, style)


def build_pdf(trip: dict[str, Any], plan: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"{trip.get('title', '旅行攻略')}", author="AI 智能旅游规划")
    title_style = ParagraphStyle("T", fontName=FONT_CN, fontSize=20, leading=26, textColor=colors.HexColor("#0f172a"), spaceAfter=6)
    h1 = ParagraphStyle("H1", fontName=FONT_CN, fontSize=14, leading=20, textColor=colors.HexColor("#0f766e"), spaceBefore=10, spaceAfter=6)
    h2 = ParagraphStyle("H2", fontName=FONT_CN, fontSize=11.5, leading=17, textColor=colors.HexColor("#0f172a"), spaceBefore=6, spaceAfter=3)
    body = ParagraphStyle("B", fontName=FONT_CN, fontSize=9.5, leading=15, textColor=colors.HexColor("#1f2937"), spaceAfter=3)
    small = ParagraphStyle("S", fontName=FONT_CN, fontSize=8, leading=12, textColor=colors.HexColor("#64748b"), spaceAfter=2)
    story: list[Any] = []
    story.append(_pdf_paragraph(trip.get("title") or "旅行攻略", title_style))
    story.append(_pdf_paragraph(f"{plan.get('name', '')} · {plan.get('style', '')} · 生成时间 {datetime.now().strftime('%Y-%m-%d %H:%M')}", small))
    story.append(Spacer(1, 4 * mm))

    rows = _summary_rows(trip, plan)
    table_data = [[_pdf_paragraph(k, body), _pdf_paragraph(v, body)] for k, v in rows]
    t = Table(table_data, colWidths=[32 * mm, 130 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f0fdfa")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t)
    story.append(Spacer(1, 3 * mm))
    story.append(_pdf_paragraph("方案概述", h1))
    story.append(_pdf_paragraph(plan.get("summary", ""), body))
    if plan.get("highlights"):
        for h in plan.get("highlights", []):
            story.append(_pdf_paragraph(f"· {h}", body))

    for day in plan.get("itinerary", {}).get("days", []):
        story.append(PageBreak())
        weather = day.get("weather")
        wtext = f" ｜ 天气：{weather.get('weather')} {weather.get('temp_min')}~{weather.get('temp_max')}℃" if isinstance(weather, dict) and weather.get("weather") else ""
        story.append(_pdf_paragraph(f"第 {day.get('day')} 天 ｜ {day.get('date', '')} {day.get('weekday', '')}{wtext}", h1))
        story.append(_pdf_paragraph(f"{day.get('title', '')} — {day.get('summary', '')}", h2))
        for item in day.get("items", []):
            line, detail = _item_line(item)
            story.append(_pdf_paragraph(line, body))
            story.append(_pdf_paragraph("　　" + detail, small))
        dc = day.get("daily_cost") or {}
        story.append(Spacer(1, 2 * mm))
        story.append(_pdf_paragraph(f"当日估算：人均 {_fmt_money(dc.get('per_person_total'))}，小计 {_fmt_money(dc.get('group_total'))}（含住宿分摊，不含往返大交通）", small))

    story.append(PageBreak())
    story.append(_pdf_paragraph("预算汇总", h1))
    b = plan.get("budget") or {}
    total = b.get("total") or {}
    per = b.get("per_person") or {}
    b_rows = [[_pdf_paragraph("类别", body), _pdf_paragraph("总价", body), _pdf_paragraph("人均", body)]]
    for key, label in BUDGET_LABELS.items():
        b_rows.append([_pdf_paragraph(label, body), _pdf_paragraph(_fmt_money(total.get(key)), body), _pdf_paragraph(_fmt_money(per.get(key)), body)])
    b_rows.append([_pdf_paragraph("合计", body), _pdf_paragraph(_fmt_money(total.get("total")), body), _pdf_paragraph(_fmt_money(per.get("total")), body)])
    bt = Table(b_rows, colWidths=[60 * mm, 50 * mm, 50 * mm])
    bt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f0fdfa")),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(bt)
    story.append(Spacer(1, 2 * mm))
    for a in b.get("assumptions", []):
        story.append(_pdf_paragraph(f"· {a}", small))
    story.append(_pdf_paragraph("住宿区域", h1))
    acc = plan.get("accommodation") or {}
    story.append(_pdf_paragraph(f"{acc.get('name', '')}：{acc.get('reason', '')}", body))

    story.append(_pdf_paragraph("注意事项", h1))
    for n in plan.get("notes", []):
        story.append(_pdf_paragraph(f"【{n.get('title', '提醒')}】{n.get('content', '')}", body))
    srcs = _sources(plan)
    if srcs:
        story.append(_pdf_paragraph("主要信息来源", h1))
        for s in srcs[:15]:
            story.append(_pdf_paragraph(f"· {s}", small))
    story.append(Spacer(1, 3 * mm))
    story.append(_pdf_paragraph("本攻略由 AI 智能旅游规划生成。开放时间、票价、预约规则、天气与交通信息均可能变化；带“估算”或“未核实”标记的内容请以官方最新公告与地图导航为准。", small))

    def footer(canvas: Any, doc_obj: Any) -> None:
        canvas.saveState()
        canvas.setFont(FONT_CN, 8)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(17 * mm, 9 * mm, "AI 智能旅游规划 · 旅行攻略")
        canvas.drawRightString(A4[0] - 17 * mm, 9 * mm, f"第 {doc_obj.page} 页")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def _docx_set_font(run: Any, size: int | None = None, bold: bool | None = None, color: RGBColor | None = None) -> None:
    run.font.name = "微软雅黑"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = color


def build_docx(trip: dict[str, Any], plan: dict[str, Any]) -> bytes:
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "微软雅黑"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    normal.font.size = Pt(10)
    for sec in doc.sections:
        sec.left_margin = sec.right_margin = Pt(48)
        sec.top_margin = sec.bottom_margin = Pt(42)

    p = doc.add_paragraph()
    r = p.add_run(trip.get("title") or "旅行攻略")
    _docx_set_font(r, 20, True, RGBColor(0x0F, 0x17, 0x2A))
    p2 = doc.add_paragraph()
    r2 = p2.add_run(f"{plan.get('name', '')} ｜ 生成时间 {datetime.now().strftime('%Y-%m-%d %H:%M')} ｜ AI 智能旅游规划")
    _docx_set_font(r2, 9, False, RGBColor(0x64, 0x74, 0x8B))

    def heading(text: str, level: int = 1) -> None:
        hp = doc.add_paragraph()
        hr = hp.add_run(text)
        color = RGBColor(0x0F, 0x76, 0x6E) if level == 1 else RGBColor(0x0F, 0x17, 0x2A)
        _docx_set_font(hr, 15 if level == 1 else 11.5, True, color)

    heading("行程概览")
    table = doc.add_table(rows=0, cols=2)
    table.style = "Light Grid Accent 1"
    for k, v in _summary_rows(trip, plan):
        cells = table.add_row().cells
        cells[0].text = ""
        cells[1].text = ""
        _docx_set_font(cells[0].paragraphs[0].add_run(k), 9.5, True)
        _docx_set_font(cells[1].paragraphs[0].add_run(v), 9.5)
    doc.add_paragraph()
    pp = doc.add_paragraph()
    _docx_set_font(pp.add_run(plan.get("summary", "")), 10)
    for h in plan.get("highlights", []):
        hp = doc.add_paragraph(style="List Bullet")
        _docx_set_font(hp.add_run(str(h)), 9.5)

    for day in plan.get("itinerary", {}).get("days", []):
        weather = day.get("weather")
        wtext = f" ｜ 天气：{weather.get('weather')} {weather.get('temp_min')}~{weather.get('temp_max')}℃" if isinstance(weather, dict) and weather.get("weather") else ""
        heading(f"第 {day.get('day')} 天 ｜ {day.get('date', '')} {day.get('weekday', '')}{wtext}")
        sp = doc.add_paragraph()
        _docx_set_font(sp.add_run(f"{day.get('title', '')} — {day.get('summary', '')}"), 10, True)
        for item in day.get("items", []):
            line, detail = _item_line(item)
            ip = doc.add_paragraph()
            _docx_set_font(ip.add_run(line), 10)
            dp = doc.add_paragraph()
            _docx_set_font(dp.add_run("　　" + detail), 8.5, False, RGBColor(0x47, 0x55, 0x69))
        dc = day.get("daily_cost") or {}
        cp = doc.add_paragraph()
        _docx_set_font(cp.add_run(f"当日估算：人均 {_fmt_money(dc.get('per_person_total'))}，小计 {_fmt_money(dc.get('group_total'))}（含住宿分摊，不含往返大交通）"), 8.5, False, RGBColor(0x64, 0x74, 0x8B))

    doc.add_page_break()
    heading("预算汇总")
    b = plan.get("budget") or {}
    total, per = b.get("total") or {}, b.get("per_person") or {}
    bt = doc.add_table(rows=1, cols=3)
    bt.style = "Light Grid Accent 1"
    for idx, txt in enumerate(("类别", "总价", "人均")):
        _docx_set_font(bt.rows[0].cells[idx].paragraphs[0].add_run(txt), 9.5, True)
    for key, label in BUDGET_LABELS.items():
        cells = bt.add_row().cells
        for idx, txt in enumerate((label, _fmt_money(total.get(key)), _fmt_money(per.get(key)))):
            _docx_set_font(cells[idx].paragraphs[0].add_run(txt), 9.5)
    cells = bt.add_row().cells
    for idx, txt in enumerate(("合计", _fmt_money(total.get("total")), _fmt_money(per.get("total")))):
        _docx_set_font(cells[idx].paragraphs[0].add_run(txt), 9.5, True)
    for a in b.get("assumptions", []):
        ap = doc.add_paragraph(style="List Bullet")
        _docx_set_font(ap.add_run(a), 8.5, False, RGBColor(0x47, 0x55, 0x69))

    heading("住宿区域")
    acc = plan.get("accommodation") or {}
    ap = doc.add_paragraph()
    _docx_set_font(ap.add_run(f"{acc.get('name', '')}：{acc.get('reason', '')}"), 10)
    heading("注意事项")
    for n in plan.get("notes", []):
        np_ = doc.add_paragraph()
        _docx_set_font(np_.add_run(f"【{n.get('title', '提醒')}】"), 10, True)
        _docx_set_font(np_.add_run(str(n.get("content", ""))), 9.5)
    srcs = _sources(plan)
    if srcs:
        heading("主要信息来源")
        for s in srcs[:15]:
            sp = doc.add_paragraph(style="List Bullet")
            _docx_set_font(sp.add_run(s), 8.5, False, RGBColor(0x64, 0x74, 0x8B))
    fp = doc.add_paragraph()
    _docx_set_font(fp.add_run("本攻略由 AI 智能旅游规划生成。开放时间、票价、预约规则、天气与交通信息均可能变化；带“估算”或“未核实”标记的内容请以官方最新公告与地图导航为准。"), 8, False, RGBColor(0x64, 0x74, 0x8B))

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_xlsx(trip: dict[str, Any], plan: dict[str, Any]) -> bytes:
    wb = Workbook()
    header_fill = PatternFill("solid", fgColor="0F766E")
    sub_fill = PatternFill("solid", fgColor="CCFBF1")
    header_font = Font(name="微软雅黑", color="FFFFFF", bold=True, size=11)
    body_font = Font(name="微软雅黑", size=10)
    bold_font = Font(name="微软雅黑", size=10, bold=True)
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")

    def style_header(ws: Any, row: int, cols: int) -> None:
        for c in range(1, cols + 1):
            cell = ws.cell(row=row, column=c)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = border

    ws = wb.active
    ws.title = "行程总览"
    ws.append(["项目", "内容"])
    style_header(ws, 1, 2)
    for k, v in _summary_rows(trip, plan):
        ws.append([k, v])
    ws.append(["方案概述", plan.get("summary", "")])
    for h in plan.get("highlights", []):
        ws.append(["亮点", h])
    ws.append(["住宿片区说明", (plan.get("accommodation") or {}).get("reason", "")])
    for r in range(2, ws.max_row + 1):
        for c in (1, 2):
            cell = ws.cell(row=r, column=c)
            cell.font = bold_font if c == 1 else body_font
            cell.alignment = wrap
            cell.border = border
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 95

    ws2 = wb.create_sheet("每日行程")
    headers = ["天数", "日期", "星期", "天气", "开始", "结束", "类型", "时间", "项目", "时长(分钟)", "人均费用(元)", "详情", "备注"]
    ws2.append(headers)
    style_header(ws2, 1, len(headers))
    for day in plan.get("itinerary", {}).get("days", []):
        w = day.get("weather") or {}
        weather = f"{w.get('weather')} {w.get('temp_min')}~{w.get('temp_max')}℃" if w.get("weather") else ""
        for item in day.get("items", []):
            line, detail = _item_line(item)
            ws2.append([
                f"第{day.get('day')}天", day.get("date", ""), day.get("weekday", ""), weather,
                item.get("time", ""), item.get("end_time", ""), _item_label(item), f"{item.get('time', '')}-{item.get('end_time', '')}",
                item.get("title", ""), item.get("duration_min", 0),
                float(item.get("cost") or 0) if item.get("type") in ("attraction", "meal") else 0,
                detail, item.get("notes", "") or item.get("note", ""),
            ])
        dc = day.get("daily_cost") or {}
        ws2.append([f"第{day.get('day')}天", day.get("date", ""), day.get("weekday", ""), weather, "", "", "当日估算", "", "当日人均/小计", "", round(float(dc.get("per_person_total") or 0), 2), f"人均 {_fmt_money(dc.get('per_person_total'))}；小计 {_fmt_money(dc.get('group_total'))}", ""])
        for c in range(1, len(headers) + 1):
            ws2.cell(row=ws2.max_row, column=c).fill = sub_fill
            ws2.cell(row=ws2.max_row, column=c).font = bold_font
    widths = [8, 12, 7, 18, 7, 7, 9, 13, 28, 10, 12, 42, 30]
    for idx, width in enumerate(widths, 1):
        ws2.column_dimensions[get_column_letter(idx)].width = width
    for r in range(2, ws2.max_row + 1):
        for c in range(1, len(headers) + 1):
            cell = ws2.cell(row=r, column=c)
            if cell.font is None or not cell.font.bold:
                cell.font = body_font
            cell.alignment = wrap
            cell.border = border
            if c == 11:
                cell.number_format = "¥#,##0.00"
    ws2.freeze_panes = "A2"
    ws2.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws2.max_row}"

    ws3 = wb.create_sheet("预算")
    b = plan.get("budget") or {}
    total, per = b.get("total") or {}, b.get("per_person") or {}
    ws3.append(["类别", "总价(元)", "人均(元)"])
    style_header(ws3, 1, 3)
    for key, label in BUDGET_LABELS.items():
        ws3.append([label, float(total.get(key) or 0), float(per.get(key) or 0)])
    ws3.append(["合计", float(total.get("total") or 0), float(per.get("total") or 0)])
    for c in range(1, 4):
        ws3.cell(row=ws3.max_row, column=c).font = bold_font
        ws3.cell(row=ws3.max_row, column=c).fill = sub_fill
    ws3.append([])
    ws3.append(["预算口径与说明"])
    ws3.cell(row=ws3.max_row, column=1).font = bold_font
    for a in b.get("assumptions", []):
        ws3.append(["", a])
    for attr in ("budget_per_person", "budget_total"):
        if b.get(attr) is not None:
            ws3.append(["", f"{'人均预算' if attr == 'budget_per_person' else '总预算'}：{_fmt_money(b.get(attr))}"])
    ws3.append(["", f"预算状态：{'在预算内' if b.get('within_budget') is True else ('超出预算 ' + _fmt_money(b.get('over_budget_amount'))) if b.get('within_budget') is False else '未设置预算上限'}"])
    ws3.column_dimensions["A"].width = 16
    ws3.column_dimensions["B"].width = 95
    ws3.column_dimensions["C"].width = 16
    for r in range(2, ws3.max_row + 1):
        for c in (1, 2, 3):
            cell = ws3.cell(row=r, column=c)
            if not cell.font.bold:
                cell.font = body_font
            cell.alignment = wrap
            cell.border = border
            if c in (2, 3) and r <= len(BUDGET_LABELS) + 2:
                cell.number_format = "¥#,##0.00"

    ws4 = wb.create_sheet("注意事项与来源")
    ws4.append(["类型", "内容"])
    style_header(ws4, 1, 2)
    for n in plan.get("notes", []):
        ws4.append([n.get("title", "提醒"), n.get("content", "")])
    for s in _sources(plan):
        ws4.append(["信息来源", s])
    ws4.append(["免责声明", "本攻略由 AI 智能旅游规划生成。开放时间、票价、预约规则、天气与交通信息均可能变化；带“估算”或“未核实”标记的内容请以官方最新公告与地图导航为准。"])
    ws4.column_dimensions["A"].width = 18
    ws4.column_dimensions["B"].width = 105
    for r in range(2, ws4.max_row + 1):
        for c in (1, 2):
            cell = ws4.cell(row=r, column=c)
            cell.font = bold_font if c == 1 else body_font
            cell.alignment = wrap
            cell.border = border

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_plan(trip: dict[str, Any], plan: dict[str, Any], fmt: str) -> tuple[bytes, str, str]:
    fmt = fmt.lower().strip()
    safe_dest = str(trip.get("destination_name") or "旅行").replace("/", "_").replace("\\", "_")
    base = f"{safe_dest}_{int(trip.get('days') or 0)}天旅行攻略_{plan.get('code', 'A')}"
    if fmt == "pdf":
        return build_pdf(trip, plan), f"{base}.pdf", "application/pdf"
    if fmt in ("docx", "word"):
        return build_docx(trip, plan), f"{base}.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if fmt in ("xlsx", "excel"):
        return build_xlsx(trip, plan), f"{base}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    raise ExportError("不支持的导出格式，仅支持 PDF、Word(docx)、Excel(xlsx)")
