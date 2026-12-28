import { useCallback, useEffect, useMemo, useState } from "react";
import { useOutletContext } from "react-router-dom";
import {
  AlertTriangle, ArrowDownRight, ArrowUpRight, CheckCircle2, CircleDollarSign, Info, Loader2, Plus, Receipt, Trash2, Users, Wallet,
} from "lucide-react";
import { Modal } from "../components/Modal";
import { del, get, post, put } from "../lib/api";
import { BUDGET_LABELS, errorMessage, money, num } from "../lib/format";
import { useToast } from "../context/ToastContext";
import type { TripContextValue } from "./TripLayout";

const CAT_ICONS: Record<string, string> = { transport: "🚇", accommodation: "🏨", food: "🍜", tickets: "🎫", entertainment: "🎡", shopping: "🛍️", other: "📦" };

export function TripBudget() {
  const ctx = useOutletContext<TripContextValue>();
  const { trip, selectedPlan, reload } = ctx;
  const { toast } = useToast();
  const plans = trip.plans || [];
  const [planId, setPlanId] = useState<number | null>(selectedPlan?.id || null);
  const [overview, setOverview] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [namesInput, setNamesInput] = useState("");
  const [addOpen, setAddOpen] = useState(false);
  const [form, setForm] = useState({ category: "food", title: "", amount: "", payer: "", participants: [] as string[], spent_at: new Date().toISOString().slice(0, 10), note: "" });

  useEffect(() => {
    if (selectedPlan?.id && !plans.some((p) => p.id === planId)) setPlanId(selectedPlan.id);
  }, [selectedPlan?.id]);

  const fetchBudget = useCallback(async () => {
    setLoading(true);
    try {
      const res = await get<any>(`/api/trips/${trip.id}/budget${planId ? `?plan_id=${planId}` : ""}`);
      setOverview(res);
      setNamesInput((res.member_names || []).join("、"));
    } catch (err: any) {
      toast(errorMessage(err), "error");
    } finally { setLoading(false); }
  }, [trip.id, planId, toast]);

  useEffect(() => { fetchBudget(); }, [fetchBudget, trip.updated_at]);

  const names = useMemo<string[]>(() => {
    const src = overview?.member_names || [];
    return src.length ? src : ["同行人1"];
  }, [overview?.member_names]);

  const saveNames = async () => {
    const arr = namesInput.split(/[,，、]/).map((s) => s.trim()).filter(Boolean).slice(0, 20);
    if (arr.length === 0) { toast("至少保留一个同行人名字", "info"); return; }
    setBusy("names");
    try {
      await put(`/api/trips/${trip.id}`, { travelers: { member_names: arr } });
      await reload();
      await fetchBudget();
      toast("同行人名单已保存，分摊结果已更新", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const openAdd = () => {
    setForm({ category: "food", title: "", amount: "", payer: names[0] || "", participants: [...names], spent_at: new Date().toISOString().slice(0, 10), note: "" });
    setAddOpen(true);
  };

  const toggleParticipant = (name: string) => {
    setForm((f) => ({ ...f, participants: f.participants.includes(name) ? f.participants.filter((x) => x !== name) : [...f.participants, name] }));
  };

  const submitExpense = async () => {
    if (!form.title.trim()) { toast("请填写消费项目名称", "info"); return; }
    const amount = Number(form.amount);
    if (!(amount > 0)) { toast("请输入大于 0 的金额", "info"); return; }
    if (!form.payer.trim()) { toast("请填写付款人", "info"); return; }
    if (form.participants.length === 0) { toast("至少选择一位分摊人", "info"); return; }
    setBusy("add");
    try {
      const res = await post<any>(`/api/trips/${trip.id}/expenses`, {
        category: form.category, title: form.title.trim(), amount, payer: form.payer.trim(),
        participants: form.participants, spent_at: form.spent_at, note: form.note.trim(), plan_id: planId,
      });
      setOverview(res.overview);
      setAddOpen(false);
      toast("消费记录已添加，预算对比与分摊已更新", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const removeExpense = async (id: number, title: string) => {
    if (!window.confirm(`确认删除消费记录「${title}」？`)) return;
    setBusy(`del-${id}`);
    try {
      const res = await del<any>(`/api/trips/${trip.id}/expenses/${id}`);
      setOverview(res.overview);
      toast("消费记录已删除", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  if (loading && !overview) return <div className="section-card empty-state"><div className="loader-ring" style={{ margin: "0 auto 12px" }} /><p>正在计算预算…</p></div>;
  if (!overview) return <div className="section-card empty-state"><p>暂无预算数据。</p></div>;

  const est = overview.estimated;
  const act = overview.actual;
  const remaining = act.remaining;
  const pct = est.total > 0 ? Math.min(100, Math.round((act.total / est.total) * 100)) : 0;
  const maxCat = Math.max(...overview.comparison.map((c: any) => Math.max(c.planned, c.actual)), 1);

  return (
    <div>
      <div className="row-between mb-12 wrap gap-10">
        <div>
          <h2 style={{ fontSize: 17 }}>预算管理</h2>
          <p className="small muted">按已选方案对比预算与实际支出，支持多人分摊结算；金额均为人民币估算或实际记录。</p>
        </div>
        <div className="row gap-8 wrap">
          {plans.length > 1 && (
            <label className="row gap-6 small muted" style={{ fontWeight: 600 }}>对比方案
              <select value={planId || ""} onChange={(e) => setPlanId(e.target.value ? Number(e.target.value) : null)} style={{ width: "auto", padding: "6px 10px", fontSize: 12.5 }} aria-label="选择预算对比方案">
                {plans.map((p) => <option key={p.id} value={p.id}>方案 {p.code} · {p.name}</option>)}
              </select>
            </label>
          )}
          <button type="button" className="btn btn-primary btn-sm" onClick={openAdd} disabled={trip.access_role === "viewer"}><Plus size={15} /> 记录一笔消费</button>
        </div>
      </div>

      <div className="budget-top">
        <div className="stat-card">
          <span className="stat-icon" style={{ background: "var(--primary-soft)", color: "var(--primary-text)" }}><Wallet size={19} /></span>
          <div><div className="stat-label">方案预计总花费</div><div className="stat-value">{money(est.total)}</div><div className="stat-sub">人均 {money(est.per_person)} · {overview.plan_name || "方案"}</div></div>
        </div>
        <div className="stat-card">
          <span className="stat-icon" style={{ background: "var(--accent-soft)", color: "var(--accent)" }}><Receipt size={19} /></span>
          <div><div className="stat-label">实际已记录</div><div className="stat-value">{money(act.total)}</div><div className="stat-sub">{act.count} 笔消费 · 人均 {money(act.per_person)}</div></div>
        </div>
        <div className="stat-card">
          <span className="stat-icon" style={{ background: remaining != null && remaining < 0 ? "var(--danger-soft)" : "var(--ok-soft)", color: remaining != null && remaining < 0 ? "var(--danger)" : "var(--ok)" }}>
            {remaining != null && remaining < 0 ? <ArrowUpRight size={19} /> : <ArrowDownRight size={19} />}
          </span>
          <div>
            <div className="stat-label">{remaining != null && remaining < 0 ? "已超出预计" : "相对预计剩余"}</div>
            <div className="stat-value" style={{ color: remaining != null && remaining < 0 ? "var(--danger)" : undefined }}>{remaining == null ? "—" : money(Math.abs(remaining))}</div>
            <div className="stat-sub">已记录占预计 {pct}%</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}><CircleDollarSign size={19} /></span>
          <div>
            <div className="stat-label">方案预算状态</div>
            <div className="stat-value" style={{ fontSize: 17, paddingTop: 4 }}>
              {overview.estimated && num(est.total) > 0 ? (
                trip.constraints?.budget_per_person || trip.constraints?.budget_total ? "已设预算上限" : "未设上限"
              ) : "—"}
            </div>
            <div className="stat-sub">预计人均 {money(est.per_person)}</div>
          </div>
        </div>
      </div>

      <div className="budget-layout">
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <section className="section-card">
            <div className="section-title">
              <h3><CircleDollarSign size={18} /> 分类预算 vs 实际</h3>
              <span className="sub">进度条按同一比例绘制，超出预计的类别以橙红色显示</span>
            </div>
            <div className="mb-12">
              {overview.comparison.map((c: any) => {
                const over = c.actual > c.planned && c.planned > 0;
                return (
                  <div key={c.category} className="budget-bar-row">
                    <span style={{ fontWeight: 600 }}>{CAT_ICONS[c.category]} {c.label}</span>
                    <div>
                      <div className="budget-bar-track">
                        <i className={over ? "over" : ""} style={{ width: `${Math.min(100, Math.max(c.actual > 0 ? 3 : 0, (c.actual / maxCat) * 100))}%` }} />
                      </div>
                      <div className="row-between tiny muted" style={{ marginTop: 2 }}>
                        <span>实际 {money(c.actual)}</span>
                        <span>预计 {money(c.planned)}</span>
                      </div>
                    </div>
                    <div className={`budget-bar-num ${over ? "negative" : ""}`} style={over ? { color: "var(--danger)", fontWeight: 700 } : undefined}>
                      {over ? `超 ${money(c.over)}` : `余 ${money(c.remaining)}`}
                    </div>
                  </div>
                );
              })}
            </div>
            <div className="compare-table-wrap">
              <table className="budget-table">
                <thead><tr><th>类别</th><th className="num">方案预计</th><th className="num">实际支出</th><th className="num">差额（预计-实际）</th></tr></thead>
                <tbody>
                  {overview.comparison.map((c: any) => (
                    <tr key={c.category}>
                      <td>{c.label}</td>
                      <td className="num">{money(c.planned)}</td>
                      <td className="num">{money(c.actual)}</td>
                      <td className={`num ${c.remaining < 0 ? "negative" : "positive"}`}>{c.remaining < 0 ? `- ${money(Math.abs(c.remaining))}` : money(c.remaining)}</td>
                    </tr>
                  ))}
                  <tr style={{ fontWeight: 800, background: "var(--surface-2)" }}>
                    <td>合计</td><td className="num">{money(est.total)}</td><td className="num">{money(act.total)}</td><td className={`num ${(remaining || 0) < 0 ? "negative" : "positive"}`}>{remaining == null ? "—" : remaining < 0 ? `- ${money(Math.abs(remaining))}` : money(remaining)}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section className="section-card">
            <div className="section-title"><h3><Info size={18} /> 预算口径与假设</h3></div>
            <ul style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 12.5, color: "var(--text-2)", lineHeight: 1.65 }}>
              {((overview.plan_id ? plans.find((p) => p.id === overview.plan_id)?.budget?.assumptions : null) || selectedPlan?.budget?.assumptions || []).map((a: string, i: number) => (
                <li key={i}>· {a}</li>
              ))}
            </ul>
            <p className="tiny muted mt-8">预算为规划阶段估算，实际支出以你记录的数据为准；“预计-实际”为负表示该类别已超出方案预计。</p>
          </section>
        </div>

        <aside style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <section className="section-card">
            <div className="section-title"><h3><Users size={18} /> 多人分摊结算</h3></div>
            <label className="field">
              <span>同行人名单（顿号或逗号分隔）</span>
              <div className="row gap-6">
                <input value={namesInput} onChange={(e) => setNamesInput(e.target.value)} placeholder="例如：我、小王、小李、小张" disabled={trip.access_role === "viewer"} />
                <button type="button" className="btn btn-sm btn-soft" onClick={saveNames} disabled={busy === "names" || trip.access_role === "viewer"}>{busy === "names" ? <Loader2 size={13} className="spin" /> : "保存"}</button>
              </div>
            </label>
            <div style={{ marginTop: 4 }}>
              {Object.entries(overview.settlement?.balances || {}).map(([name, b]: any) => (
                <div key={name} className="row-between" style={{ padding: "7px 0", borderBottom: "1px dashed var(--border)", fontSize: 12.5 }}>
                  <div><strong>{name}</strong><div className="tiny muted">已付 {money(b.paid)} · 应分摊 {money(b.owed)}</div></div>
                  <span className={`badge ${b.net > 0.009 ? "badge-green" : b.net < -0.009 ? "badge-red" : "badge-gray"}`}>{b.net > 0.009 ? `应收 ${money(b.net)}` : b.net < -0.009 ? `应付 ${money(-b.net)}` : "已结清"}</span>
                </div>
              ))}
            </div>
            <div className="mt-12">
              <div className="small muted mb-8" style={{ fontWeight: 700 }}>建议转账方案</div>
              {(overview.settlement?.transfers || []).length === 0 ? (
                <p className="small muted">{act.count === 0 ? "记录消费后，这里会自动计算谁该转给谁多少钱。" : "当前无需转账或未指定分摊人。"}</p>
              ) : (
                overview.settlement.transfers.map((t: any, i: number) => (
                  <div key={i} className="settlement-row">
                    <span><strong>{t.from}</strong> <span className="muted">→</span> <strong>{t.to}</strong></span>
                    <span className="badge badge-teal">{money(t.amount)}</span>
                  </div>
                ))
              )}
            </div>
            <p className="tiny muted mt-8">分摊规则：每笔消费按所选分摊人平均分摊；未选择分摊人时默认按名单全员分摊。</p>
          </section>

          <section className="section-card">
            <div className="section-title">
              <h3><Receipt size={18} /> 实际消费记录</h3>
              <button type="button" className="btn btn-sm btn-soft" onClick={openAdd} disabled={trip.access_role === "viewer"}><Plus size={14} /> 添加</button>
            </div>
            {overview.expenses.length === 0 ? (
              <div className="empty-state" style={{ padding: "20px 10px" }}>
                <div className="empty-icon"><Receipt size={22} /></div>
                <p className="small">还没有消费记录。旅途中每花一笔就记一笔，系统会自动对比预算并计算分摊。</p>
              </div>
            ) : (
              overview.expenses.map((e: any) => (
                <div key={e.id} className="expense-row">
                  <span className="expense-cat">{CAT_ICONS[e.category] || "📦"}</span>
                  <div className="grow">
                    <div className="expense-title">{e.title}</div>
                    <div className="expense-meta">{e.spent_at} · {BUDGET_LABELS[e.category] || e.category} · {e.payer} 付款 · 分摊：{(e.participants || []).join("、") || "默认"}{e.note ? ` · ${e.note}` : ""}</div>
                  </div>
                  <span className="expense-amount">{money(e.amount, 2)}</span>
                  <button type="button" className="icon-btn" onClick={() => removeExpense(e.id, e.title)} disabled={trip.access_role === "viewer" || busy === `del-${e.id}`} aria-label="删除消费记录"><Trash2 size={15} /></button>
                </div>
              ))
            )}
          </section>
        </aside>
      </div>

      <Modal open={addOpen} title="记录一笔实际消费" subtitle="保存后自动更新预算对比与多人分摊" onClose={() => setAddOpen(false)} size="md" busy={busy === "add"}
        footer={<><button type="button" className="btn" onClick={() => setAddOpen(false)} disabled={busy === "add"}>取消</button><button type="button" className="btn btn-primary" onClick={submitExpense} disabled={busy === "add"}>{busy === "add" ? <Loader2 size={14} className="spin" /> : <CheckCircle2 size={14} />} 保存消费</button></>}>
        <div className="form-grid">
          <label className="field"><span>消费类别</span>
            <select value={form.category} onChange={(e) => setForm((f) => ({ ...f, category: e.target.value }))}>
              {Object.entries(BUDGET_LABELS).map(([k, v]) => <option key={k} value={k}>{CAT_ICONS[k]} {v}</option>)}
            </select>
          </label>
          <label className="field"><span>消费日期</span><input type="date" value={form.spent_at} onChange={(e) => setForm((f) => ({ ...f, spent_at: e.target.value }))} /></label>
        </div>
        <div className="form-grid">
          <label className="field"><span>项目名称</span><input value={form.title} onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))} placeholder="例如：楼外楼晚餐、西湖游船" maxLength={80} /></label>
          <label className="field"><span>金额（元）</span><input type="number" min={0.01} step="0.01" value={form.amount} onChange={(e) => setForm((f) => ({ ...f, amount: e.target.value }))} placeholder="0.00" /></label>
        </div>
        <label className="field"><span>付款人</span>
          <input list="payer-names" value={form.payer} onChange={(e) => setForm((f) => ({ ...f, payer: e.target.value }))} placeholder="谁付的钱" />
          <datalist id="payer-names">{names.map((n) => <option key={n} value={n} />)}</datalist>
        </label>
        <div className="field">
          <span>参与分摊的人（默认全员，可取消不参与的人）</span>
          <div className="check-chips">
            {names.map((n) => (
              <button key={n} type="button" className={`chip chip-button ${form.participants.includes(n) ? "chip-active" : ""}`} onClick={() => toggleParticipant(n)}>{form.participants.includes(n) ? "✓ " : ""}{n}</button>
            ))}
          </div>
          {form.participants.length > 0 && Number(form.amount) > 0 && <span className="hint">每人分摊约 {money(Number(form.amount) / form.participants.length, 2)}</span>}
        </div>
        <label className="field"><span>备注（可选）</span><input value={form.note} onChange={(e) => setForm((f) => ({ ...f, note: e.target.value }))} placeholder="例如：含酒水；已使用优惠券" maxLength={200} /></label>
      </Modal>
    </div>
  );
}
