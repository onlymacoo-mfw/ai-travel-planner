import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { BadgeCheck, BookOpenCheck, Compass, Globe2, Loader2, Search, ShieldCheck, Sparkles, UtensilsCrossed } from "lucide-react";
import { get, post } from "../lib/api";
import { errorMessage, relativeTime, shortDate } from "../lib/format";
import type { DestinationBundle } from "../lib/types";
import { useToast } from "../context/ToastContext";

interface DestItem {
  id: number; name: string; province: string; description: string; is_seed: boolean; poi_count: number; food_count: number;
  research_count: number; credibility: string; source_name: string; last_verified_at?: string; best_season?: string;
}

export function Destinations() {
  const { toast } = useToast();
  const navigate = useNavigate();
  const [items, setItems] = useState<DestItem[]>([]);
  const [q, setQ] = useState("");
  const [loading, setLoading] = useState(true);
  const [quickCity, setQuickCity] = useState("");
  const [quickBusy, setQuickBusy] = useState(false);
  const [quickMsg, setQuickMsg] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async (query?: string) => {
    setLoading(true);
    setError("");
    try {
      const res = await get<{ destinations: DestItem[] }>(`/api/destinations${query ? `?q=${encodeURIComponent(query)}` : ""}`);
      setItems(res.destinations || []);
    } catch (err: any) { setError(errorMessage(err)); } finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const quickResearch = async () => {
    const city = quickCity.trim();
    if (city.length < 2) { toast("请输入至少 2 个字的城市名称", "info"); return; }
    setQuickBusy(true);
    setQuickMsg("");
    try {
      const res = await post<{ report: any; bundle: DestinationBundle }>("/api/destinations/quick-research", { city, use_llm: true });
      const b = res.bundle;
      toast(`已完成「${city}」实时研究：${res.report.sources?.length || 0} 条来源`, "success");
      if (b?.destination?.id) navigate(`/destinations/${b.destination.id}`);
    } catch (err: any) {
      const msg = errorMessage(err);
      setQuickMsg(msg);
      toast(msg, "error");
    } finally { setQuickBusy(false); }
  };

  const submitSearch = (e: React.FormEvent) => { e.preventDefault(); load(q.trim() || undefined); };

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>旅游目的地智能研究</h1>
          <p>结构化目的地知识库 + 实时联网检索 + 来源可信度分级；不依赖单一自媒体推荐，未核实信息明确标注。</p>
        </div>
      </div>

      <div className="alert alert-info">
        <div className="alert-title"><ShieldCheck size={15} style={{ verticalAlign: "-2px" }} /> 信息来源优先级</div>
        <div className="row wrap gap-6 mt-4">
          <span className="badge badge-teal">1 · 政府文旅/景区官方/交通部门</span>
          <span className="badge badge-blue">2 · 权威旅游平台/地图/官方营业信息</span>
          <span className="badge badge-gray">3 · 真实游客评价/本地社区/论坛</span>
          <span className="badge badge-amber">4 · 短视频/自媒体/博主</span>
        </div>
        <p className="small muted mt-8" style={{ marginBottom: 0 }}>知识库用于规划动线与预算；开放时间、票价、预约规则等时效信息请以景区/政府官方最新公告为准。</p>
      </div>

      <div className="research-box">
        <span className="row gap-6" style={{ fontWeight: 700, fontSize: 13.5 }}><Globe2 size={17} /> 研究新城市：</span>
        <input value={quickCity} onChange={(e) => setQuickCity(e.target.value)} placeholder="输入城市名，如 青岛、大理、泉州" maxLength={20} onKeyDown={(e) => { if (e.key === "Enter" && !quickBusy) quickResearch(); }} />
        <button type="button" className="btn btn-primary" onClick={quickResearch} disabled={quickBusy}>
          {quickBusy ? <Loader2 size={15} className="spin" /> : <Sparkles size={15} />} {quickBusy ? "正在实时检索与整理…" : "实时联网研究"}
        </button>
        <span className="small muted">会执行 6 组实时检索，按可信度排序；配置大模型后自动提炼摘要与结构化景点/餐饮（未核实信息会标注）。</span>
      </div>
      {quickMsg && <div className="alert alert-error">{quickMsg}</div>}

      <div className="filter-bar">
        <form className="search-box" onSubmit={submitSearch}>
          <Search size={16} />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="搜索城市、省份或关键词，按回车" aria-label="搜索目的地" />
        </form>
        <button type="button" className="btn btn-sm" onClick={() => load(q.trim() || undefined)}>搜索</button>
        <span className="small muted">共 {items.length} 个目的地</span>
      </div>

      {error && (
        <div className="alert alert-error row-between" role="alert">
          <span>{error}</span>
          <button type="button" className="btn btn-sm" onClick={() => load(q.trim() || undefined)}>重试</button>
        </div>
      )}
      {loading ? (
        <div className="empty-state"><div className="loader-ring" style={{ margin: "0 auto 12px" }} /><p>正在加载目的地知识库…</p></div>
      ) : items.length === 0 ? (
        <div className="section-card empty-state"><div className="empty-icon"><Compass size={24} /></div><h4>没有匹配的目的地</h4><p>换一个关键词，或在上方输入城市名执行实时联网研究。</p></div>
      ) : (
        <div className="dest-grid">
          {items.map((d) => (
            <Link key={d.id} to={`/destinations/${d.id}`} className="card dest-card">
              <div className="dest-cover">
                <div className="dv-province">{d.province || "中国"} {d.is_seed ? "· 已建档" : "· 动态研究"}</div>
                <div className="dv-name">{d.name}</div>
              </div>
              <div className="dest-body">
                <p className="dest-desc clamp-3">{d.description || "暂无简介"}</p>
                <div className="dest-stats">
                  <span className="chip chip-teal"><MapCount /> {d.poi_count} 景点</span>
                  <span className="chip chip-amber"><UtensilsCrossed size={12} /> {d.food_count} 餐饮</span>
                  <span className="chip"><BookOpenCheck size={12} /> {d.research_count} 次研究</span>
                </div>
                <div className="row-between mt-8" style={{ marginTop: "auto", paddingTop: 8, borderTop: "1px dashed var(--border)" }}>
                  <span className="tiny muted row gap-4"><BadgeCheck size={13} /> {d.source_name || "公开资料"}</span>
                  <span className="tiny muted">{d.last_verified_at ? `${shortDate(d.last_verified_at)} 核实` : relativeTime(d.last_verified_at)}</span>
                </div>
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

function MapCount() {
  return <span style={{ fontSize: 12 }}>📍</span>;
}
