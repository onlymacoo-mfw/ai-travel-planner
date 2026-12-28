import { useCallback, useEffect, useMemo, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { AlertTriangle, Clock, Info, Layers, Loader2, MapPin, Navigation, RefreshCw, Route, UtensilsCrossed } from "lucide-react";
import { get, post } from "../lib/api";
import { errorMessage, MODE_LABELS, money, shortDate } from "../lib/format";
import { RouteMap, type MapPoint, type MapRouteLine } from "../components/RouteMap";
import type { DayPlan, HikingRouteDetail, PlanItem } from "../lib/types";
import { useToast } from "../context/ToastContext";
import type { TripContextValue } from "./TripLayout";

const DAY_COLORS = ["#0f766e", "#2563eb", "#d97706", "#7c3aed", "#db2777", "#0891b2", "#65a30d", "#ea580c"];

interface RouteLeg {
  from_index: number; to_index: number; mode: string; mode_label: string; distance_km: number;
  duration_min: number; source: string; note?: string;
}
interface RouteResult {
  mode: string; mode_label: string; source: string; source_label: string; distance_km: number;
  duration_min: number; geometry: [number, number][]; legs: RouteLeg[]; warning?: string | null;
}

function itemLoc(item: PlanItem): { lat: number; lon: number } | null {
  if (item.lat == null || item.lon == null) return null;
  const lat = Number(item.lat), lon = Number(item.lon);
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  return { lat, lon };
}

export function TripMap() {
  const ctx = useOutletContext<TripContextValue>();
  const { trip, selectedPlan } = ctx;
  const { toast } = useToast();
  const plan = selectedPlan;
  const days = plan?.itinerary?.days || [];
  const [activeDayNo, setActiveDayNo] = useState<number>(days[0]?.day || 1);
  const [mode, setMode] = useState(plan?.itinerary?.transport_mode || trip.constraints?.transport || "public_transit");
  const [showAll, setShowAll] = useState(false);
  const [tileUrl, setTileUrl] = useState("https://tile.openstreetmap.de/{z}/{x}/{y}.png");
  const [route, setRoute] = useState<RouteResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [routeError, setRouteError] = useState("");
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    get<{ tile_url: string }>("/api/maps/config").then((r) => { if (r.tile_url) setTileUrl(r.tile_url); }).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!days.some((d) => d.day === activeDayNo)) setActiveDayNo(days[0]?.day || 1);
  }, [days, activeDayNo]);

  useEffect(() => {
    if (plan?.itinerary?.transport_mode) setMode(plan.itinerary.transport_mode);
  }, [plan?.id]);

  const currentDay: DayPlan | undefined = days.find((d) => d.day === activeDayNo) || days[0];

  const stay = plan?.accommodation || {};
  const stayPoint = stay.lat != null && stay.lon != null ? { lat: Number(stay.lat), lon: Number(stay.lon) } : null;

  const dayRoutePoints = useMemo(() => {
    if (!currentDay) return [] as { lat: number; lon: number; name: string; title: string; time?: string }[];
    const attrs = currentDay.items.filter((i) => i.type === "attraction").map((i) => ({ item: i, loc: itemLoc(i) })).filter((x) => x.loc) as { item: PlanItem; loc: { lat: number; lon: number } }[];
    attrs.sort((a, b) => String(a.item.time || "").localeCompare(String(b.item.time || "")));
    const list: { lat: number; lon: number; name: string; title: string; time?: string }[] = [];
    let anchor = stayPoint;
    if (!anchor && attrs.length > 0) anchor = attrs[0].loc;
    if (anchor) list.push({ ...anchor, name: stay.name || "住宿区域", title: stay.name || "住宿区域（起终点）" });
    attrs.forEach(({ item, loc }) => {
      if (list.length === 0 || Math.abs(list[list.length - 1].lat - loc.lat) > 1e-7 || Math.abs(list[list.length - 1].lon - loc.lon) > 1e-7) {
        list.push({ ...loc, name: item.title, title: item.title, time: item.time });
      }
    });
    if (anchor && list.length > 1) {
      const last = list[list.length - 1];
      if (Math.abs(last.lat - anchor.lat) > 1e-7 || Math.abs(last.lon - anchor.lon) > 1e-7) list.push({ ...anchor, name: stay.name || "住宿区域", title: stay.name || "住宿区域（返回）" });
    }
    return list;
  }, [currentDay, stay.name, stayPoint?.lat, stayPoint?.lon]);

  const fetchRoute = useCallback(async () => {
    if (showAll || !currentDay || dayRoutePoints.length < 2) { setRoute(null); setRouteError(""); return; }
    setLoading(true);
    setRouteError("");
    try {
      const res = await post<RouteResult>("/api/maps/route", {
        points: dayRoutePoints.map((p) => ({ lat: p.lat, lon: p.lon, name: p.name })),
        mode, city: trip.destination_name,
      });
      setRoute(res);
    } catch (err: any) {
      setRoute(null);
      setRouteError(errorMessage(err));
    } finally { setLoading(false); }
  }, [showAll, currentDay, dayRoutePoints, mode, trip.destination_name]);

  useEffect(() => { fetchRoute(); }, [fetchRoute, nonce]);

  const markers: MapPoint[] = useMemo(() => {
    if (showAll) {
      const pts: MapPoint[] = [];
      days.forEach((d, di) => {
        const color = DAY_COLORS[di % DAY_COLORS.length];
        const attrs = d.items.filter((i) => i.type === "attraction" && itemLoc(i)).sort((a, b) => String(a.time || "").localeCompare(String(b.time || "")));
        attrs.forEach((a, idx) => {
          const loc = itemLoc(a)!;
          pts.push({ ...loc, label: `${idx + 1}`, title: `第${d.day}天 · ${a.title}`, subtitle: `${a.time || ""} · ${shortDate(d.date)}`, kind: "day", color });
        });
      });
      return pts;
    }
    if (!currentDay) return [];
    const pts: MapPoint[] = [];
    if (stayPoint) pts.push({ ...stayPoint, label: "宿", title: stay.name || "住宿区域", subtitle: `参考均价 ${money(stay.avg_price)}/间/晚`, kind: "stay" });
    const attrs = currentDay.items.filter((i) => i.type === "attraction").sort((a, b) => String(a.time || "").localeCompare(String(b.time || "")));
    attrs.forEach((a, idx) => {
      const loc = itemLoc(a);
      if (loc) pts.push({ ...loc, label: String(idx + 1), title: a.title, subtitle: `${a.time || ""}-${a.end_time || ""} · ${a.category || "景点"}`, kind: "attraction" });
    });
    currentDay.items.filter((i) => i.type === "meal").forEach((m) => {
      const loc = itemLoc(m);
      if (loc) pts.push({ ...loc, label: "餐", title: `${m.label || "用餐"} · ${m.title}`, subtitle: `${m.time || ""} · 人均 ${money(m.cost)}`, kind: "meal" });
    });
    return pts;
  }, [showAll, days, currentDay, stayPoint?.lat, stayPoint?.lon, stay.name, stay.avg_price]);

  const dayHikingKey = useMemo(() => {
    const items = showAll ? days.flatMap((d) => d.items) : (currentDay?.items || []);
    const ids = Array.from(new Set(items.filter((i) => i.type === "attraction" && i.kind === "hiking" && i.hiking_route_id != null).map((i) => Number(i.hiking_route_id))));
    return ids.sort((a, b) => a - b).join(",");
  }, [showAll, days, currentDay]);
  const [hikingLines, setHikingLines] = useState<MapRouteLine[]>([]);

  useEffect(() => {
    let cancelled = false;
    const ids = dayHikingKey ? dayHikingKey.split(",").map(Number).filter((n) => Number.isFinite(n)) : [];
    if (!ids.length) { setHikingLines([]); return undefined; }
    Promise.all(ids.map((id) => get<HikingRouteDetail>(`/api/hiking/routes/${id}`).catch(() => null))).then((list) => {
      if (cancelled) return;
      const lines: MapRouteLine[] = [];
      list.forEach((d) => {
        if (!d) return;
        (d.segments || []).forEach((seg) => {
          if (seg && seg.length >= 2) lines.push({ geometry: seg, color: "#b45309", dashed: false });
        });
      });
      setHikingLines(lines);
    });
    return () => { cancelled = true; };
  }, [dayHikingKey]);

  const routeLines: MapRouteLine[] = useMemo(() => {
    if (showAll) {
      const lines: MapRouteLine[] = [];
      days.forEach((d, di) => {
        const color = DAY_COLORS[di % DAY_COLORS.length];
        const pts = d.items.filter((i) => i.type === "attraction" && itemLoc(i)).sort((a, b) => String(a.time || "").localeCompare(String(b.time || ""))).map((i) => itemLoc(i)!);
        const chain = [...(stayPoint ? [stayPoint] : []), ...pts, ...(stayPoint && pts.length ? [stayPoint] : [])];
        if (chain.length >= 2) lines.push({ geometry: chain.map((p) => [p.lon, p.lat] as [number, number]), color, dashed: true });
      });
      return [...lines, ...hikingLines];
    }
    const base: MapRouteLine[] = route
      ? [{ geometry: route.geometry, color: route.source === "estimate" ? "#64748b" : "#0f766e", dashed: route.source === "estimate" }]
      : [];
    return [...base, ...hikingLines];
  }, [showAll, days, route, stayPoint?.lat, stayPoint?.lon, hikingLines]);

  if (!plan || !currentDay) return <div className="section-card empty-state"><p>当前行程暂无可展示路线的方案。</p></div>;

  const fitKey = showAll ? `all-${plan.id}-${plan.updated_at}-${dayHikingKey}` : `day-${currentDay.day}-${mode}-${route?.source || "none"}-${route?.distance_km || 0}-${nonce}-${dayHikingKey}`;
  const meals = currentDay.items.filter((i) => i.type === "meal");

  return (
    <div>
      <div className="day-chips">
        {days.map((d) => (
          <button key={d.day} type="button" className={`day-chip ${!showAll && d.day === activeDayNo ? "active" : ""}`} onClick={() => { setShowAll(false); setActiveDayNo(d.day); }}>
            <div className="dc-day">Day {d.day}</div>
            <div className="dc-date">{shortDate(d.date)} · {d.items.filter((i) => i.type === "attraction").length} 景点</div>
          </button>
        ))}
        <button type="button" className={`day-chip ${showAll ? "active" : ""}`} onClick={() => setShowAll(true)}>
          <div className="dc-day"><Layers size={14} style={{ verticalAlign: "-2px" }} /> 全部天数</div>
          <div className="dc-date">总览连线</div>
        </button>
      </div>

      <div className="map-layout">
        <section className="card map-card">
          <div className="map-toolbar">
            <div className="row gap-8 wrap">
              <strong style={{ fontSize: 14 }}>{showAll ? "全部天数路线总览" : `第 ${currentDay.day} 天路线 · ${shortDate(currentDay.date)} ${currentDay.weekday}`}</strong>
              {!showAll && route && <span className={`badge ${route.source === "estimate" ? "badge-amber" : "badge-teal"}`}>{route.source_label}</span>}
              {!showAll && dayHikingKey && <span className="badge badge-amber">已叠加徒步轨迹（内置）</span>}
            </div>
            {!showAll && (
              <div className="row gap-8 wrap">
                <label className="row gap-6 small muted" style={{ fontWeight: 600 }}>交通方式
                  <select value={mode} onChange={(e) => setMode(e.target.value)} style={{ width: "auto", padding: "6px 9px", fontSize: 12.5 }} aria-label="路线交通方式">
                    {Object.entries(MODE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </label>
                <button type="button" className="btn btn-sm btn-soft" onClick={() => setNonce((n) => n + 1)} disabled={loading}>
                  {loading ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />} 刷新路线
                </button>
              </div>
            )}
          </div>
          <div className="map-canvas-wrap">
            <RouteMap points={markers} routes={routeLines} tileUrl={tileUrl} fitKey={fitKey} />
            {loading && <div className="map-overlay-badge"><Loader2 size={13} className="spin" style={{ verticalAlign: "-2px" }} /> 正在调用路线规划服务…</div>}
            {!loading && !showAll && route?.warning && <div className="map-overlay-badge"><AlertTriangle size={13} style={{ verticalAlign: "-2px", color: "var(--warn)" }} /> {route.warning}</div>}
          </div>
        </section>

        <aside className="planner-side">
          {showAll ? (
            <section className="section-card">
              <div className="section-title"><h3><Layers size={18} /> 多日路线总览</h3></div>
              <p className="small muted" style={{ lineHeight: 1.7 }}>每条彩色虚线代表一天的游览顺序（住宿点 → 景点 → 返回住宿点），用于快速判断各天片区是否合理。选择某一天可查看真实路径规划、距离与用时。</p>
              {days.map((d, di) => (
                <div key={d.day} className="row-between" style={{ padding: "8px 0", borderBottom: "1px dashed var(--border)" }}>
                  <div className="row gap-8">
                    <span style={{ width: 12, height: 12, borderRadius: 4, background: DAY_COLORS[di % DAY_COLORS.length], display: "inline-block" }} />
                    <div><strong className="small">第 {d.day} 天 · {shortDate(d.date)}</strong><div className="tiny muted">{d.title}</div></div>
                  </div>
                  <button type="button" className="btn btn-sm" onClick={() => { setShowAll(false); setActiveDayNo(d.day); }}>看当天</button>
                </div>
              ))}
            </section>
          ) : (
            <>
              <section className="section-card">
                <div className="section-title" style={{ marginBottom: 8 }}><h3><Navigation size={18} /> 路线信息</h3></div>
                {routeError && <div className="alert alert-error">{routeError}</div>}
                {route ? (
                  <>
                    <div className="route-summary">
                      <div className="route-stat"><div className="rs-label">总里程</div><div className="rs-value">{route.distance_km} <small className="muted" style={{ fontSize: 11 }}>km</small></div></div>
                      <div className="route-stat"><div className="rs-label">预计用时</div><div className="rs-value">{route.duration_min} <small className="muted" style={{ fontSize: 11 }}>分</small></div></div>
                      <div className="route-stat"><div className="rs-label">路段数</div><div className="rs-value">{route.legs.length}</div></div>
                    </div>
                    {route.source === "estimate" ? (
                      <div className="alert alert-warn small" style={{ marginBottom: 10 }}>当前为离线估算（直线距离×道路系数），不是真实导航。公交/地铁精确路线需在“系统设置 → 服务配置”填写高德 Web 服务 Key；步行/自驾/打车已接入 OSRM。</div>
                    ) : (
                      <div className="alert alert-ok small" style={{ marginBottom: 10 }}><Info size={13} style={{ verticalAlign: "-2px" }} /> 数据来源：{route.source_label}。结果不含实时路况与临时封路，出发前请再用导航 App 确认。</div>
                    )}
                    <div className="leg-list">
                      {route.legs.map((leg, i) => (
                        <div key={i} className="leg-item">
                          <span className="leg-num">{i + 1}</span>
                          <div>
                            <div className="leg-title">{dayRoutePoints[leg.from_index]?.name || `第${leg.from_index + 1}站`} → {dayRoutePoints[leg.to_index]?.name || `第${leg.to_index + 1}站`}</div>
                            <div className="leg-sub">{leg.mode_label} · 约 {leg.distance_km} km · {leg.duration_min} 分钟 · {leg.source === "osrm" ? "OSRM" : leg.source === "amap" ? "高德" : "估算"}</div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </>
                ) : !loading && dayRoutePoints.length < 2 ? (
                  <p className="small muted">当天可定位的景点不足两个，无法生成路线。可在每日行程页添加景点，或在目的地档案中检查坐标。</p>
                ) : null}
              </section>

              <section className="section-card">
                <div className="section-title" style={{ marginBottom: 8 }}><h3><UtensilsCrossed size={18} /> 当天餐饮与住宿动线</h3></div>
                {meals.map((m) => (
                  <div key={m.id} className="alt-card">
                    <span className="rest-icon" style={{ background: "var(--warn-soft)" }}>🍽️</span>
                    <div><div className="alt-name">{m.label} · {m.title}</div><div className="alt-reason">{m.time} · 人均 {money(m.cost)} · {m.area || "按动线就近安排"}</div></div>
                  </div>
                ))}
                <div className="alt-card">
                  <span className="rest-icon" style={{ background: "var(--primary-soft)" }}>🏨</span>
                  <div><div className="alt-name">住宿 · {stay.name || "未定"}</div><div className="alt-reason">参考 {money(stay.avg_price)}/间/晚 · {stay.reason || "按方案动线推荐"}</div></div>
                </div>
                <p className="tiny muted mt-8">餐饮由规划引擎按当天景点动线就近匹配；住宿为推荐片区，具体酒店请在预订平台按评分、位置与实时价格核实。</p>
              </section>
            </>
          )}

          <section className="section-card">
            <div className="section-title" style={{ marginBottom: 6 }}><h3 style={{ fontSize: 15 }}><Info size={17} /> 地图说明</h3></div>
            <p className="small muted" style={{ lineHeight: 1.7 }}>地图瓦片来自 OpenStreetMap（可在系统设置改为其他瓦片地址）。景点坐标为 WGS84 近似位置，动态研究得到的景点坐标可能为估算，已在地图/行程中提示。</p>
            <div className="row gap-6 wrap mt-8">
              <span className="route-legend"><span className="map-marker-pin pin-stay" style={{ background: "#0f172a", width: 18, height: 18, borderRadius: "50%", fontSize: 9 }}><span>宿</span></span> 住宿</span>
              <span className="route-legend"><span className="map-marker-pin" style={{ background: "#0f766e", width: 18, height: 18, fontSize: 9 }}><span>1</span></span> 景点顺序</span>
              <span className="route-legend"><span className="map-marker-pin pin-meal" style={{ background: "#d97706", width: 18, height: 18, borderRadius: "50%", fontSize: 9 }}><span>餐</span></span> 餐饮</span>
            </div>
          </section>
        </aside>
      </div>
    </div>
  );
}
