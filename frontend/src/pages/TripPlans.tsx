import { useMemo, useState } from "react";
import { useNavigate, useOutletContext } from "react-router-dom";
import {
  ArrowRight, BadgeCheck, BookPlus, CheckCircle2, Combine, Info, Loader2, MapPin, Sparkles, Star, Wallet,
} from "lucide-react";
import { post } from "../lib/api";
import { errorMessage, money, num } from "../lib/format";
import type { Plan } from "../lib/types";
import { useToast } from "../context/ToastContext";
import type { TripContextValue } from "./TripLayout";

const DIM_ORDER = ["experience", "attraction_quality", "route_reasonableness", "cost_value", "transport_convenience", "crowd_comfort", "time_efficiency", "group_fit"];

function planCodeClass(code: string) {
  return `plan-code-${["A", "B", "C", "F"].includes(code) ? code : "A"}`;
}

export function TripPlans() {
  const ctx = useOutletContext<TripContextValue>();
  const { trip, selectedPlan, reload } = ctx;
  const { toast } = useToast();
  const navigate = useNavigate();
  const plans = useMemo(() => [...(trip.plans || [])].sort((a, b) => ({ A: 0, B: 1, C: 2, F: 3 } as any)[a.code] - ({ A: 0, B: 1, C: 2, F: 3 } as any)[b.code]), [trip.plans]);
  const [busy, setBusy] = useState("");
  const [fuseIds, setFuseIds] = useState<number[]>([]);
  const canEdit = trip.access_role === "owner" || trip.access_role === "editor";

  const selectPlan = async (plan: Plan, goItinerary = false) => {
    setBusy(`select-${plan.id}`);
    try {
      await post(`/api/trips/${trip.id}/select-plan`, { plan_id: plan.id });
      await reload();
      toast(`已采用方案 ${plan.code} · ${plan.name}`, "success");
      if (goItinerary) navigate(`/trips/${trip.id}/itinerary`);
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const toggleFuse = (id: number) => {
    setFuseIds((prev) => prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id].slice(-3));
  };

  const fuse = async () => {
    if (fuseIds.length < 2) { toast("请至少勾选 2 个方案进行融合", "info"); return; }
    setBusy("fuse");
    try {
      const res = await post<any>(`/api/trips/${trip.id}/fuse`, { plan_ids: fuseIds });
      setFuseIds([]);
      await reload();
      toast(`已生成融合方案：${res.plan?.name || "融合方案"}`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const importKB = async () => {
    setBusy("kb");
    try {
      await post(`/api/knowledge/import-trip/${trip.id}`, {});
      toast("已把当前行程导入个人旅行知识库", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const dimLabel = (plan: Plan, key: string) => plan.analysis?.dimensions?.[key]?.score ?? 0;
  const bestForRow = (getter: (p: Plan) => number | null, mode: "max" | "min") => {
    const values = plans.map((p) => getter(p)).filter((v): v is number => v !== null && Number.isFinite(v));
    if (values.length < 2) return null;
    return mode === "max" ? Math.max(...values) : Math.min(...values);
  };
  const planPerPerson = (p: Plan) => num(p.budget?.estimated_per_person);
  const planTotal = (p: Plan) => num(p.budget?.estimated_total);
  const planAttractions = (p: Plan) => p.analysis?.stats?.attraction_count ?? (p.itinerary?.days || []).reduce((s, d) => s + d.items.filter((i) => i.type === "attraction" && i.slot !== "evening").length, 0);
  const bestScore = bestForRow((p) => num(p.total_score), "max");
  const bestPP = bestForRow(planPerPerson, "min");
  const bestTotal = bestForRow(planTotal, "min");

  return (
    <div>
      <div className="row-between mb-12 wrap">
        <div>
          <h2 style={{ fontSize: 17 }}>方案对比与决策</h2>
          <p className="small muted">先看三套思路的差异和取舍，再选一套继续细化；也可以勾选两到三套，让系统按天融合。</p>
        </div>
        <div className="row gap-8 wrap">
          <button type="button" className="btn btn-sm" onClick={importKB} disabled={busy === "kb"}>{busy === "kb" ? <Loader2 size={14} className="spin" /> : <BookPlus size={15} />} 导入知识库</button>
        </div>
      </div>

      {plans.length >= 2 && (
        <div className="fuse-bar">
          <div className="row gap-8 wrap" style={{ fontSize: 13 }}>
            <Combine size={17} />
            <strong>融合方案：</strong>
            <span className="muted">在下方方案卡片勾选 2-3 套（已选 {fuseIds.length}），系统按天融合并自动去重、重算预算与评分。</span>
          </div>
          <button type="button" className="btn btn-primary btn-sm" onClick={fuse} disabled={fuseIds.length < 2 || busy === "fuse" || !canEdit}>
            {busy === "fuse" ? <Loader2 size={14} className="spin" /> : <Combine size={15} />} 生成融合方案
          </button>
        </div>
      )}

      <div className="plan-grid">
        {plans.map((plan) => {
          const dims = plan.analysis?.dimensions || {};
          const selected = (trip.selected_plan_id || selectedPlan?.id) === plan.id;
          const within = plan.budget?.within_budget;
          return (
            <article key={plan.id} className={`plan-card ${selected ? "selected" : ""}`}>
              <div className="plan-card-head">
                <div className="row gap-10" style={{ alignItems: "flex-start" }}>
                  <div className={`plan-code ${planCodeClass(plan.code)}`}>{plan.code}</div>
                  <div>
                    <div className="plan-title">{plan.name}</div>
                    <div className="plan-tagline">{plan.code === "A" ? "首访优选 · 覆盖核心地标" : plan.code === "B" ? "市井烟火 · 在地文化" : plan.code === "C" ? "少走路 · 控预算 · 留白多" : "博采众长 · 按天融合"}</div>
                  </div>
                </div>
                <div className="score-ring" title="综合评分（8 维加权）"><strong>{plan.total_score}</strong><span>/ 10</span></div>
              </div>

              <div className="row wrap gap-6">
                {selected && <span className="badge badge-teal"><CheckCircle2 size={12} /> 当前采用</span>}
                {plan.ai_enhanced && <span className="badge badge-purple"><Sparkles size={12} /> 大模型文案增强</span>}
                {!plan.ai_enhanced && <span className="badge badge-gray">规则引擎生成</span>}
                {within === true && <span className="badge badge-green"><BadgeCheck size={12} /> 预算内</span>}
                {within === false && <span className="badge badge-amber">超预算 {money(plan.budget?.over_budget_amount)}</span>}
              </div>

              <p className="plan-summary">{plan.summary}</p>

              <ul className="plan-highlights">
                {(plan.highlights || []).map((h, i) => <li key={i}>{h}</li>)}
              </ul>

              <div className="row-between" style={{ background: "var(--surface-2)", borderRadius: 12, padding: "9px 12px", border: "1px solid var(--border)" }}>
                <div>
                  <div className="small muted">预计人均</div>
                  <div style={{ fontWeight: 800, fontSize: 19 }}>{money(plan.budget?.estimated_per_person)}</div>
                </div>
                <div style={{ textAlign: "right" }}>
                  <div className="small muted">{plan.budget?.travelers_count || trip.travelers?.count || 1} 人总计约</div>
                  <div style={{ fontWeight: 800, fontSize: 16 }}>{money(plan.budget?.estimated_total)}</div>
                </div>
              </div>

              <div className="dims-mini">
                {DIM_ORDER.filter((k) => dims[k]).slice(0, 6).map((k) => (
                  <div key={k} className="dim-mini-row">
                    <div className="dim-mini-label"><span>{dims[k].label}</span><b>{dims[k].score}</b></div>
                    <div className="dim-bar"><i style={{ width: `${Math.min(100, Math.max(5, dims[k].score * 10))}%` }} /></div>
                  </div>
                ))}
              </div>

              <div className="pros-cons">
                {(plan.analysis?.pros || []).slice(0, 3).map((p, i) => <div key={`p${i}`} className="pro">＋ {p}</div>)}
                {(plan.analysis?.cons || []).slice(0, 2).map((c, i) => <div key={`c${i}`} className="con">－ {c}</div>)}
              </div>

              {plan.analysis?.ai_comment && <div className="ai-comment"><strong><Sparkles size={12} style={{ verticalAlign: "-1px" }} /> AI 点评：</strong>{plan.analysis.ai_comment}</div>}

              <div className="small muted"><MapPin size={13} style={{ verticalAlign: "-2px" }} /> 推荐住宿：{plan.accommodation?.name || "未定"}（参考 {money(plan.accommodation?.avg_price)}/间/晚）</div>
              {plan.analysis?.best_for && <div className="small muted">适合：{plan.analysis.best_for}</div>}

              <div className="plan-card-actions">
                <button type="button" className={`btn btn-sm ${selected ? "btn-soft" : "btn-primary"}`} onClick={() => selectPlan(plan)} disabled={!canEdit || busy === `select-${plan.id}` || selected}>
                  {busy === `select-${plan.id}` ? <Loader2 size={14} className="spin" /> : <Star size={14} />} {selected ? "已采用" : "采用此方案"}
                </button>
                <button type="button" className="btn btn-sm" onClick={() => selectPlan(plan, true)} disabled={!canEdit || busy === `select-${plan.id}`}>查看行程 <ArrowRight size={14} /></button>
                <button type="button" className={`chip chip-button ${fuseIds.includes(plan.id) ? "chip-active" : ""}`} onClick={() => toggleFuse(plan.id)} title="加入融合候选">
                  {fuseIds.includes(plan.id) ? "✓ 已加入融合" : "＋ 加入融合"}
                </button>
              </div>
            </article>
          );
        })}
      </div>

      {plans.length > 1 && (
        <section className="section-card mt-20">
          <div className="section-title">
            <h3><Info size={18} /> 8 维度横向对比</h3>
            <span className="sub">高分项以底色标出；数值来自确定性规则评分，不由大模型编造</span>
          </div>
          <div className="compare-table-wrap">
            <table className="compare-table">
              <thead>
                <tr>
                  <th style={{ minWidth: 150 }}>对比维度</th>
                  {plans.map((p) => <th key={p.id} className="num"><span className={`badge ${p.code === "F" ? "badge-purple" : "badge-teal"}`}>{p.code === "F" ? "融合" : `方案 ${p.code}`}</span><div style={{ marginTop: 3 }}>{p.name}</div></th>)}
                </tr>
              </thead>
              <tbody>
                {DIM_ORDER.map((key) => {
                  const label = plans[0]?.analysis?.dimensions?.[key]?.label || key;
                  const best = bestForRow((p) => dimLabel(p, key), "max");
                  return (
                    <tr key={key}>
                      <td style={{ fontWeight: 600 }}>{label}</td>
                      {plans.map((p) => {
                        const v = dimLabel(p, key);
                        return <td key={p.id} className={`num ${best !== null && v === best ? "best" : ""}`}>{v ? `${v} / 10` : "—"}</td>;
                      })}
                    </tr>
                  );
                })}
                <tr>
                  <td style={{ fontWeight: 600 }}>综合评分</td>
                  {plans.map((p) => <td key={p.id} className={`num ${bestScore !== null && num(p.total_score) === bestScore ? "best" : ""}`} style={{ fontWeight: 800 }}>{p.total_score} / 10</td>)}
                </tr>
                <tr>
                  <td style={{ fontWeight: 600 }}>预计人均</td>
                  {plans.map((p) => <td key={p.id} className={`num ${bestPP !== null && planPerPerson(p) === bestPP ? "best" : ""}`}>{money(planPerPerson(p))}</td>)}
                </tr>
                <tr>
                  <td style={{ fontWeight: 600 }}>预计总花费</td>
                  {plans.map((p) => <td key={p.id} className={`num ${bestTotal !== null && planTotal(p) === bestTotal ? "best" : ""}`}>{money(planTotal(p))}</td>)}
                </tr>
                <tr>
                  <td style={{ fontWeight: 600 }}>主要景点数</td>
                  {plans.map((p) => <td key={p.id} className="num">{planAttractions(p)} 个</td>)}
                </tr>
                <tr>
                  <td style={{ fontWeight: 600 }}>推荐住宿片区</td>
                  {plans.map((p) => <td key={p.id} className="num">{p.accommodation?.name || "—"}</td>)}
                </tr>
                <tr>
                  <td style={{ fontWeight: 600 }}>日均游览 / 转场</td>
                  {plans.map((p) => <td key={p.id} className="num">{p.analysis?.stats ? `${p.analysis.stats.avg_daily_attraction_minutes} 分 / ${p.analysis.stats.avg_daily_transit_minutes} 分` : "—"}</td>)}
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      )}

      {selectedPlan && (
        <section className="section-card mt-20">
          <div className="section-title">
            <h3><Wallet size={18} /> 当前方案「{selectedPlan.code === "F" ? "融合方案" : `方案 ${selectedPlan.code}`}」的注意事项</h3>
            <span className="sub">预约提醒、避坑、天气与信息来源说明</span>
          </div>
          <div className="notes-grid">
            {(selectedPlan.notes || []).map((n, i) => (
              <div key={i} className="note-card">
                <strong>{n.title}</strong>
                <div className="muted" style={{ color: "var(--text-2)" }}>{n.content}</div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
