import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle, ArrowLeft, BadgeCheck, BookOpenCheck, Calendar, ChevronDown, ChevronUp, Clock, Compass, ExternalLink,
  Globe2, Info, Landmark, Loader2, MapPin, RefreshCw, Search, ShieldCheck, Sparkles, Ticket, UtensilsCrossed, Wallet,
} from "lucide-react";
import { get, post } from "../lib/api";
import { errorMessage, money, relativeTime, shortDate } from "../lib/format";
import type { DestinationBundle, Poi, ResearchReport, ResearchSource } from "../lib/types";
import { useToast } from "../context/ToastContext";

const TIER_LABEL: Record<number, string> = { 1: "官方来源", 2: "权威平台", 3: "社区百科", 4: "自媒体" };
const TIER_BADGE: Record<number, string> = { 1: "badge-teal", 2: "badge-blue", 3: "badge-gray", 4: "badge-amber" };

export function DestinationDetail() {
  const { destinationId } = useParams();
  const navigate = useNavigate();
  const { toast } = useToast();
  const [bundle, setBundle] = useState<DestinationBundle | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [researching, setResearching] = useState(false);
  const [tab, setTab] = useState<"pois" | "foods" | "stays" | "research">("pois");
  const [poiSearch, setPoiSearch] = useState("");
  const [category, setCategory] = useState("全部");
  const [expanded, setExpanded] = useState<number | null>(null);
  const [researchError, setResearchError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await get<DestinationBundle>(`/api/destinations/${destinationId}`);
      setBundle(res);
    } catch (err: any) { setError(errorMessage(err)); } finally { setLoading(false); }
  }, [destinationId]);

  useEffect(() => { load(); }, [load]);

  const doResearch = async () => {
    if (!bundle) return;
    setResearching(true);
    setResearchError("");
    try {
      const res = await post<{ report: ResearchReport; bundle: DestinationBundle }>(`/api/destinations/${bundle.destination.id}/research`, { use_llm: true });
      setBundle(res.bundle);
      setTab("research");
      toast(`实时研究完成：${res.report.sources?.length || 0} 条来源，${res.report.new_pois || 0} 个新增结构化景点`, "success");
      if (res.report.warnings?.length) toast(res.report.warnings[0], "info");
    } catch (err: any) {
      setResearchError(errorMessage(err));
      toast(errorMessage(err), "error");
    } finally { setResearching(false); }
  };

  const categories = useMemo(() => {
    if (!bundle) return ["全部"];
    return ["全部", ...Array.from(new Set(bundle.pois.map((p) => p.category).filter(Boolean)))];
  }, [bundle]);

  const filteredPois = useMemo(() => {
    if (!bundle) return [] as Poi[];
    const kw = poiSearch.trim().toLowerCase();
    return bundle.pois.filter((p) => {
      if (category !== "全部" && p.category !== category) return false;
      if (kw && !`${p.name} ${p.category} ${(p.tags || []).join(" ")} ${p.address} ${p.highlights}`.toLowerCase().includes(kw)) return false;
      return true;
    });
  }, [bundle, category, poiSearch]);

  if (loading) return <div className="section-card empty-state"><div className="loader-ring" style={{ margin: "0 auto 12px" }} /><p>正在打开目的地档案…</p></div>;
  if (error || !bundle) {
    return (
      <div className="section-card empty-state">
        <div className="empty-icon"><AlertTriangle size={24} /></div>
        <h4>无法打开目的地档案</h4>
        <p>{error || "目的地不存在"}</p>
        <Link to="/destinations" className="btn btn-primary mt-12"><ArrowLeft size={15} /> 返回目的地列表</Link>
      </div>
    );
  }

  const d = bundle.destination;
  const counts = bundle.counts;
  const report = bundle.latest_research;

  return (
    <div>
      <div className="row-between mb-12 wrap">
        <Link to="/destinations" className="btn btn-ghost btn-sm"><ArrowLeft size={15} /> 返回目的地研究</Link>
        <Link to="/planner" state={{ destination: d.name }} className="btn btn-primary btn-sm"><Sparkles size={15} /> 用「{d.name}」规划行程</Link>
      </div>

      <section className="dest-hero">
        <div className="dh-province">{d.country} · {d.province} {d.is_seed ? "· 知识库已建档" : "· 动态研究目的地"}</div>
        <h1>{d.name}</h1>
        <p className="dh-desc">{d.description || "暂无简介"}</p>
        <div className="dh-meta">
          <span><MapPin size={14} /> {counts.poi_count} 个景点</span>
          <span><UtensilsCrossed size={14} /> {counts.food_count} 个餐饮点</span>
          <span><BadgeCheck size={14} /> 可信度：{d.credibility}</span>
          {d.last_verified_at && <span><Clock size={14} /> 资料核实：{shortDate(d.last_verified_at)}</span>}
          {d.source_url ? <a href={d.source_url} target="_blank" rel="noreferrer" style={{ textDecoration: "underline" }}><ExternalLink size={13} style={{ verticalAlign: "-2px" }} /> {d.source_name || "来源"}</a> : <span>{d.source_name}</span>}
        </div>
      </section>

      <div className="dest-sections mb-16">
        <div className="info-block"><strong><Landmark size={15} /> 历史文化</strong>{d.history_culture || "暂无结构化内容，可点击“更新实时研究”通过联网检索补充。"}</div>
        <div className="info-block"><strong><Calendar size={15} /> 最佳季节与节庆</strong>{d.best_season || "暂无结构化内容，出发前请查询当地实时天气与节庆公告。"}</div>
        <div className="info-block"><strong><Compass size={15} /> 交通与公共交通</strong>{d.transport_overview || "暂无结构化内容，请使用地图 App 查询实时公共交通。"}</div>
        <div className="info-block"><strong><Info size={15} /> 实用提醒</strong>{d.tips || "暂无。"}<div className="tiny muted mt-8">{bundle.disclaimer}</div></div>
      </div>

      <div className="trip-header" style={{ marginBottom: 16 }}>
        <div className="trip-tabs">
          <button type="button" className={`trip-tab ${tab === "pois" ? "active" : ""}`} onClick={() => setTab("pois")}><MapPin size={15} /> 景点档案（{counts.poi_count}）</button>
          <button type="button" className={`trip-tab ${tab === "foods" ? "active" : ""}`} onClick={() => setTab("foods")}><UtensilsCrossed size={15} /> 本地餐饮（{counts.food_count}）</button>
          <button type="button" className={`trip-tab ${tab === "stays" ? "active" : ""}`} onClick={() => setTab("stays")}><Wallet size={15} /> 住宿片区（{counts.stay_count}）</button>
          <button type="button" className={`trip-tab ${tab === "research" ? "active" : ""}`} onClick={() => setTab("research")}><Globe2 size={15} /> 实时联网研究 {report ? "· 已有报告" : ""}</button>
        </div>
      </div>

      {tab === "pois" && (
        <section className="section-card">
          <div className="row-between wrap gap-10 mb-12">
            <div className="search-box" style={{ maxWidth: 320 }}>
              <Search size={15} /><input value={poiSearch} onChange={(e) => setPoiSearch(e.target.value)} placeholder="搜索景点名、标签、地址" aria-label="搜索景点" />
            </div>
            <div className="filter-chips">
              {categories.map((c) => <button key={c} type="button" className={`chip chip-button ${category === c ? "chip-active" : ""}`} onClick={() => setCategory(c)}>{c}</button>)}
            </div>
          </div>
          {filteredPois.length === 0 ? (
            <div className="empty-state"><div className="empty-icon"><MapPin size={22} /></div><h4>暂无匹配的景点档案</h4><p>该目的地可能还没有结构化景点；请到“实时联网研究”执行检索（配置大模型后可自动抽取结构化信息）。</p></div>
          ) : (
            <div className="poi-list">
              {filteredPois.map((p) => {
                const open = expanded === p.id;
                return (
                  <article key={p.id} className="poi-card">
                    <div className="poi-card-head" onClick={() => setExpanded(open ? null : p.id)} role="button" tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter") setExpanded(open ? null : p.id); }}>
                      <div>
                        <div className="poi-card-name">{p.name}</div>
                        <div className="row wrap gap-6 mt-4">
                          <span className="badge badge-teal">{p.category || "景点"}</span>
                          {p.indoor && <span className="badge badge-blue">室内 · 雨天友好</span>}
                          {p.booking_required && <span className="badge badge-amber">需预约</span>}
                          {p.ticket_cost > 0 ? <span className="chip">约 {money(p.ticket_cost)}</span> : <span className="chip chip-green">免费/低价</span>}
                          <span className="chip">建议 {p.recommended_minutes} 分钟</span>
                          <span className="chip">人流 {p.crowd_level}/5</span>
                          <span className={`badge ${p.credibility?.startsWith("高") ? "badge-green" : p.credibility?.startsWith("中") ? "badge-blue" : "badge-amber"}`}>可信度：{p.credibility}</span>
                        </div>
                      </div>
                      <span className="icon-btn">{open ? <ChevronUp size={18} /> : <ChevronDown size={18} />}</span>
                    </div>
                    {open && (
                      <div className="poi-card-body">
                        <div className="poi-kv">
                          <div className="kv"><b>地址</b><span>{p.address || "未核实"}</span></div>
                          <div className="kv"><b>开放时间</b><span>{p.open_hours || "以官方公示为准"}</span></div>
                          <div className="kv"><b>门票价格</b><span>{p.ticket_price || "以官方公示为准"}</span></div>
                          <div className="kv"><b>预约要求</b><span>{p.booking_required ? (p.booking_note || "通常需提前预约，以官方公告为准") : (p.booking_note || "通常无需预约，节假日以官方公告为准")}</span></div>
                          <div className="kv"><b>交通方式</b><span>{p.transport || "市内公交/地铁可达，具体用地图实时查询"}</span></div>
                          <div className="kv"><b>推荐游玩时间</b><span>{p.recommended_minutes} 分钟{p.best_time === "morning" ? "（建议上午）" : p.best_time === "evening" ? "（建议傍晚/夜间）" : ""}</span></div>
                          <div className="kv"><b>适合人群</b><span>{(p.suitable_for || []).join("、") || "未标注"}</span></div>
                          <div className="kv"><b>标签</b><span>{(p.tags || []).join("、") || "无"}</span></div>
                          <div className="kv full"><b>特色亮点</b><span>{p.highlights || "未核实"}</span></div>
                          <div className="kv full"><b>可能存在的问题 / 避坑</b><span>{p.issues || "暂无特别提示，仍请以现场与官方公告为准"}</span></div>
                          {p.scores && (
                            <div className="kv full">
                              <b>方案适配度（经典 / 本地深度 / 轻松高性价比）</b>
                              <div className="dims-mini" style={{ gridTemplateColumns: "repeat(3, 1fr)", marginTop: 4 }}>
                                {([["classic", "经典"], ["local", "本地"], ["relax", "轻松"]] as const).map(([k, label]) => (
                                  <div key={k} className="dim-mini-row">
                                    <div className="dim-mini-label"><span>{label}</span><b>{p.scores?.[k] ?? "—"} / 5</b></div>
                                    <div className="dim-bar"><i style={{ width: `${((p.scores?.[k] || 0) / 5) * 100}%` }} /></div>
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>
                        <div className="poi-source">
                          <ShieldCheck size={14} />
                          <span>来源：{p.source_name || "未标注"}</span>
                          <span className={`badge ${TIER_BADGE[p.source_tier] || "badge-gray"}`}>第 {p.source_tier || 3} 优先级 · {TIER_LABEL[p.source_tier] || "未分级"}</span>
                          <span>最后核实：{p.last_verified_at ? shortDate(p.last_verified_at) : "未核实"}</span>
                          {p.source_url && <a className="text-link" href={p.source_url} target="_blank" rel="noreferrer">查看来源 <ExternalLink size={12} style={{ verticalAlign: "-1px" }} /></a>}
                          {p.coord_approximate && <span className="badge badge-amber">坐标为估算位置</span>}
                        </div>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {tab === "foods" && (
        <section className="section-card">
          <div className="section-title"><h3><UtensilsCrossed size={18} /> 本地餐饮与老字号</h3><span className="sub">优先本地日常与老字号；营业时间与门店状态请出发前用地图核实</span></div>
          {bundle.foods.length === 0 ? <div className="empty-state"><p>暂无餐饮数据。可在“实时联网研究”中获取并抽取。</p></div> : (
            <div className="food-list">
              {bundle.foods.map((f) => (
                <div key={f.id} className="food-card">
                  <div className="row-between"><strong>{f.name}</strong><span className="badge badge-amber">{f.kind || "餐饮"}</span></div>
                  <div className="row wrap gap-6 mt-4"><span className="chip">{f.area || "片区未标注"}</span><span className="chip chip-teal">{f.price_range || `约 ${money(f.avg_cost)}/人`}</span><span className="chip">人均约 {money(f.avg_cost)}</span></div>
                  <p className="food-desc">{f.description || "暂无简介"}</p>
                  <div className="tiny muted row gap-6 wrap">
                    <span>来源：{f.source_name || "公开资料"}</span>
                    <span>可信度：{f.credibility || "未标注"}</span>
                    {f.source_url && <a className="text-link" href={f.source_url} target="_blank" rel="noreferrer">来源链接 <ExternalLink size={11} style={{ verticalAlign: "-1px" }} /></a>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {tab === "stays" && (
        <section className="section-card">
          <div className="section-title"><h3><Wallet size={18} /> 推荐住宿片区</h3><span className="sub">按交通、景点距离与预算给出片区建议，非具体酒店广告</span></div>
          {bundle.stay_areas.length === 0 ? <div className="empty-state"><p>暂无住宿片区数据，规划时将使用市中心作为示例锚点。</p></div> : (
            <div className="food-list">
              {bundle.stay_areas.map((s) => (
                <div key={s.id} className="food-card">
                  <div className="row-between"><strong>{s.name}</strong><span className="badge badge-teal">参考 {money(s.avg_price)}/间/晚</span></div>
                  <div className="row wrap gap-6 mt-4">{(s.tags || []).map((t) => <span key={t} className="chip">{t}</span>)}<span className="chip">价位等级 {"¥".repeat(s.price_level)}</span></div>
                  <p className="food-desc">{s.reason}</p>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {tab === "research" && (
        <section className="section-card">
          <div className="row-between wrap gap-10 mb-12">
            <div>
              <h3 style={{ fontSize: 16.5 }}><Globe2 size={18} style={{ verticalAlign: "-3px" }} /> 实时联网研究</h3>
              <p className="small muted mt-4">针对「{d.name}」检索概况、景点开放/预约、本地美食、交通、季节节庆与避坑提醒，并按来源可信度分级。</p>
            </div>
            <button type="button" className="btn btn-primary" onClick={doResearch} disabled={researching}>
              {researching ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} />} {researching ? "正在联网检索与研究…" : report ? "重新执行实时研究" : "执行实时联网研究"}
            </button>
          </div>
          {researchError && <div className="alert alert-error">{researchError}</div>}
          {!report ? (
            <div className="empty-state">
              <div className="empty-icon"><BookOpenCheck size={24} /></div>
              <h4>还没有联网研究报告</h4>
              <p>点击右上角按钮执行 6 组实时检索；未配置大模型时仍会返回按可信度排序的原始来源。</p>
            </div>
          ) : (
            <>
              <div className="row wrap gap-6 mb-12">
                <span className="badge badge-teal">官方来源 {report.tier_counts?.["1"] || 0}</span>
                <span className="badge badge-blue">权威平台 {report.tier_counts?.["2"] || 0}</span>
                <span className="badge badge-gray">社区百科 {report.tier_counts?.["3"] || 0}</span>
                <span className="badge badge-amber">自媒体 {report.tier_counts?.["4"] || 0}</span>
                <span className="badge badge-purple">引擎：{report.engine || "search_only"}</span>
                <span className="chip">{report.created_at ? relativeTime(report.created_at) : ""}</span>
                {typeof report.new_pois === "number" && report.new_pois > 0 && <span className="badge badge-green">新增 {report.new_pois} 个结构化景点</span>}
              </div>
              {report.warnings && report.warnings.length > 0 && (
                <div className="alert alert-warn">{report.warnings.map((w, i) => <div key={i}>· {w}</div>)}</div>
              )}
              {report.engine === "search_only" && (
                <div className="alert alert-info">本次报告只包含实时检索来源并按可信度排序，未生成大模型摘要与结构化抽取（生成时未配置可用大模型）。配置模型后重新研究可获得摘要与新增结构化景点/餐饮。</div>
              )}
              <div className="research-summary"><strong>研究摘要：</strong>{report.summary}</div>
              {report.sections.map((sec) => (
                <div key={sec.key} className="research-section">
                  <h4><Compass size={15} /> {sec.title} <span className="muted small" style={{ fontWeight: 400 }}>· 检索词：{sec.query}</span></h4>
                  {sec.summary && <p>{sec.summary}</p>}
                  {sec.sources.map((s: ResearchSource) => (
                    <div key={`${sec.key}-${s.index || s.url}`} className="source-item">
                      <span className="src-idx">{s.index}</span>
                      <div className="grow">
                        <div className="row wrap gap-6">
                          <a href={s.url} target="_blank" rel="noreferrer">{s.title} <ExternalLink size={11} style={{ verticalAlign: "-1px" }} /></a>
                          <span className={`badge ${TIER_BADGE[s.source_tier || 3] || "badge-gray"}`}>{s.tier_label || TIER_LABEL[s.source_tier || 3]}</span>
                          <span className="tiny muted">{s.domain}</span>
                        </div>
                        {s.snippet && <div className="src-snippet">{s.snippet}</div>}
                      </div>
                    </div>
                  ))}
                </div>
              ))}
              <p className="tiny muted mt-12">来源列表为实时联网检索结果，摘要与抽取内容可能存在误差；涉及票价、开放时间、预约规则请点击官方来源链接交叉核实，不要仅凭自媒体信息做决定。</p>
            </>
          )}
        </section>
      )}
    </div>
  );
}
