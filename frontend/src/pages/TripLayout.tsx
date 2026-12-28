import { useCallback, useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle, ArrowLeft, CalendarDays, Download, ListChecks, Map as MapIcon, MapPin, Share2, Trash2, Users, Wallet, X, Loader2,
} from "lucide-react";
import { del, get } from "../lib/api";
import { dateRange, errorMessage } from "../lib/format";
import type { DestinationBundle, Plan, Trip } from "../lib/types";
import { useToast } from "../context/ToastContext";
import { useAuth } from "../context/AuthContext";
import { ShareModal } from "../components/ShareModal";
import { ExportModal } from "../components/ExportModal";
import { Modal } from "../components/Modal";

export interface TripContextValue {
  trip: Trip;
  selectedPlan: Plan | null;
  loading: boolean;
  reload: () => Promise<void>;
  bundle: DestinationBundle | null;
  loadBundle: () => Promise<DestinationBundle | null>;
  openShare: () => void;
  openExport: () => void;
}

const ROLE_LABEL: Record<string, string> = { owner: "创建者", editor: "可编辑协作者", viewer: "只读协作者" };

export function TripLayout() {
  const { tripId } = useParams();
  const id = Number(tripId);
  const navigate = useNavigate();
  const location = useLocation() as any;
  const { toast } = useToast();
  const { user } = useAuth();
  const [trip, setTrip] = useState<Trip | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [shareOpen, setShareOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [bundle, setBundle] = useState<DestinationBundle | null>(null);
  const [showWarnings, setShowWarnings] = useState(true);
  const justGenerated = Boolean(location.state?.justGenerated);

  const reload = useCallback(async () => {
    if (!Number.isFinite(id)) { setError("行程编号无效"); setLoading(false); return; }
    try {
      const res = await get<Trip>(`/api/trips/${id}`);
      setTrip(res);
      setError("");
    } catch (err: any) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => { setLoading(true); reload(); }, [reload]);

  useEffect(() => {
    const onUpdated = (e: any) => {
      if (e.detail?.tripId === id) {
        if (e.detail?.trip?.plans) setTrip(e.detail.trip as Trip);
        else reload();
      }
    };
    const onVisible = () => { if (document.visibilityState === "visible") reload(); };
    window.addEventListener("atp:trip-updated", onUpdated as EventListener);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.removeEventListener("atp:trip-updated", onUpdated as EventListener);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [id, reload]);

  const loadBundle = useCallback(async () => {
    if (bundle) return bundle;
    if (!trip?.destination_id) return null;
    try {
      const res = await get<DestinationBundle>(`/api/destinations/${trip.destination_id}`);
      setBundle(res);
      return res;
    } catch (err: any) {
      toast(errorMessage(err), "error");
      return null;
    }
  }, [bundle, trip?.destination_id, toast]);

  const confirmDelete = async () => {
    setDeleting(true);
    try {
      await del(`/api/trips/${id}`);
      toast("行程已删除", "success");
      navigate("/trips", { replace: true });
    } catch (err: any) {
      toast(errorMessage(err), "error");
      setDeleting(false);
    }
  };

  if (loading && !trip) {
    return <div className="empty-state"><div className="loader-ring" style={{ margin: "0 auto 12px" }} /><p>正在加载行程工作台…</p></div>;
  }
  if (error || !trip) {
    return (
      <div className="section-card empty-state">
        <div className="empty-icon"><AlertTriangle size={24} /></div>
        <h4>无法打开该行程</h4>
        <p>{error || "行程不存在或无权访问"}</p>
        <Link to="/trips" className="btn btn-primary mt-12"><ArrowLeft size={15} /> 返回我的行程</Link>
      </div>
    );
  }

  const plans = trip.plans || [];
  const selectedPlan = plans.find((p) => p.id === trip.selected_plan_id) || plans[0] || null;
  const isOwner = trip.access_role === "owner";
  const ctx: TripContextValue = { trip, selectedPlan, loading, reload, bundle, loadBundle, openShare: () => setShareOpen(true), openExport: () => setExportOpen(true) };
  const warnings = trip.generation?.warnings || [];

  return (
    <div>
      <div className="row-between mb-12 wrap">
        <Link to="/trips" className="btn btn-ghost btn-sm"><ArrowLeft size={15} /> 返回我的行程</Link>
        {trip.access_role !== "owner" && <span className="badge badge-blue">协作行程 · {ROLE_LABEL[trip.access_role || "viewer"]}（{trip.owner?.display_name || trip.owner?.username} 创建）</span>}
      </div>

      {justGenerated && trip.generation && showWarnings && (
        <div className="alert alert-info" style={{ position: "relative" }}>
          <button type="button" className="icon-btn" style={{ position: "absolute", right: 6, top: 6, width: 26, height: 26 }} onClick={() => setShowWarnings(false)} aria-label="关闭"><X size={14} /></button>
          <div className="alert-title"><ListChecks size={15} style={{ verticalAlign: "-2px" }} /> 三套方案已生成：{trip.generation.planner === "constraint-engine-v1+llm-copywriting" ? "约束引擎 + 大模型文案增强" : "约束引擎（尚未配置可用大模型，未调用 LLM 文案）"}</div>
          <div className="small">已识别：{trip.constraints?.destination} · {trip.constraints?.days} 天 · {trip.constraints?.travelers_count} 人 · {trip.constraints?.start_date} 出发。建议先对比三套方案，再进入每日行程页微调。</div>
          {warnings.length > 0 && <div className="small mt-4" style={{ opacity: .85 }}>{warnings.map((w, i) => <div key={i}>· {w}</div>)}</div>}
        </div>
      )}

      <div className="trip-header">
        <div className="trip-header-banner">
          <div>
            <div className="trip-header-title">{trip.title}</div>
            <div className="trip-header-meta">
              <span><MapPin size={14} /> {trip.destination_name}</span>
              <span><CalendarDays size={14} /> {dateRange(trip.start_date, trip.days)}</span>
              <span><Users size={14} /> {trip.travelers?.count || 1} 人</span>
              {selectedPlan && <span><Wallet size={14} /> 已选方案 {selectedPlan.code} · 人均 ¥{Math.round(selectedPlan.budget?.estimated_per_person || 0).toLocaleString("zh-CN")}</span>}
            </div>
          </div>
          <div className="trip-header-actions">
            <button type="button" className="btn btn-sm" onClick={() => setShareOpen(true)}><Share2 size={15} /> 扫码分享 / 协作</button>
            <button type="button" className="btn btn-sm" onClick={() => setExportOpen(true)}><Download size={15} /> 导出攻略</button>
            {isOwner && <button type="button" className="btn btn-sm" onClick={() => setDeleteOpen(true)} title="删除行程" aria-label="删除行程"><Trash2 size={15} /></button>}
          </div>
        </div>
        <nav className="trip-tabs" aria-label="行程工作台导航">
          <NavLink to={`/trips/${id}`} end className={({ isActive }) => `trip-tab ${isActive ? "active" : ""}`}><ListChecks size={16} /> 方案对比</NavLink>
          <NavLink to={`/trips/${id}/itinerary`} className={({ isActive }) => `trip-tab ${isActive ? "active" : ""}`}><CalendarDays size={16} /> 每日行程</NavLink>
          <NavLink to={`/trips/${id}/map`} className={({ isActive }) => `trip-tab ${isActive ? "active" : ""}`}><MapIcon size={16} /> 地图路线</NavLink>
          <NavLink to={`/trips/${id}/budget`} className={({ isActive }) => `trip-tab ${isActive ? "active" : ""}`}><Wallet size={16} /> 预算管理</NavLink>
        </nav>
      </div>

      <Outlet context={ctx} />

      <ShareModal open={shareOpen} trip={trip} onClose={() => setShareOpen(false)} onUpdated={reload} />
      <ExportModal open={exportOpen} trip={trip} plan={selectedPlan} onClose={() => setExportOpen(false)} />
      <Modal
        open={deleteOpen}
        title="删除这份行程？"
        onClose={() => setDeleteOpen(false)}
        size="sm"
        busy={deleting}
        footer={<>
          <button type="button" className="btn" onClick={() => setDeleteOpen(false)} disabled={deleting}>取消</button>
          <button type="button" className="btn btn-danger" onClick={confirmDelete} disabled={deleting}>{deleting ? <Loader2 size={14} className="spin" /> : <Trash2 size={14} />} 确认删除</button>
        </>}
      >
        <p>删除后，该行程的全部方案、预算记录和分享链接将不可恢复（知识库中已导入的记录会保留）。</p>
        <p className="small muted mt-8">如果你只是想重新生成，建议先保留当前方案作为对比。</p>
      </Modal>
    </div>
  );
}
