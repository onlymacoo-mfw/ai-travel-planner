import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import {
  AlertTriangle, ArrowDown, ArrowUp, AudioLines, CalendarClock, CheckCircle2, Clock, CloudRain, Download, Edit3, Info, Loader2,
  MapPin, Mountain, Plus, RefreshCw, Search, Trash2, UtensilsCrossed, Volume2, Wallet, X,
} from "lucide-react";
import { Modal } from "../components/Modal";
import { get, getToken, post, put } from "../lib/api";
import { errorMessage, itemIcon, MODE_LABELS, money, PACE_LABELS, shortDate, weatherEmoji } from "../lib/format";
import type { DayAlternative, DayPlan, Food, Plan, PlanItem, Poi } from "../lib/types";
import { useToast } from "../context/ToastContext";
import type { TripContextValue } from "./TripLayout";

function clone<T>(v: T): T { return JSON.parse(JSON.stringify(v)) as T; }

function sourceTag(source?: string) {
  if (source === "osrm") return "OSRM 路径";
  if (source === "amap") return "高德规划";
  return "估算";
}

export function TripItinerary() {
  const ctx = useOutletContext<TripContextValue>();
  const { trip, selectedPlan, reload, bundle, loadBundle } = ctx;
  const { toast } = useToast();
  const plan = selectedPlan;
  const days = plan?.itinerary?.days || [];
  const [activeDayNo, setActiveDayNo] = useState<number>(days[0]?.day || 1);
  const [mode, setMode] = useState(plan?.itinerary?.transport_mode || trip.constraints?.transport || "public_transit");
  const [pace, setPace] = useState(plan?.itinerary?.pace || trip.constraints?.pace || "moderate");
  const [startTime, setStartTime] = useState(days[0]?.start_time || "09:00");
  const [busy, setBusy] = useState("");
  const [addOpen, setAddOpen] = useState(false);
  const [mealModal, setMealModal] = useState<{ meal: "lunch" | "dinner"; item: PlanItem } | null>(null);
  const [editItem, setEditItem] = useState<PlanItem | null>(null);
  const [addSearch, setAddSearch] = useState("");
  const [addDay, setAddDay] = useState<number>(days[0]?.day || 1);
  const [foodSearch, setFoodSearch] = useState("");
  const [editForm, setEditForm] = useState({ title: "", duration_min: 60, cost: 0, notes: "" });
  const [audioOpen, setAudioOpen] = useState(false);
  const [audioText, setAudioText] = useState("");
  const [audioBusy, setAudioBusy] = useState(false);
  const [audioUrl, setAudioUrl] = useState("");
  const [audioError, setAudioError] = useState("");
  const [localAiAvailable, setLocalAiAvailable] = useState<boolean | null>(null);

  const canEdit = trip.access_role === "owner" || trip.access_role === "editor";

  useEffect(() => {
    get<{ local_ai_available?: boolean }>("/api/ai/status")
      .then((r) => setLocalAiAvailable(Boolean(r.local_ai_available)))
      .catch(() => undefined);
  }, []);

  useEffect(() => () => { if (audioUrl) URL.revokeObjectURL(audioUrl); }, [audioUrl]);

  const buildNarration = (day: DayPlan): string => {
    const parts: string[] = [`欢迎收听${trip.title}的语音导览。`, `今天是第${day.day}天，${day.date}，${day.weekday}。${day.title}。`];
    if (day.summary) parts.push(day.summary.replace(/。$/, "") + "。");
    const attrs = day.items.filter((i) => i.type === "attraction");
    attrs.forEach((item, idx) => {
      let seg = `第${idx + 1}站，${item.title}，建议游玩约${item.duration_min || 90}分钟。`;
      if (item.highlights) { const hl = String(item.highlights).split("。")[0].trim(); if (hl) seg += hl + "。"; }
      if (item.booking_required) seg += "这个景点通常需要提前预约，请以官方公告为准。";
      parts.push(seg);
    });
    (["lunch", "dinner"] as const).forEach((meal) => {
      const m = day.items.find((i) => i.type === "meal" && i.meal === meal);
      if (m) parts.push(`${m.label || "用餐"}推荐${m.title}，人均大约${Math.round(Number(m.cost || 0))}元。`);
    });
    if (day.end_time) parts.push(`预计${day.end_time}结束当天行程。`);
    parts.push("以上开放时间、门票与交通信息请以景区官方公告和地图导航为准。祝您旅途愉快。");
    return parts.join("").slice(0, 1500);
  };

  const openAudioGuide = () => {
    if (!currentDay) return;
    if (localAiAvailable === false) { toast("当前部署未启用内置本地语音合成，请在桌面版使用该功能", "info"); return; }
    setAudioText(buildNarration(currentDay));
    setAudioError("");
    setAudioUrl("");
    setAudioOpen(true);
  };

  const generateAudio = async () => {
    if (localAiAvailable === false) { setAudioError("当前部署未启用内置本地语音合成，请在桌面版使用该功能"); return; }
    if (!audioText.trim()) { setAudioError("请填写语音导览文本"); return; }
    setAudioBusy(true);
    setAudioError("");
    try {
      const res = await fetch(`/api/trips/${trip.id}/plans/${plan!.id}/audio-guide`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${getToken()}` },
        body: JSON.stringify({ day: currentDay?.day || 1, text: audioText.trim() }),
      });
      if (!res.ok) {
        let msg = `语音生成失败（HTTP ${res.status}）`;
        try { const payload = await res.json(); if (payload?.detail?.message) msg = payload.detail.message; } catch { /* ignore */ }
        throw new Error(msg);
      }
      const blob = await res.blob();
      setAudioUrl(URL.createObjectURL(blob));
      toast("语音导览已生成，可试听或下载 MP3", "success");
    } catch (err: any) {
      setAudioError(errorMessage(err));
    } finally { setAudioBusy(false); }
  };

  useEffect(() => {
    if (!days.some((d) => d.day === activeDayNo)) setActiveDayNo(days[0]?.day || 1);
  }, [days, activeDayNo]);

  useEffect(() => {
    if (plan) {
      setMode(plan.itinerary?.transport_mode || trip.constraints?.transport || "public_transit");
      setPace(plan.itinerary?.pace || trip.constraints?.pace || "moderate");
    }
  }, [plan?.id, plan?.updated_at]);

  const currentDay: DayPlan | undefined = days.find((d) => d.day === activeDayNo) || days[0];
  useEffect(() => { if (currentDay) setStartTime(currentDay.start_time || "09:00"); }, [activeDayNo, currentDay?.start_time]);

  const usedPoiIds = useMemo(() => {
    const s = new Set<number>();
    days.forEach((d) => d.items.forEach((i) => { if (i.type === "attraction" && i.poi_id != null) s.add(Number(i.poi_id)); }));
    return s;
  }, [days]);

  if (!plan || !currentDay) {
    return <div className="section-card empty-state"><p>当前行程暂无方案，请先在“方案对比”中生成或选择方案。</p></div>;
  }

  const saveItinerary = async (itinerary: any, replanDay: number | null, preserve = true) => {
    const first = await put<any>(`/api/trips/${trip.id}/plans/${plan.id}`, { itinerary });
    if (replanDay !== null) {
      await post<any>(`/api/trips/${trip.id}/plans/${plan.id}/replan`, { day: replanDay, preserve_order: preserve });
    }
    await reload();
    return first;
  };

  const editItineraryCopy = () => clone(plan.itinerary);

  const replanAll = async () => {
    setBusy("replan");
    try {
      await post(`/api/trips/${trip.id}/plans/${plan.id}/replan`, { mode, pace });
      await reload();
      toast("已按所选节奏与交通方式重新规划全部行程", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const applyStartTime = async () => {
    if (!/^\d{2}:\d{2}$/.test(startTime)) { toast("请选择有效的出发时间", "info"); return; }
    setBusy("start");
    try {
      await post(`/api/trips/${trip.id}/plans/${plan.id}/replan`, { day: currentDay.day, start_time: startTime, preserve_order: true });
      await reload();
      toast(`第 ${currentDay.day} 天开始时间已调整为 ${startTime}`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const weatherAdjust = async () => {
    if (!canEdit) return;
    setBusy("weather");
    try {
      const res = await post<any>("/api/ai/assistant", { message: `把第${currentDay.day}天改成雨天室内方案，重新规划一下`, trip_id: trip.id });
      toast(res.reply || "已完成室内备选调整", res.changed ? "success" : "info");
      await reload();
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const deleteAttraction = async (item: PlanItem) => {
    if (!canEdit) return;
    if (!window.confirm(`确认从第 ${currentDay.day} 天移除「${item.title}」并重排当天路线？`)) return;
    setBusy(`del-${item.id}`);
    try {
      const itinerary = editItineraryCopy();
      const day = itinerary.days.find((d: DayPlan) => d.day === currentDay.day);
      if (day) day.items = day.items.filter((i: PlanItem) => i.id !== item.id);
      await saveItinerary(itinerary, currentDay.day, true);
      toast(`已移除「${item.title}」并重新规划当天路线`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const moveAttraction = async (item: PlanItem, direction: -1 | 1) => {
    if (!canEdit) return;
    const dayAttrs = currentDay.items.filter((i) => i.type === "attraction" && i.slot !== "evening");
    const pos = dayAttrs.findIndex((i) => i.id === item.id);
    const target = pos + direction;
    if (pos < 0 || target < 0 || target >= dayAttrs.length) return;
    const neighbor = dayAttrs[target];
    setBusy(`move-${item.id}`);
    try {
      const itinerary = editItineraryCopy();
      const day = itinerary.days.find((d: DayPlan) => d.day === currentDay.day);
      if (!day) return;
      const i1 = day.items.findIndex((i: PlanItem) => i.id === item.id);
      const i2 = day.items.findIndex((i: PlanItem) => i.id === neighbor.id);
      if (i1 < 0 || i2 < 0) return;
      const tmp = day.items[i1];
      day.items[i1] = day.items[i2];
      day.items[i2] = tmp;
      await saveItinerary(itinerary, currentDay.day, true);
      toast(`已调整顺序并重新计算时间：${item.title} ${direction < 0 ? "提前" : "延后"}`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const openEdit = (item: PlanItem) => {
    setEditItem(item);
    setEditForm({ title: item.title || "", duration_min: Number(item.duration_min || 60), cost: Number(item.cost || 0), notes: (item.notes || item.note || "") as string });
  };

  const saveEdit = async () => {
    if (!editItem) return;
    setBusy("edit");
    try {
      const itinerary = editItineraryCopy();
      const day = itinerary.days.find((d: DayPlan) => d.day === currentDay.day);
      const target = day?.items.find((i: PlanItem) => i.id === editItem.id);
      if (!day || !target) return;
      if (editItem.type === "rest" || editItem.type === "attraction") target.title = editForm.title.trim() || target.title;
      target.duration_min = Math.max(0, Math.min(1440, Number(editForm.duration_min) || 0));
      target.cost = Math.max(0, Number(editForm.cost) || 0);
      if (editItem.type === "attraction" || editItem.type === "rest") target.notes = editForm.notes;
      else target.note = editForm.notes;
      await saveItinerary(itinerary, currentDay.day, true);
      setEditItem(null);
      toast("已保存修改并刷新当天时间线", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const addPoiToPlan = async (poi: Poi) => {
    setBusy(`add-${poi.id}`);
    try {
      await post(`/api/trips/${trip.id}/plans/${plan.id}/items`, { day: addDay, poi_id: poi.id });
      await reload();
      setActiveDayNo(addDay);
      setAddOpen(false);
      toast(`已将「${poi.name}」加入第 ${addDay} 天`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const replaceMeal = async (food: Food) => {
    if (!mealModal) return;
    setBusy(`meal-${food.id}`);
    try {
      await put(`/api/trips/${trip.id}/plans/${plan.id}/meals`, { day: currentDay.day, meal: mealModal.meal, food_id: food.id });
      await reload();
      setMealModal(null);
      toast(`已更换为「${food.name}」`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const openAddModal = async () => {
    setAddDay(currentDay.day);
    setAddSearch("");
    setAddOpen(true);
    await loadBundle();
  };

  const openMealModal = async (meal: "lunch" | "dinner", item: PlanItem) => {
    setFoodSearch("");
    setMealModal({ meal, item });
    await loadBundle();
  };

  const w = currentDay.weather;
  const dayAttrs = currentDay.items.filter((i) => i.type === "attraction" && i.slot !== "evening");
  const dc = currentDay.daily_cost || {};

  return (
    <div>
      {!canEdit && <div className="alert alert-warn"><Info size={14} style={{ verticalAlign: "-2px" }} /> 你当前是该行程的只读协作者，可以查看与导出，但不能修改。请让创建者将你设为“可编辑”。</div>}

      <div className="day-chips">
        {days.map((d) => (
          <button key={d.day} type="button" className={`day-chip ${d.day === activeDayNo ? "active" : ""}`} onClick={() => setActiveDayNo(d.day)}>
            <div className="dc-day">Day {d.day} {d.weather?.icon ? weatherEmoji(d.weather.icon) : ""}</div>
            <div className="dc-date">{shortDate(d.date)} {d.weekday}</div>
          </button>
        ))}
      </div>

      <div className="itin-toolbar">
        <label><RefreshCw size={13} /> 节奏
          <select value={pace} onChange={(e) => setPace(e.target.value)} disabled={!canEdit} aria-label="行程节奏">
            {Object.entries(PACE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label><MapPin size={13} /> 交通
          <select value={mode} onChange={(e) => setMode(e.target.value)} disabled={!canEdit} aria-label="交通方式">
            {Object.entries(MODE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <button type="button" className="btn btn-sm btn-soft" onClick={replanAll} disabled={!canEdit || Boolean(busy)}>
          {busy === "replan" ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />} 一键重新规划路线
        </button>
        <span style={{ width: 1, height: 22, background: "var(--border)" }} />
        <label><CalendarClock size={13} /> 开始
          <input type="time" value={startTime} onChange={(e) => setStartTime(e.target.value)} disabled={!canEdit} aria-label="当天开始时间" />
        </label>
        <button type="button" className="btn btn-sm" onClick={applyStartTime} disabled={!canEdit || busy === "start"}>应用出发时间</button>
        <span className="grow" />
        <button type="button" className="btn btn-sm" onClick={openAddModal} disabled={!canEdit}><Plus size={14} /> 添加景点</button>
        <Link to="/hiking" className="btn btn-sm btn-soft" title="打开全国徒步专题：浏览真实轨迹并加入单日徒步日"><Mountain size={14} /> 徒步专题</Link>
        <button type="button" className="btn btn-sm" onClick={weatherAdjust} disabled={!canEdit || busy === "weather"} title="把当天的户外景点替换为尚未使用的室内备选">
          {busy === "weather" ? <Loader2 size={14} className="spin" /> : <CloudRain size={14} />} 雨天 / 室内调整
        </button>
      </div>

      <div className="itin-layout">
        <div>
          <div className="section-card mb-16" style={{ padding: "14px 18px" }}>
            <div className="row-between wrap gap-8">
              <div>
                <h2 style={{ fontSize: 17 }}>第 {currentDay.day} 天 · {currentDay.title}</h2>
                <p className="small muted mt-4">{currentDay.date} {currentDay.weekday} ｜ {currentDay.summary}</p>
              </div>
              <div className="row gap-8 wrap">
                <span className="chip">{currentDay.start_time} - {currentDay.end_time}</span>
                <span className="chip chip-teal">人均约 {money(dc.per_person_total)}</span>
                {currentDay.weather_adjusted && <span className="badge badge-blue">已按天气调整</span>}
              </div>
            </div>
            {w && (
              <div className="row wrap gap-8 mt-12" style={{ fontSize: 12.5 }}>
                <span className="chip">{weatherEmoji(w.icon)} {w.weather}</span>
                {w.temp_min != null && <span className="chip">{w.temp_min}° ~ {w.temp_max}°C</span>}
                {w.precipitation_probability != null && <span className="chip">降水概率 {Math.round(w.precipitation_probability)}%</span>}
                {w.advice && <span className="muted">{w.advice}</span>}
              </div>
            )}
            {w?.alerts && w.alerts.length > 0 && (
              <div className="alert alert-warn mt-8" style={{ marginBottom: 0 }}>
                {w.alerts.map((a, i) => <div key={i}><AlertTriangle size={13} style={{ verticalAlign: "-2px" }} /> {a.message}</div>)}
              </div>
            )}
          </div>

          <div className="timeline">
            {currentDay.items.map((item) => {
              if (item.type === "transport") {
                return (
                  <div className="tl-item" key={item.id}>
                    <div className="tl-time">{item.time}<small>{item.end_time}</small></div>
                    <div className="tl-axis"><div className="tl-dot transport">{item.mode === "walking" ? "🚶" : item.mode === "public_transit" ? "🚇" : item.mode === "rideshare" ? "🚕" : item.mode === "bicycle" ? "🚲" : "🚗"}</div></div>
                    <div className="tl-body">
                      <div className="tl-transport-line">
                        <span>{item.mode_label || MODE_LABELS[item.mode || ""] || "交通"} · {item.from_title} → {item.to_title}</span>
                        <span>约 {item.distance_km} 公里 / {item.duration_min} 分钟</span>
                        <span className="source-tag">{sourceTag(item.source)}</span>
                        {item.forced_change && <span className="badge badge-amber">已自动改乘</span>}
                      </div>
                    </div>
                  </div>
                );
              }
              if (item.type === "rest") {
                return (
                  <div className="tl-item" key={item.id}>
                    <div className="tl-time">{item.time}<small>{item.end_time}</small></div>
                    <div className="tl-axis"><div className="tl-dot transport">☕</div></div>
                    <div className="tl-body">
                      <div className="tl-rest">
                        <span className="rest-icon">☕</span>
                        <div><strong style={{ color: "var(--text-2)" }}>{item.title}</strong> <span>· {item.duration_min} 分钟</span>{item.notes && <div className="small">{item.notes}</div>}</div>
                      </div>
                    </div>
                  </div>
                );
              }
              const isAttraction = item.type === "attraction";
              const attrPos = isAttraction ? dayAttrs.findIndex((a) => a.id === item.id) : -1;
              return (
                <div className="tl-item" key={item.id}>
                  <div className="tl-time">{item.time}<small>{item.end_time}</small></div>
                  <div className="tl-axis"><div className={`tl-dot ${isAttraction ? "attraction" : "meal"}`}>{itemIcon(item.type, item.meal)}</div></div>
                  <div className="tl-body">
                    <div className={`tl-card ${isAttraction ? "attraction" : "meal"}`}>
                      <div className="tl-card-head">
                        <div style={{ minWidth: 0 }}>
                          <div className="tl-card-title">{isAttraction ? item.title : <>{item.label || "用餐"} · {item.title}</>}</div>
                          <div className="tl-card-sub">
                            {isAttraction && item.kind === "hiking" && <span className="badge badge-green">徒步日</span>}
                            {isAttraction && item.category && <span className="badge badge-teal">{item.category}</span>}
                            {isAttraction && item.kind === "hiking" && item.hiking_difficulty_label && <span className="badge badge-amber">难度 · {item.hiking_difficulty_label}</span>}
                            {isAttraction && item.kind === "hiking" && item.hiking_distance_km != null && <span className="chip">约 {item.hiking_distance_km} km</span>}
                            {isAttraction && item.kind === "hiking" && item.hiking_elevation_gain_m != null && <span className="chip">爬升约 {item.hiking_elevation_gain_m} m</span>}
                            {isAttraction && item.slot === "evening" && <span className="badge badge-purple">夜间</span>}
                            {isAttraction && item.booking_required && <span className="badge badge-amber">需预约</span>}
                            {isAttraction && item.indoor && <span className="badge badge-blue">室内</span>}
                            {isAttraction && item.crowd_level != null && Number(item.crowd_level) >= 4 && <span className="badge badge-red">人流较大</span>}
                            <span className="chip">{item.duration_min || 0} 分钟</span>
                            {Number(item.cost || 0) > 0 && <span className="chip">人均 {money(item.cost, 0)}</span>}
                            {!isAttraction && item.note && <span className="small muted clamp-2" style={{ flexBasis: "100%" }}>{item.note}</span>}
                          </div>
                        </div>
                        {canEdit && (
                          <div className="tl-card-actions">
                            {isAttraction && item.slot !== "evening" && (
                              <>
                                <button type="button" className="icon-btn" title="提前一位" aria-label="提前一位" disabled={attrPos <= 0 || Boolean(busy)} onClick={() => moveAttraction(item, -1)}><ArrowUp size={15} /></button>
                                <button type="button" className="icon-btn" title="延后一位" aria-label="延后一位" disabled={attrPos < 0 || attrPos >= dayAttrs.length - 1 || Boolean(busy)} onClick={() => moveAttraction(item, 1)}><ArrowDown size={15} /></button>
                              </>
                            )}
                            {isAttraction && <button type="button" className="icon-btn" title="编辑" aria-label="编辑" onClick={() => openEdit(item)}><Edit3 size={15} /></button>}
                            {!isAttraction && item.meal !== "breakfast" && <button type="button" className="btn btn-sm btn-ghost" onClick={() => openMealModal(item.meal as "lunch" | "dinner", item)}><UtensilsCrossed size={14} /> 更换</button>}
                            {!isAttraction && item.meal === "breakfast" && <button type="button" className="icon-btn" title="编辑备注" aria-label="编辑备注" onClick={() => openEdit(item)}><Edit3 size={15} /></button>}
                            {isAttraction && <button type="button" className="icon-btn" title="移除" aria-label="移除" disabled={Boolean(busy)} onClick={() => deleteAttraction(item)}><Trash2 size={15} /></button>}
                          </div>
                        )}
                      </div>
                      {isAttraction && (
                        <>
                          {item.highlights && <div className="tl-card-text">{item.highlights}</div>}
                          {item.booking_required && item.booking_note && <div className="tl-card-text" style={{ color: "var(--warn)" }}><strong>预约：</strong>{item.booking_note}</div>}
                          {item.address && <div className="tl-card-text"><MapPin size={12} style={{ verticalAlign: "-1px" }} /> {item.address}</div>}
                          {item.issues && <div className="tl-card-text">⚠ {item.issues}</div>}
                          {item.notes && <div className="tl-card-text" style={{ color: "var(--text-2)" }}><strong>备注：</strong>{item.notes}</div>}
                          {item.kind === "hiking" && item.hiking_route_id != null && (
                            <div className="tl-card-text" style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                              <span className="badge badge-green"><Mountain size={11} /> 徒步日（已替换当天原景点）</span>
                              <Link className="text-link small" to={`/hiking?route=${item.hiking_route_id}`}>查看完整轨迹 / 海拔剖面 / 离线示意图 →</Link>
                            </div>
                          )}
                          {(item.source_name || item.credibility) && (
                            <div className="tl-card-text tiny" style={{ opacity: .85 }}>
                              来源：{item.source_name || "未标注"} ｜ 可信度：{item.credibility || "未标注"}
                              {item.source_url && <> · <a className="text-link" href={item.source_url} target="_blank" rel="noreferrer">查看来源</a></>}
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <aside className="day-side">
          <section className="section-card weather-card">
            <div className="section-title" style={{ marginBottom: 4 }}><h3 style={{ fontSize: 15 }}><Clock size={17} /> 当天概览</h3></div>
            <div className="day-cost-list mt-8">
              <div className="row-between"><span className="muted">景点门票</span><span>{money(dc.tickets_per_person)} / 人</span></div>
              <div className="row-between"><span className="muted">餐饮</span><span>{money(dc.meals_per_person)} / 人</span></div>
              <div className="row-between"><span className="muted">市内交通</span><span>{money(dc.local_transport_per_person)} / 人</span></div>
              <div className="row-between"><span className="muted">住宿分摊</span><span>{money(Number(dc.hotel_group || 0) / Math.max(1, plan.budget?.travelers_count || 1))} / 人</span></div>
              <div className="divider" style={{ margin: "6px 0" }} />
              <div className="row-between" style={{ fontWeight: 700 }}><span>当日人均约</span><span>{money(dc.per_person_total)}</span></div>
              <div className="row-between small muted"><span>小计（含住宿）</span><span>{money(dc.group_total)}</span></div>
            </div>
            <button type="button" className="btn btn-soft btn-sm btn-block mt-12" onClick={openAudioGuide} disabled={localAiAvailable === false}>
              <Volume2 size={15} /> {localAiAvailable === false ? "语音导览仅桌面版可用（云端未启用）" : "生成当天语音导览（本地 Piper）"}
            </button>
            <p className="tiny muted mt-8" style={{ marginBottom: 0 }}>
              {localAiAvailable === false
                ? "当前部署未启用内置本地 Piper 语音模型（云端 Web 部署默认关闭），无法在线生成语音；请在桌面版使用该功能。"
                : "使用内置本地 Piper 华颜模型把当天行程合成为 MP3 语音讲解，可试听与下载；网关离线时会提示。"}
            </p>
          </section>

          {w && (
            <section className="section-card weather-card">
              <div className="section-title" style={{ marginBottom: 2 }}><h3 style={{ fontSize: 15 }}>{weatherEmoji(w.icon)} 天气预报</h3><span className="sub">{w.source === "amap" ? "高德天气" : "Open-Meteo"}</span></div>
              <div className="weather-main">
                <span className="weather-emoji">{weatherEmoji(w.icon)}</span>
                <div>
                  <div className="weather-temp">{w.temp_min}° ~ {w.temp_max}°C</div>
                  <div className="weather-desc">{w.weather}{w.precipitation_probability != null ? ` · 降水 ${Math.round(w.precipitation_probability)}%` : ""}</div>
                </div>
              </div>
              {w.advice && <p className="small muted">{w.advice}</p>}
              <button type="button" className="btn btn-sm btn-soft mt-12 full" onClick={weatherAdjust} disabled={!canEdit || busy === "weather"}>
                <CloudRain size={14} /> 一键换为室内备选
              </button>
              <p className="tiny muted mt-8">会把当天尚未室内的景点替换为知识库中未使用过的室内景点，并重排时间线；不依赖当下天气，由你手动触发。</p>
            </section>
          )}

          <section className="section-card weather-card">
            <div className="section-title" style={{ marginBottom: 6 }}><h3 style={{ fontSize: 15 }}><Info size={17} /> 当天备选景点</h3></div>
            {(currentDay.alternatives || []).length === 0 ? <p className="small muted">暂无备选景点。</p> : (
              (currentDay.alternatives || []).map((alt: DayAlternative) => {
                const used = usedPoiIds.has(alt.poi_id);
                return (
                  <div key={alt.poi_id} className="alt-card">
                    <div className="grow">
                      <div className="alt-name">{alt.name} {alt.indoor && <span className="badge badge-blue">室内</span>}</div>
                      <div className="alt-reason">{alt.reason || "备选"} · 约 {alt.duration_min || 120} 分钟 {alt.cost ? `· ${money(alt.cost)}` : "· 免费"}</div>
                    </div>
                    <button type="button" className="btn btn-sm" disabled={!canEdit || used || Boolean(busy)} onClick={() => addPoiToPlan({ id: alt.poi_id, name: alt.name } as Poi)}>{used ? "已在行程" : "+ 加入"}</button>
                  </div>
                );
              })
            )}
          </section>

          <section className="section-card weather-card">
            <div className="section-title" style={{ marginBottom: 6 }}><h3 style={{ fontSize: 15 }}><Wallet size={17} /> 住宿与预算</h3></div>
            <p className="small" style={{ fontWeight: 700 }}>{plan.accommodation?.name}</p>
            <p className="small muted mt-4" style={{ lineHeight: 1.65 }}>{plan.accommodation?.reason}</p>
            <div className="row-between small mt-8"><span className="muted">参考价</span><span>{money(plan.accommodation?.avg_price)} / 间 / 晚</span></div>
            <div className="row-between small mt-4"><span className="muted">方案预计人均</span><span style={{ fontWeight: 700 }}>{money(plan.budget?.estimated_per_person)}</span></div>
            {plan.budget?.within_budget === false && <div className="alert alert-warn mt-8 small" style={{ marginBottom: 0 }}>已超预算 {money(plan.budget.over_budget_amount)}，可让 AI 助手降本或减少付费景点。</div>}
          </section>
        </aside>
      </div>

      {/* Add POI modal */}
      <Modal open={addOpen} title="添加景点到行程" subtitle="从目的地知识库选择，系统会自动重排当天路线" onClose={() => setAddOpen(false)} size="lg" busy={Boolean(busy)}>
        <div className="form-grid">
          <label className="field"><span>添加到</span>
            <select value={addDay} onChange={(e) => setAddDay(Number(e.target.value))}>
              {days.map((d) => <option key={d.day} value={d.day}>第 {d.day} 天（{shortDate(d.date)} {d.weekday}，现有 {d.items.filter((i) => i.type === "attraction").length} 个景点）</option>)}
            </select>
          </label>
          <label className="field"><span>搜索景点</span>
            <div className="search-box" style={{ maxWidth: "none" }}><Search size={15} /><input value={addSearch} onChange={(e) => setAddSearch(e.target.value)} placeholder="按名称、类别或标签搜索" /></div>
          </label>
        </div>
        {!bundle ? <div className="loader-inline"><span className="loader-ring" style={{ width: 18, height: 18, borderWidth: 2 }} /> 正在加载目的地知识库…</div> : (
          <div className="poi-pick-list">
            {bundle.pois
              .filter((p) => !addSearch.trim() || `${p.name} ${p.category} ${(p.tags || []).join(" ")}`.toLowerCase().includes(addSearch.trim().toLowerCase()))
              .sort((a, b) => Number(usedPoiIds.has(a.id)) - Number(usedPoiIds.has(b.id)))
              .map((p) => {
                const used = usedPoiIds.has(p.id);
                return (
                  <div key={p.id} className="pick-row">
                    <div>
                      <div className="pr-title">{p.name} <span className="badge badge-teal">{p.category}</span> {p.indoor && <span className="badge badge-blue">室内</span>} {p.booking_required && <span className="badge badge-amber">需预约</span>}</div>
                      <div className="pr-sub">{p.recommended_minutes} 分钟 · {p.ticket_cost > 0 ? money(p.ticket_cost) : "免费"} · 人流 {p.crowd_level}/5 · {p.address}</div>
                      <div className="pr-sub clamp-2">{p.highlights}</div>
                    </div>
                    <button type="button" className="btn btn-sm btn-primary" disabled={used || Boolean(busy)} onClick={() => addPoiToPlan(p)}>
                      {busy === `add-${p.id}` ? <Loader2 size={14} className="spin" /> : <Plus size={14} />} {used ? "已在行程" : "添加"}
                    </button>
                  </div>
                );
              })}
          </div>
        )}
        <p className="small muted mt-12">添加后会在当天重新优化顺序与交通时间；若时间超出合理范围，系统会自动保留备选供你调整。</p>
      </Modal>

      {/* Replace meal modal */}
      <Modal open={Boolean(mealModal)} title={`更换${mealModal?.meal === "lunch" ? "午餐" : "晚餐"}`} subtitle={`第 ${currentDay.day} 天 · 从目的地知识库选择餐厅/美食街`} onClose={() => setMealModal(null)} size="lg" busy={Boolean(busy)}>
        <label className="field"><span>搜索餐饮</span>
          <div className="search-box" style={{ maxWidth: "none" }}><Search size={15} /><input value={foodSearch} onChange={(e) => setFoodSearch(e.target.value)} placeholder="按名称、类型、片区搜索" /></div>
        </label>
        {!bundle ? <div className="loader-inline"><span className="loader-ring" style={{ width: 18, height: 18, borderWidth: 2 }} /> 正在加载餐饮数据…</div> : (
          <div className="food-pick-list">
            {bundle.foods
              .filter((f) => !foodSearch.trim() || `${f.name} ${f.kind} ${f.area} ${f.description}`.toLowerCase().includes(foodSearch.trim().toLowerCase()))
              .map((f) => (
                <div key={f.id} className="pick-row">
                  <div>
                    <div className="pr-title">{f.name} <span className="badge badge-amber">{f.kind}</span> <span className="chip">{f.price_range || `${money(f.avg_cost)}/人`}</span></div>
                    <div className="pr-sub">{f.area} · {f.description}</div>
                    <div className="pr-sub">可信度：{f.credibility || "未标注"} · 出发前请用地图确认营业状态</div>
                  </div>
                  <button type="button" className="btn btn-sm btn-primary" disabled={Boolean(busy)} onClick={() => replaceMeal(f)}>
                    {busy === `meal-${f.id}` ? <Loader2 size={14} className="spin" /> : <CheckCircle2 size={14} />} 选择
                  </button>
                </div>
              ))}
          </div>
        )}
      </Modal>

      {/* Edit item modal */}
      <Modal open={Boolean(editItem)} title={editItem?.type === "meal" ? "编辑用餐备注" : "编辑行程项目"} subtitle="修改后会保存并自动刷新当天时间线" onClose={() => setEditItem(null)} size="md" busy={busy === "edit"}
        footer={<><button type="button" className="btn" onClick={() => setEditItem(null)} disabled={busy === "edit"}>取消</button><button type="button" className="btn btn-primary" onClick={saveEdit} disabled={busy === "edit"}>{busy === "edit" ? <Loader2 size={14} className="spin" /> : null} 保存并重排时间</button></>}>
        {editItem && (
          <>
            {(editItem.type === "rest" || editItem.type === "attraction") && (
              <label className="field"><span>标题</span><input value={editForm.title} onChange={(e) => setEditForm((f) => ({ ...f, title: e.target.value }))} disabled={editItem.type === "attraction" && !editItem.is_custom} /></label>
            )}
            <div className="form-grid">
              <label className="field"><span>游玩/用餐时长（分钟）</span><input type="number" min={0} max={1440} value={editForm.duration_min} onChange={(e) => setEditForm((f) => ({ ...f, duration_min: Number(e.target.value) }))} /></label>
              <label className="field"><span>人均费用（元）</span><input type="number" min={0} value={editForm.cost} onChange={(e) => setEditForm((f) => ({ ...f, cost: Number(e.target.value) }))} /></label>
            </div>
            <label className="field"><span>备注 / 用餐安排说明</span><textarea rows={3} value={editForm.notes} onChange={(e) => setEditForm((f) => ({ ...f, notes: e.target.value }))} placeholder="例如：提前 10 分钟到门口集合；不吃辣，已备注微辣" /></label>
            <p className="small muted">提示：修改后的费用会计入预算与评分；顺序调整请使用卡片上的 ↑ ↓ 按钮。</p>
          </>
        )}
      </Modal>

      {/* Audio guide modal (built-in local Piper TTS) */}
      <Modal
        open={audioOpen}
        title={`第 ${currentDay?.day} 天 · 语音导览`}
        subtitle="内置本地 Piper 华颜模型合成 MP3；可修改讲解文本后重新生成（≤1500 字）"
        onClose={() => setAudioOpen(false)}
        size="md"
        busy={audioBusy}
        footer={<>
          <button type="button" className="btn" onClick={() => setAudioOpen(false)} disabled={audioBusy}>关闭</button>
          {audioUrl && <a className="btn btn-soft" href={audioUrl} download={`第${currentDay?.day}天语音导览.mp3`}><Download size={14} /> 下载 MP3</a>}
          <button type="button" className="btn btn-primary" onClick={generateAudio} disabled={audioBusy || !audioText.trim() || localAiAvailable === false}>
            {audioBusy ? <Loader2 size={14} className="spin" /> : <AudioLines size={14} />} {audioBusy ? "正在合成语音（约 5-15 秒）…" : audioUrl ? "重新生成语音" : "生成语音"}
          </button>
        </>}
      >
        <label className="field">
          <span>讲解文本（可自由修改，例如加入集合时间、预约提醒）</span>
          <textarea rows={8} value={audioText} onChange={(e) => setAudioText(e.target.value)} maxLength={1500} placeholder="第1天，我们将游览……" />
          <span className="hint">{audioText.length} / 1500 字 · {localAiAvailable === false ? "当前部署未启用内置本地语音合成。" : "语音由本机 Piper 华颜合成，不上传到云端。"}</span>
        </label>
        {audioError && <div className="alert alert-error" role="alert">{audioError}</div>}
        {audioUrl ? (
          <div className="audio-result">
            <div className="row gap-6 small" style={{ fontWeight: 700, color: "var(--ok)", marginBottom: 8 }}><CheckCircle2 size={15} /> 语音已生成，可直接播放或下载</div>
            <audio controls src={audioUrl} style={{ width: "100%" }} />
            <p className="tiny muted mt-8" style={{ marginBottom: 0 }}>合成完成后你也可以修改文本并重新生成；语音内容是行程摘要，不替代景区官方讲解。</p>
          </div>
        ) : (
          <p className="small muted" style={{ marginBottom: 0 }}>点击“生成语音”后，本地模型会把上面的文本合成为中文语音讲解（MP3）。若本地 AI 网关未启动，会提示无法连接而不会生成假音频。</p>
        )}
      </Modal>
    </div>
  );
}
