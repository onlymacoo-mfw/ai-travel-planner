import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import {
  AlertTriangle, CalendarDays, ChevronDown, ChevronUp, Download, Info, Loader2, Share2, Users, Wallet,
} from "lucide-react";
import { LogoMark } from "../components/Logo";
import { downloadFile, get } from "../lib/api";
import { BUDGET_LABELS, dateRange, errorMessage, itemIcon, MODE_LABELS, money, shortDate, weatherEmoji } from "../lib/format";
import { useToast } from "../context/ToastContext";

interface Guide {
  title: string; destination_name: string; start_date: string; days: number; travelers: { count?: number };
  author: string; updated_at: string; plan: any | null;
}

export function PublicGuide() {
  const { token } = useParams();
  const { toast } = useToast();
  const [guide, setGuide] = useState<Guide | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [openDays, setOpenDays] = useState<Record<number, boolean>>({});
  const [busy, setBusy] = useState("");

  useEffect(() => {
    if (!token) { setError("分享链接无效"); setLoading(false); return; }
    get<Guide>(`/api/public/guide/${token}`)
      .then((res) => {
        setGuide(res);
        const open: Record<number, boolean> = {};
        (res.plan?.itinerary?.days || []).forEach((d: any, i: number) => { open[d.day] = i === 0 || true; });
        setOpenDays(open);
      })
      .catch((err) => setError(errorMessage(err)))
      .finally(() => setLoading(false));
  }, [token]);

  const download = async (fmt: string, ext: string) => {
    setBusy(fmt);
    try {
      await downloadFile(`/api/public/guide/${token}/export?format=${fmt}`, `${guide?.destination_name || "旅行"}_攻略.${ext}`);
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const share = async () => {
    const url = window.location.href;
    try {
      if (navigator.share) await navigator.share({ title: guide?.title || "旅行攻略", url });
      else { await navigator.clipboard.writeText(url); toast("链接已复制", "success"); }
    } catch { /* user cancelled */ }
  };

  if (loading) return <div className="app-loading"><div className="loader-ring" /><p>正在打开旅行攻略…</p></div>;
  if (error || !guide) {
    return (
      <div className="public-page">
        <div className="section-card empty-state" style={{ maxWidth: 520, margin: "60px auto", padding: 30 }}>
          <div className="empty-icon"><AlertTriangle size={24} /></div>
          <h4>无法查看这份攻略</h4>
          <p>{error || "分享链接不存在或已关闭"}</p>
        </div>
      </div>
    );
  }

  const plan = guide.plan;
  const budget = plan?.budget || {};
  const total = budget.total || {};
  const acc = plan?.accommodation || {};

  return (
    <div className="public-page">
      <header className="public-hero">
        <div className="public-hero-inner">
          <div className="public-brand"><LogoMark size={30} /> AI 智能旅游规划 · 分享的旅行攻略</div>
          <h1>{guide.title}</h1>
          <div className="public-meta">
            <span><CalendarDays size={14} style={{ verticalAlign: "-2px" }} /> {dateRange(guide.start_date, guide.days)}</span>
            <span><Users size={14} style={{ verticalAlign: "-2px" }} /> {guide.travelers?.count || budget.travelers_count || 1} 人</span>
            <span>分享者：{guide.author}</span>
            {plan && <span>方案：{plan.name}</span>}
          </div>
        </div>
      </header>

      <main className="public-body">
        {!plan ? (
          <div className="section-card empty-state"><p>这份分享暂无可展示的方案。</p></div>
        ) : (
          <>
            <section className="section-card">
              <div className="row-between wrap gap-10">
                <div>
                  <h2 style={{ fontSize: 18 }}>{plan.name} <span className="badge badge-teal">综合 {plan.total_score} 分</span></h2>
                  <p className="small muted mt-4">{plan.summary}</p>
                </div>
                <button type="button" className="btn btn-sm" onClick={share}><Share2 size={14} /> 分享</button>
              </div>
              {(plan.highlights || []).length > 0 && (
                <ul className="plan-highlights mt-12">{plan.highlights.map((h: string, i: number) => <li key={i}>{h}</li>)}</ul>
              )}
              <div className="row wrap gap-8 mt-12">
                <span className="chip chip-teal"><Wallet size={13} /> 预计人均 {money(budget.estimated_per_person)}</span>
                <span className="chip">总计约 {money(budget.estimated_total)}</span>
                <span className="chip">住宿片区：{acc.name || "—"}</span>
                {plan.ai_enhanced && <span className="chip chip-purple">含 AI 文案增强</span>}
              </div>
            </section>

            {(plan.itinerary?.days || []).map((day: any) => {
              const open = openDays[day.day] !== false;
              const w = day.weather;
              return (
                <section key={day.day} className="section-card">
                  <div className="public-day-head" onClick={() => setOpenDays((prev) => ({ ...prev, [day.day]: !open }))} role="button" tabIndex={0}>
                    <div>
                      <h3 style={{ fontSize: 16.5 }}>Day {day.day} · {shortDate(day.date)} {day.weekday} ｜ {day.title}</h3>
                      <p className="small muted mt-4">{day.summary} {w?.weather ? `｜ ${weatherEmoji(w.icon)} ${w.weather} ${w.temp_min}~${w.temp_max}°C` : ""}</p>
                    </div>
                    <span className="icon-btn">{open ? <ChevronUp size={18} /> : <ChevronDown size={18} />}</span>
                  </div>
                  {open && (
                    <div className="mt-12">
                      {(day.items || []).map((item: any) => {
                        if (item.type === "transport") {
                          return <div key={item.id} className="public-timeline-item" style={{ padding: "4px 0", color: "var(--muted)", fontSize: 12 }}><span className="public-time">{item.time}</span><span>🚇 {item.mode_label || MODE_LABELS[item.mode]} · {item.from_title} → {item.to_title}（约 {item.distance_km} km / {item.duration_min} 分钟 · {item.source === "estimate" ? "估算" : item.source === "osrm" ? "OSRM" : "高德"}）</span></div>;
                        }
                        if (item.type === "rest") {
                          return <div key={item.id} className="public-timeline-item"><span className="public-time">{item.time}-{item.end_time}</span><div><strong>☕ {item.title}</strong><div className="small muted">{item.notes || item.note || `约 ${item.duration_min} 分钟`}</div></div></div>;
                        }
                        return (
                          <div key={item.id} className="public-timeline-item">
                            <span className="public-time">{item.time}<br /><span style={{ fontWeight: 400 }}>{item.end_time}</span></span>
                            <div>
                              <strong>{itemIcon(item.type, item.meal)} {item.type === "meal" ? `${item.label || "用餐"}：` : ""}{item.title}</strong>
                              <div className="small muted">
                                {item.type === "attraction" ? `${item.duration_min} 分钟${item.cost ? ` · 人均 ${money(item.cost)}` : " · 免费"}` : `人均约 ${money(item.cost)}`}
                                {item.booking_required && ` · 需预约：${item.booking_note || "以官方公告为准"}`}
                              </div>
                              {item.type === "attraction" && item.highlights && <div className="small muted mt-4">{item.highlights}</div>}
                              {item.notes && <div className="small mt-4">备注：{item.notes}</div>}
                            </div>
                          </div>
                        );
                      })}
                      <div className="small muted mt-8" style={{ textAlign: "right" }}>当日人均约 {money(day.daily_cost?.per_person_total)}（含住宿分摊） ｜ 结束时间 {day.end_time}</div>
                    </div>
                  )}
                </section>
              );
            })}

            <section className="section-card">
              <h3 style={{ fontSize: 16.5, marginBottom: 10 }}><Wallet size={18} style={{ verticalAlign: "-3px" }} /> 预算概览</h3>
              <div className="compare-table-wrap" style={{ marginTop: 0 }}>
                <table className="budget-table">
                  <thead><tr><th>类别</th><th className="num">总计</th><th className="num">人均</th></tr></thead>
                  <tbody>
                    {Object.entries(BUDGET_LABELS).map(([k, label]) => (
                      <tr key={k}><td>{label}</td><td className="num">{money(total[k])}</td><td className="num">{money(budget.per_person?.[k])}</td></tr>
                    ))}
                    <tr style={{ fontWeight: 800, background: "var(--surface-2)" }}><td>合计</td><td className="num">{money(total.total)}</td><td className="num">{money(budget.per_person?.total)}</td></tr>
                  </tbody>
                </table>
              </div>
              <p className="tiny muted mt-8">预算为规划阶段估算，不含未填写的往返大交通；住宿为推荐片区均价估算，实际以预订为准。</p>
            </section>

            <section className="section-card">
              <h3 style={{ fontSize: 16.5, marginBottom: 10 }}><Info size={18} style={{ verticalAlign: "-3px" }} /> 住宿与注意事项</h3>
              <p style={{ fontWeight: 700 }}>{acc.name || "推荐住宿片区"}</p>
              <p className="small muted mt-4" style={{ lineHeight: 1.7 }}>{acc.reason}</p>
              <div className="divider" />
              {(plan.notes || []).map((n: any, i: number) => (
                <div key={i} className="note-card mb-8"><strong>{n.title}</strong><div style={{ color: "var(--text-2)" }}>{n.content}</div></div>
              ))}
            </section>

            <section className="section-card">
              <h3 style={{ fontSize: 16.5, marginBottom: 10 }}><Download size={18} style={{ verticalAlign: "-3px" }} /> 下载完整攻略</h3>
              <div className="public-downloads">
                <button type="button" className="btn btn-primary" onClick={() => download("pdf", "pdf")} disabled={Boolean(busy)}>{busy === "pdf" ? <Loader2 size={14} className="spin" /> : <Download size={14} />} PDF</button>
                <button type="button" className="btn" onClick={() => download("docx", "docx")} disabled={Boolean(busy)}>{busy === "docx" ? <Loader2 size={14} className="spin" /> : <Download size={14} />} Word</button>
                <button type="button" className="btn" onClick={() => download("xlsx", "xlsx")} disabled={Boolean(busy)}>{busy === "xlsx" ? <Loader2 size={14} className="spin" /> : <Download size={14} />} Excel</button>
              </div>
              <p className="tiny muted mt-8">本页面为只读分享，最后更新：{shortDate(guide.updated_at)}。如需修改行程，请在电脑端应用或扫码登录后操作。</p>
            </section>
          </>
        )}
        <div className="public-foot">
          本攻略由 AI 智能旅游规划（TravelMind）生成并分享。开放时间、票价、预约规则、天气与交通信息均可能变化；带“估算”或“未核实”标记的内容请以官方最新公告与地图导航为准。
        </div>
      </main>
    </div>
  );
}
