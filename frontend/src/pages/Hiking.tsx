import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertTriangle, ArrowRight, Calendar, CheckCircle2, Clock, Compass, Flame, Footprints, Info, Layers, Loader2,
  Map as MapIcon, MapPin, Mountain, Plus, Route as RouteIcon, Search, Star, TrendingUp, X,
} from "lucide-react";
import { get, post } from "../lib/api";
import { errorMessage, shortDate } from "../lib/format";
import { Modal } from "../components/Modal";
import { RouteMap, type MapPoint, type MapRouteLine } from "../components/RouteMap";
import { useToast } from "../context/ToastContext";
import type {
  HikingRouteDetail, HikingRouteList, HikingRouteSummary, Plan, Trip,
} from "../lib/types";

const DIFF_COLORS: Record<string, string> = {
  easy: "badge-green", moderate: "badge-teal", hard: "badge-amber", expert: "badge-red",
};

function gainText(v: number | null | undefined): string {
  return v == null ? "暂无数据" : `${v} m`;
}

function OfflineTrailMap({ detail }: { detail: HikingRouteDetail }) {
  const map = useMemo(() => {
    const pts: [number, number][] = [];
    (detail.segments || []).forEach((seg) => seg.forEach((p) => pts.push([Number(p[0]), Number(p[1])])));
    if (!pts.length) return null;
    let minLon = Infinity, maxLon = -Infinity, minLat = Infinity, maxLat = -Infinity;
    pts.forEach(([lon, lat]) => {
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) return;
      minLon = Math.min(minLon, lon); maxLon = Math.max(maxLon, lon);
      minLat = Math.min(minLat, lat); maxLat = Math.max(maxLat, lat);
    });
    const midLat = (minLat + maxLat) / 2;
    const kx = Math.cos((midLat * Math.PI) / 180);
    const spanX = Math.max((maxLon - minLon) * kx, 0.002);
    const spanY = Math.max(maxLat - minLat, 0.002);
    const W = 640, H = 300, P = 26;
    const scale = Math.min((W - 2 * P) / spanX, (H - 2 * P) / spanY);
    const cx = (minLon + maxLon) / 2, cy = (minLat + maxLat) / 2;
    const project = (lon: number, lat: number): [number, number] => [
      W / 2 + (lon - cx) * kx * scale,
      H / 2 - (lat - cy) * scale,
    ];
    const lines = (detail.segments || []).map((seg) => seg.map((p) => project(Number(p[0]), Number(p[1]))));
    const waypoints = (detail.waypoints || []).map((w) => ({ ...w, x: project(Number(w.lon), Number(w.lat))[0], y: project(Number(w.lon), Number(w.lat))[1] }));
    const widthKm = spanX * 111.0;
    const kmPerPx = widthKm / (W - 2 * P);
    const nice = [0.2, 0.5, 1, 2, 5, 10, 20, 50, 100].find((n) => n >= kmPerPx * 90) || 100;
    return { W, H, lines, waypoints, scaleKm: nice, scalePx: nice / Math.max(kmPerPx, 1e-9) };
  }, [detail]);

  const profile = useMemo(() => {
    const data = (detail.elevation_profile || []).filter((p) => Number.isFinite(Number(p.d)) && Number.isFinite(Number(p.ele)));
    if (data.length < 2) return null;
    const W = 640, H = 150, P = 28;
    const maxD = Math.max(...data.map((p) => Number(p.d)), 1);
    const minE = Math.min(...data.map((p) => Number(p.ele)));
    const maxE = Math.max(...data.map((p) => Number(p.ele)));
    const spanE = Math.max(maxE - minE, 20);
    const x = (d: number) => P + (d / maxD) * (W - 2 * P);
    const y = (e: number) => H - 24 - ((e - minE) / spanE) * (H - 52);
    const line = data.map((p) => `${x(Number(p.d)).toFixed(1)},${y(Number(p.ele)).toFixed(1)}`).join(" ");
    const area = `${P},${H - 24} ${line} ${(W - P).toFixed(1)},${H - 24}`;
    return { W, H, P, line, area, maxD, minE, maxE };
  }, [detail]);

  return (
    <div className="offline-map-wrap">
      <div className="offline-map-svg">
        <div className="row-between gap-8 wrap mb-8">
          <strong className="small"><MapIcon size={14} style={{ verticalAlign: "-2px" }} /> 离线路线示意图（内置轨迹坐标）</strong>
          <span className="tiny muted">不依赖网络与地图瓦片，离线也能看路线走向</span>
        </div>
        {!map ? <div className="empty-state" style={{ padding: 18 }}>该路线暂无内置轨迹坐标。</div> : (
          <svg viewBox={`0 0 ${map.W} ${map.H}`} role="img" aria-label={`${detail.name} 离线路线示意图`}>
            <defs>
              <pattern id="offlineGrid" width="32" height="32" patternUnits="userSpaceOnUse">
                <path d="M 32 0 L 0 0 0 32" fill="none" stroke="#dbe5dd" strokeWidth="0.6" />
              </pattern>
            </defs>
            <rect x="0" y="0" width={map.W} height={map.H} rx="10" fill="#f2f7f3" />
            <rect x="0" y="0" width={map.W} height={map.H} rx="10" fill="url(#offlineGrid)" />
            {map.lines.map((pts, idx) => (
              <polyline key={idx} points={pts.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ")} fill="none" stroke="#0f766e" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" opacity="0.9" />
            ))}
            {map.waypoints.map((w, idx) => {
              const isStart = w.kind !== "end";
              return (
                <g key={`${w.name}-${idx}`}>
                  <circle cx={w.x} cy={w.y} r="7" fill={isStart ? "#059669" : "#dc2626"} stroke="#fff" strokeWidth="2" />
                  <text x={w.x} y={w.y + 3.5} textAnchor="middle" fontSize="9" fill="#fff" fontWeight="700">{isStart ? "起" : "终"}</text>
                  <text x={w.x + 10} y={w.y - 8} fontSize="11" fill="#1f2937" fontWeight="600">{w.name}</text>
                </g>
              );
            })}
            <g transform={`translate(${map.W - 34}, 30)`}>
              <path d="M0,-14 L7,8 L0,4 L-7,8 Z" fill="#0f766e" />
              <text x="0" y="22" textAnchor="middle" fontSize="10" fill="#0f766e" fontWeight="700">N</text>
            </g>
            <g transform={`translate(22, ${map.H - 18})`}>
              <line x1="0" y1="0" x2={Math.max(24, Math.min(map.scalePx, 160))} y2="0" stroke="#334155" strokeWidth="2" />
              <line x1="0" y1="-4" x2="0" y2="4" stroke="#334155" strokeWidth="2" />
              <line x1={Math.max(24, Math.min(map.scalePx, 160))} y1="-4" x2={Math.max(24, Math.min(map.scalePx, 160))} y2="4" stroke="#334155" strokeWidth="2" />
              <text x={Math.max(24, Math.min(map.scalePx, 160)) + 6} y="4" fontSize="10" fill="#334155">约 {map.scaleKm} km</text>
            </g>
          </svg>
        )}
      </div>
      <div className="offline-map-svg mt-10">
        <div className="row-between gap-8 wrap mb-8">
          <strong className="small"><TrendingUp size={14} style={{ verticalAlign: "-2px" }} /> 海拔剖面（估算）</strong>
          {profile && <span className="tiny muted">海拔 {profile.minE}–{profile.maxE} m · 全程约 {profile.maxD} km</span>}
        </div>
        {!profile ? <div className="tiny muted">暂无海拔剖面数据（以现场与官方轨迹为准）。</div> : (
          <svg viewBox={`0 0 ${profile.W} ${profile.H}`} role="img" aria-label={`${detail.name} 海拔剖面图`}>
            <rect x="0" y="0" width={profile.W} height={profile.H} rx="10" fill="#f8fafc" />
            {[0, 0.5, 1].map((r) => {
              const yy = 26 + r * (profile.H - 52);
              return <line key={r} x1={profile.P} y1={yy} x2={profile.W - profile.P} y2={yy} stroke="#e2e8f0" strokeDasharray="4 4" />;
            })}
            <polygon points={profile.area} fill="#0f766e" opacity="0.16" />
            <polyline points={profile.line} fill="none" stroke="#0f766e" strokeWidth="2.4" strokeLinejoin="round" />
            <text x={profile.P} y="16" fontSize="10" fill="#64748b">{profile.maxE} m</text>
            <text x={profile.P} y={profile.H - 6} fontSize="10" fill="#64748b">{profile.minE} m</text>
            <text x={profile.W - profile.P} y={profile.H - 6} textAnchor="end" fontSize="10" fill="#64748b">{profile.maxD} km</text>
          </svg>
        )}
      </div>
    </div>
  );
}

export function Hiking() {
  const { toast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const [data, setData] = useState<HikingRouteList | null>(null);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [region, setRegion] = useState("");
  const [province, setProvince] = useState("");
  const [difficulty, setDifficulty] = useState("");
  const [sort, setSort] = useState("rating");
  const [onlySingle, setOnlySingle] = useState(false);

  const [tileUrl, setTileUrl] = useState("https://tile.openstreetmap.de/{z}/{x}/{y}.png");
  const [detail, setDetail] = useState<HikingRouteDetail | null>(null);
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [mapMode, setMapMode] = useState<"online" | "offline">(() => (typeof navigator !== "undefined" && navigator.onLine === false ? "offline" : "online"));

  const [addOpen, setAddOpen] = useState(false);
  const [addTarget, setAddTarget] = useState<HikingRouteSummary | HikingRouteDetail | null>(null);
  const [trips, setTrips] = useState<Trip[]>([]);
  const [tripsLoading, setTripsLoading] = useState(false);
  const [tripId, setTripId] = useState("");
  const [tripDetail, setTripDetail] = useState<Trip | null>(null);
  const [planId, setPlanId] = useState("");
  const [day, setDay] = useState("1");
  const [addBusy, setAddBusy] = useState(false);
  const [addError, setAddError] = useState("");
  const openedRouteParam = useRef("");

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(q.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    get<{ tile_url: string }>("/api/maps/config").then((r) => { if (r.tile_url) setTileUrl(r.tile_url); }).catch(() => undefined);
  }, []);

  const loadRoutes = useCallback(async () => {
    setLoading(true);
    setListError("");
    try {
      const params = new URLSearchParams();
      if (query) params.set("q", query);
      if (region) params.set("region", region);
      if (province) params.set("province", province);
      if (difficulty) params.set("difficulty", difficulty);
      params.set("sort", sort);
      params.set("limit", "100");
      const res = await get<HikingRouteList>(`/api/hiking/routes?${params.toString()}`);
      setData(res);
    } catch (err: any) {
      setListError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [query, region, province, difficulty, sort]);

  useEffect(() => { loadRoutes(); }, [loadRoutes]);

  const openDetail = useCallback(async (routeId: number, syncUrl = true) => {
    setDetailOpen(true);
    setDetail(null);
    setDetailLoading(true);
    try {
      const res = await get<HikingRouteDetail>(`/api/hiking/routes/${routeId}`);
      setDetail(res);
      if (syncUrl) {
        const next = new URLSearchParams(searchParams);
        next.set("route", String(routeId));
        setSearchParams(next, { replace: true });
      }
    } catch (err: any) {
      toast(errorMessage(err), "error");
      setDetailOpen(false);
    } finally {
      setDetailLoading(false);
    }
  }, [searchParams, setSearchParams, toast]);

  useEffect(() => {
    const rid = searchParams.get("route");
    if (rid && /^\d+$/.test(rid) && openedRouteParam.current !== rid) {
      openedRouteParam.current = rid;
      openDetail(Number(rid), false);
    }
  }, [searchParams, openDetail]);

  const closeDetail = () => {
    setDetailOpen(false);
    setDetail(null);
    if (searchParams.get("route")) {
      const next = new URLSearchParams(searchParams);
      next.delete("route");
      setSearchParams(next, { replace: true });
    }
  };

  const loadTrip = useCallback(async (id: string) => {
    if (!id) { setTripDetail(null); setPlanId(""); return; }
    try {
      const res = await get<Trip>(`/api/trips/${id}`);
      setTripDetail(res);
      const plans = res.plans || [];
      const selected = plans.find((p) => p.id === res.selected_plan_id) || plans[0];
      setPlanId(selected ? String(selected.id) : "");
      const days = selected?.itinerary?.days || [];
      setDay(String(days[0]?.day || 1));
    } catch (err: any) {
      setTripDetail(null); setPlanId(""); setAddError(errorMessage(err));
    }
  }, []);

  const openAdd = async (route: HikingRouteSummary | HikingRouteDetail) => {
    setDetailOpen(false);
    setDetail(null);
    if (searchParams.get("route")) {
      const next = new URLSearchParams(searchParams);
      next.delete("route");
      setSearchParams(next, { replace: true });
    }
    setAddTarget(route);
    setAddOpen(true);
    setAddError("");
    setTripsLoading(true);
    setTripDetail(null);
    setPlanId("");
    try {
      const res = await get<{ trips: Trip[] }>("/api/trips");
      const editable = (res.trips || []).filter((t) => !t.access_role || t.access_role === "owner" || t.access_role === "editor");
      setTrips(editable);
      if (editable[0]) {
        setTripId(String(editable[0].id));
        await loadTrip(String(editable[0].id));
      } else {
        setTripId("");
      }
    } catch (err: any) {
      setAddError(errorMessage(err));
    } finally {
      setTripsLoading(false);
    }
  };

  const confirmAdd = async () => {
    if (!addTarget || !tripId || !planId || !day) return;
    setAddBusy(true);
    setAddError("");
    try {
      await post(`/api/trips/${tripId}/plans/${planId}/hiking`, { route_id: addTarget.id, day: Number(day) });
      toast(`已将「${addTarget.name}」加入第 ${day} 天（徒步日），已替换当天原有景点并重排接驳/餐食`, "success");
      setAddOpen(false);
    } catch (err: any) {
      setAddError(errorMessage(err));
    } finally {
      setAddBusy(false);
    }
  };

  const routes = useMemo(() => {
    const list = data?.routes || [];
    return onlySingle ? list.filter((r) => r.suggested_days <= 1) : list;
  }, [data, onlySingle]);

  const singleCount = useMemo(() => (data?.routes || []).filter((r) => r.suggested_days <= 1).length, [data]);
  const plans: Plan[] = tripDetail?.plans || [];
  const currentPlan = plans.find((p) => String(p.id) === planId);
  const days = currentPlan?.itinerary?.days || [];
  const detailPoints: MapPoint[] = useMemo<MapPoint[]>(() => {
    if (!detail) return [];
    return (detail.waypoints || []).map((w) => ({
      lat: Number(w.lat), lon: Number(w.lon), label: w.kind === "end" ? "终" : "起", title: w.name,
      subtitle: w.note || (w.kind === "end" ? "轨迹终点" : "轨迹起点（以现场为准）"),
      kind: "attraction" as const, color: w.kind === "end" ? "#dc2626" : "#059669",
    })).filter((p) => Number.isFinite(p.lat) && Number.isFinite(p.lon));
  }, [detail]);
  const detailLines: MapRouteLine[] = useMemo(() => {
    if (!detail) return [];
    return (detail.segments || []).map((seg) => ({ geometry: seg, color: "#0f766e" }));
  }, [detail]);

  return (
    <div className="hiking-page">
      <div className="page-head">
        <div>
          <h1><Mountain size={26} style={{ verticalAlign: "-4px", marginRight: 8 }} />全国徒步专题</h1>
          <p>内置全国热门徒步路线库：真实轨迹、里程/爬升/耗时估算、离线示意图与海拔剖面；可一键把单日路线安排进你的行程，AI 助手也支持推荐与插入徒步日。</p>
        </div>
        <div className="page-actions">
          <Link to="/assistant" className="btn btn-soft"><Footprints size={15} /> 问 AI 助手推荐徒步</Link>
        </div>
      </div>

      <div className="hiking-hero section-card">
        <div className="hiking-hero-stats">
          <div><span className="hh-num">{data?.all_total ?? "—"}</span><span className="hh-label">条内置路线</span></div>
          <div><span className="hh-num">{data?.facets?.regions?.length ?? "—"}</span><span className="hh-label">大区域覆盖</span></div>
          <div><span className="hh-num">{data?.facets?.provinces?.length ?? "—"}</span><span className="hh-label">个省/自治区/直辖市</span></div>
          <div><span className="hh-num">{singleCount}</span><span className="hh-label">条单日可安排</span></div>
        </div>
        <div className="alert alert-info small" style={{ marginBottom: 0 }}>
          <Info size={14} style={{ verticalAlign: "-2px" }} /> 路线轨迹来自 OpenStreetMap（© OpenStreetMap contributors，ODbL 1.0）；里程、爬升与耗时为估算；评分/热度为内置编辑推荐分（非平台实时榜单）。出行前请查询当地天气、景区公告与开放/封山信息，请勿进入未开放区域。
        </div>
      </div>

      <section className="section-card mb-16">
        <div className="hiking-toolbar">
          <div className="search-box" style={{ flex: "1 1 240px", maxWidth: 360 }}>
            <Search size={16} />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="搜索路线名、省份、城市、亮点，如 古道 / 雪山 / 杭州" aria-label="搜索徒步路线" />
          </div>
          <select value={region} onChange={(e) => { setRegion(e.target.value); setProvince(""); }} aria-label="按区域筛选" style={{ width: "auto", minWidth: 110 }}>
            <option value="">全部区域</option>
            {(data?.facets?.regions || []).map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
          </select>
          <select value={province} onChange={(e) => setProvince(e.target.value)} aria-label="按省份筛选" style={{ width: "auto", minWidth: 130 }}>
            <option value="">全部省份</option>
            {(data?.facets?.provinces || []).filter((p) => !region || routes.some((x) => x.province === p.key && x.region === region)).map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
          </select>
          <select value={difficulty} onChange={(e) => setDifficulty(e.target.value)} aria-label="按难度筛选" style={{ width: "auto", minWidth: 110 }}>
            <option value="">全部难度</option>
            {(data?.facets?.difficulties || []).map((d) => <option key={d.key} value={d.key}>{d.label}</option>)}
          </select>
          <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="排序方式" style={{ width: "auto", minWidth: 130 }}>
            <option value="rating">按推荐分排序</option>
            <option value="popularity">按热门度排序</option>
            <option value="days">按建议天数排序</option>
            <option value="distance">按里程从短到长</option>
            <option value="duration">按耗时从短到长</option>
          </select>
          <button type="button" className={`chip chip-button ${onlySingle ? "chip-active" : ""}`} onClick={() => setOnlySingle((v) => !v)} title="只显示建议单日完成的路线">
            <CheckCircle2 size={13} /> 仅看单日可安排
          </button>
          {(query || region || province || difficulty) && (
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => { setQ(""); setQuery(""); setRegion(""); setProvince(""); setDifficulty(""); }}>
              <X size={13} /> 清空筛选
            </button>
          )}
        </div>
      </section>

      {listError && <div className="alert alert-error mb-12">{listError}</div>}

      {loading && !data ? (
        <div className="section-card empty-state"><div className="loader-ring" /><p>正在加载徒步路线库…</p></div>
      ) : routes.length === 0 ? (
        <div className="section-card empty-state">
          <div className="empty-icon"><Mountain size={24} /></div>
          <h4>没有找到符合条件的徒步路线</h4>
          <p>试试减少筛选条件，或清空搜索词后再看看。</p>
        </div>
      ) : (
        <div className="hiking-grid">
          {routes.map((r) => (
            <article key={r.id} className="hiking-card" onClick={() => openDetail(r.id)}>
              <div className="hiking-card-head">
                <div style={{ minWidth: 0 }}>
                  <div className="hiking-card-title">{r.name}</div>
                  <div className="tiny muted">{r.name_en || "OpenStreetMap trail"}</div>
                </div>
                <div className="hiking-score" title={`${r.rating_source}（热度 ${r.popularity}）`}>
                  <Star size={14} fill="currentColor" /> {r.rating.toFixed(1)}
                </div>
              </div>
              <div className="row wrap gap-6 mb-8">
                <span className={`badge ${DIFF_COLORS[r.difficulty] || "badge-teal"}`}>难度 · {r.difficulty_label}</span>
                <span className="badge badge-gray">{r.region} · {r.province}{r.city && r.city !== r.province ? " · " + r.city : ""}</span>
                {r.suggested_days <= 1 ? <span className="badge badge-green">单日可安排</span> : <span className="badge badge-blue">建议 {r.suggested_days} 天</span>}
                {r.nearby_destination && <span className="badge badge-amber">近 {r.nearby_destination}</span>}
              </div>
              <div className="hiking-stats">
                <div><RouteIcon size={14} /><span>{r.distance_km} km</span></div>
                <div><TrendingUp size={14} /><span>爬升 {gainText(r.elevation_gain_m)}</span></div>
                <div><Clock size={14} /><span>参考 {r.duration_hours} 小时</span></div>
                <div><Flame size={14} /><span>热度 {r.popularity}</span></div>
              </div>
              <p className="hiking-highlight clamp-3">{r.highlights}</p>
              <div className="hiking-card-foot">
                <div className="row wrap gap-6">
                  {(r.tags || []).slice(0, 3).map((t) => <span key={t} className="chip tiny-chip">{t}</span>)}
                </div>
                <div className="row gap-6" onClick={(e) => e.stopPropagation()}>
                  <button type="button" className="btn btn-sm btn-soft" onClick={() => openDetail(r.id)}><Compass size={13} /> 轨迹/离线图</button>
                  <button type="button" className="btn btn-sm btn-primary" disabled={r.suggested_days > 1} title={r.suggested_days > 1 ? "多日路线（建议 " + r.suggested_days + " 天），暂不支持单日加入" : "把该路线作为一天徒步日加入行程"} onClick={() => openAdd(r)}>
                    <Plus size={13} /> {r.suggested_days > 1 ? "多日路线" : "加入行程"}
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      <p className="tiny muted mt-14" style={{ marginBottom: 0 }}>
        <Footprints size={12} style={{ verticalAlign: "-1px" }} /> 数据说明：共 {data?.all_total ?? 0} 条路线，当前筛选 {data?.total ?? 0} 条。评分与热门度为内置编辑推荐分，用于排序参考，不代表任何平台实时榜单；轨迹来自 OpenStreetMap（ODbL）。
      </p>

      {/* Route detail modal */}
      <Modal
        open={detailOpen}
        title={detail ? detail.name + " · 徒步路线详情" : "徒步路线详情"}
        subtitle={detail ? detail.region + " · " + detail.province + " " + detail.city + " ｜ 数据：OpenStreetMap（ODbL 1.0）" : "正在加载…"}
        onClose={closeDetail}
        size="xl"
        busy={detailLoading}
        footer={detail ? (
          <>
            <button type="button" className="btn" onClick={closeDetail}>关闭</button>
            <button type="button" className="btn btn-primary" disabled={detail.suggested_days > 1} title={detail.suggested_days > 1 ? "多日路线（建议 " + detail.suggested_days + " 天），暂不支持单日加入" : "加入行程作为一天徒步日"} onClick={() => openAdd(detail)}>
              <Plus size={14} /> {detail.suggested_days > 1 ? "多日路线（建议 " + detail.suggested_days + " 天）" : "加入行程（徒步日）"}
            </button>
          </>
        ) : undefined}
      >
        {detailLoading && !detail ? <div className="loader-inline"><span className="loader-ring" style={{ width: 18, height: 18, borderWidth: 2 }} /> 正在加载路线轨迹…</div> : null}
        {detail && (
          <div className="hiking-detail">
            <div className="hiking-detail-stats">
              <div><span className="hd-label">里程（估算）</span><strong>{detail.distance_km} km</strong></div>
              <div><span className="hd-label">累计爬升（估算）</span><strong>{gainText(detail.elevation_gain_m)}</strong></div>
              <div><span className="hd-label">参考耗时</span><strong>{detail.duration_hours} 小时</strong></div>
              <div><span className="hd-label">建议天数</span><strong>{detail.suggested_days <= 1 ? "单日可安排" : "建议 " + detail.suggested_days + " 天"}</strong></div>
              <div><span className="hd-label">难度</span><strong>{detail.difficulty_label}</strong></div>
              <div><span className="hd-label">推荐分 / 热度</span><strong>{detail.rating.toFixed(1)} / {detail.popularity}</strong></div>
            </div>
            <div className="row wrap gap-6 mb-10">
              {detail.is_loop && <span className="badge badge-teal">环线</span>}
              <span className="badge badge-gray">适宜季节：{detail.best_season || "以当地气候为准"}</span>
              {(detail.tags || []).map((t) => <span key={t} className="chip tiny-chip">{t}</span>)}
              <span className="badge badge-blue">{detail.rating_source}</span>
            </div>

            <div className="hiking-map-box">
              <div className="row-between wrap gap-8 mb-8">
                <strong className="small"><MapPin size={14} style={{ verticalAlign: "-2px" }} /> 路线地图</strong>
                <div className="seg-tabs">
                  <button type="button" className={"chip chip-button " + (mapMode === "online" ? "chip-active" : "")} onClick={() => setMapMode("online")}><MapIcon size={13} /> 在线地图</button>
                  <button type="button" className={"chip chip-button " + (mapMode === "offline" ? "chip-active" : "")} onClick={() => setMapMode("offline")}><Layers size={13} /> 离线示意图</button>
                </div>
              </div>
              {mapMode === "online" ? (
                <>
                  <div className="hiking-map-canvas">
                    <RouteMap points={detailPoints} routes={detailLines} tileUrl={tileUrl} fitKey={`hike-${detail.id}`} />
                  </div>
                  <p className="tiny muted mt-6" style={{ marginBottom: 0 }}>在线地图使用 OpenStreetMap 瓦片与内置轨迹坐标；无网络或瓦片加载慢时请切换到「离线示意图」。</p>
                </>
              ) : <OfflineTrailMap detail={detail} />}
            </div>

            {detail.warnings && (
              <div className="alert alert-warn small" style={{ marginTop: 12, marginBottom: 10 }}>
                <AlertTriangle size={14} style={{ verticalAlign: "-2px" }} /> <strong>安全提示：</strong>{detail.warnings}
              </div>
            )}
            <div className="hiking-detail-text">
              <h4>路线介绍</h4>
              <p>{detail.description}</p>
              <h4>亮点</h4>
              <p>{detail.highlights}</p>
              {detail.access && (<><h4>到达方式</h4><p>{detail.access}</p></>)}
              {detail.tips && (<><h4>实用提示</h4><p>{detail.tips}</p></>)}
              <h4>起终点与途经点</h4>
              <ul className="hiking-waypoints">
                {(detail.waypoints || []).map((w, i) => (
                  <li key={`${w.name}-${i}`}><MapPin size={12} /> <strong>{w.name}</strong>（{Number(w.lat).toFixed(4)}, {Number(w.lon).toFixed(4)}）{w.note ? " — " + w.note : ""}</li>
                ))}
              </ul>
              <p className="tiny muted" style={{ marginTop: 10, marginBottom: 0 }}>
                来源：{detail.source_name}（{detail.source_license}）· <a className="text-link" href={detail.source_url} target="_blank" rel="noreferrer">查看 OSM 原始关系</a>
                <br />{detail.data_note}
              </p>
            </div>
          </div>
        )}
      </Modal>

      {/* Add-to-trip modal */}
      <Modal
        open={addOpen}
        title={addTarget ? "把「" + addTarget.name + "」加入行程" : "加入行程"}
        subtitle={addTarget ? "约 " + addTarget.distance_km + " km / 参考 " + addTarget.duration_hours + " 小时 / 难度 " + addTarget.difficulty_label : ""}
        onClose={() => { if (!addBusy) setAddOpen(false); }}
        size="md"
        busy={addBusy}
        footer={(
          <>
            <button type="button" className="btn" onClick={() => setAddOpen(false)} disabled={addBusy}>取消</button>
            <button type="button" className="btn btn-primary" onClick={confirmAdd} disabled={addBusy || !tripId || !planId || !day || !addTarget}>
              {addBusy ? <Loader2 size={14} className="spin" /> : <CheckCircle2 size={14} />} 确认加入（替换当天景点）
            </button>
          </>
        )}
      >
        {tripsLoading ? <div className="loader-inline"><span className="loader-ring" style={{ width: 18, height: 18, borderWidth: 2 }} /> 正在加载可编辑行程…</div> : (
          <>
            {trips.length === 0 ? (
              <div className="empty-state" style={{ padding: 18 }}>
                <p>还没有可编辑的行程。请先到 <Link className="text-link" to="/planner">AI 智能规划</Link> 创建一个行程，再回来加入徒步日。</p>
              </div>
            ) : (
              <>
                <div className="form-grid">
                  <label className="field"><span>选择行程</span>
                    <select value={tripId} onChange={(e) => { setTripId(e.target.value); setAddError(""); loadTrip(e.target.value); }} disabled={addBusy}>
                      {trips.map((t) => <option key={t.id} value={t.id}>{t.destination_name} · {t.days}天 · {t.title}</option>)}
                    </select>
                  </label>
                  <label className="field"><span>选择方案</span>
                    <select value={planId} onChange={(e) => { setPlanId(e.target.value); const p = plans.find((x) => String(x.id) === e.target.value); setDay(String(p?.itinerary?.days?.[0]?.day || 1)); }} disabled={addBusy || !plans.length}>
                      {plans.map((p) => <option key={p.id} value={p.id}>{p.code} · {p.name}</option>)}
                    </select>
                  </label>
                </div>
                <label className="field"><span>安排为哪一天的徒步日</span>
                  <select value={day} onChange={(e) => setDay(e.target.value)} disabled={addBusy || !days.length}>
                    {days.map((d) => <option key={d.day} value={d.day}>第 {d.day} 天（{shortDate(d.date)} {d.weekday}，现有 {(d.items || []).filter((i) => i.type === "attraction").length} 个景点）</option>)}
                  </select>
                </label>
                <div className="alert alert-warn small">
                  <AlertTriangle size={14} style={{ verticalAlign: "-2px" }} /> 加入后会把所选那天原有景点替换为「{addTarget?.name}」徒步日，并自动安排往返接驳、早餐与晚餐、重算预算与评分；原景点仍在“方案对比”的其它方案/旧方案中可恢复。单日路线约 {addTarget?.duration_hours} 小时，建议出发前核实天气、交通与开放信息。
                </div>
              </>
            )}
            {addError && <div className="alert alert-error" role="alert" style={{ marginTop: 8 }}>{addError}</div>}
            {tripDetail?.id && (
              <p className="tiny muted" style={{ marginTop: 8, marginBottom: 0 }}>
                加入后可在 <Link className="text-link" to={`/trips/${tripDetail.id}/itinerary`} onClick={() => setAddOpen(false)}>每日行程</Link> 或 <Link className="text-link" to={`/trips/${tripDetail.id}/map`} onClick={() => setAddOpen(false)}>地图路线</Link> 查看（地图会叠加徒步轨迹）。
              </p>
            )}
          </>
        )}
      </Modal>
    </div>
  );
}
