import React, { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, Link } from "react-router-dom";
import {
  AlertCircle, BadgeCheck, ChevronDown, ChevronUp, Cpu, Loader2, MapPin, Route, ShieldCheck, Sparkles, Wand2,
} from "lucide-react";
import { get, post } from "../lib/api";
import { AVOID_OPTIONS, EXAMPLE_PROMPTS, INTERESTS, PACE_OPTIONS, TRANSPORT_OPTIONS } from "../lib/constants";
import { errorMessage } from "../lib/format";
import { useToast } from "../context/ToastContext";

const STEP_LABELS = ["解析需求与约束", "目的地数据与天气", "生成三套差异化方案", "校验路线、预算与来源"];

const EMPTY_FORM = {
  destination: "", days: "", start_date: "", travelers_count: "", children: "", elderly: "",
  budget_per_person: "", budget_total: "", pace: "moderate", transport: "public_transit",
  dietary: "", must_visit: "", notes: "",
};

interface AIStatus { any_model_configured: boolean; chat_ready: boolean; functions: Record<string, string[]> }

export function Planner() {
  const location = useLocation() as any;
  const navigate = useNavigate();
  const { toast } = useToast();
  const initialPrompt: string = location.state?.prompt || "";
  const initialDestination: string = location.state?.destination || "";
  const [prompt, setPrompt] = useState(initialPrompt);
  const [advancedOpen, setAdvancedOpen] = useState(Boolean(initialDestination));
  const [form, setForm] = useState({ ...EMPTY_FORM, destination: initialDestination });
  const [interests, setInterests] = useState<string[]>([]);
  const [avoid, setAvoid] = useState<string[]>([]);
  const [usePersonalization, setUsePersonalization] = useState(true);
  const [parsed, setParsed] = useState<any>(null);
  const [parsing, setParsing] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState("");
  const [destNames, setDestNames] = useState<string[]>([]);
  const [ai, setAi] = useState<AIStatus | null>(null);
  const timerRef = useRef<number | null>(null);
  const didAuto = useRef(false);

  useEffect(() => {
    get<{ destinations: { name: string }[] }>("/api/destinations").then((r) => setDestNames((r.destinations || []).map((d) => d.name))).catch(() => undefined);
    get<AIStatus>("/api/ai/status").then(setAi).catch(() => undefined);
    return () => { if (timerRef.current) window.clearInterval(timerRef.current); };
  }, []);

  const applyParsed = useCallback((p: any) => {
    const c = p?.constraints || {};
    setForm({
      destination: c.destination || "", days: c.days ? String(c.days) : "", start_date: c.start_date || "",
      travelers_count: c.travelers_count ? String(c.travelers_count) : "", children: c.children ? String(c.children) : "",
      elderly: c.elderly ? String(c.elderly) : "",
      budget_per_person: c.budget_per_person != null ? String(c.budget_per_person) : "",
      budget_total: c.budget_total != null ? String(c.budget_total) : "",
      pace: c.pace || "moderate", transport: c.transport || "public_transit",
      dietary: c.dietary || "", must_visit: Array.isArray(c.must_visit) ? c.must_visit.join("、") : "", notes: c.notes || "",
    });
    setInterests(Array.isArray(c.interests) ? c.interests : []);
    setAvoid(Array.isArray(c.avoid) ? c.avoid : []);
  }, []);

  const doParse = useCallback(async (text: string, silent = false) => {
    if (!text.trim()) { if (!silent) toast("请先输入旅行需求", "info"); return; }
    setParsing(true);
    try {
      const res = await post<any>("/api/ai/parse", { text, use_ai: true });
      setParsed(res);
      applyParsed(res);
      if (res.llm_used) toast("已由大模型辅助解析需求", "success");
      if (!silent && res.missing_fields?.length) toast(`还有 ${res.missing_fields.length} 项信息未识别，可在高级选项中补充`, "info");
    } catch (err: any) {
      if (!silent) toast(errorMessage(err), "error");
    } finally {
      setParsing(false);
    }
  }, [applyParsed, toast]);

  useEffect(() => {
    if (initialPrompt && !didAuto.current) {
      didAuto.current = true;
      doParse(initialPrompt, true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const setField = (key: keyof typeof EMPTY_FORM, value: string) => setForm((f) => ({ ...f, [key]: value }));
  const toggle = (list: string[], setList: (v: string[]) => void, item: string) => {
    setList(list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);
  };

  const collectOverrides = (): Record<string, any> => {
    const o: Record<string, any> = parsed?.constraints ? { ...parsed.constraints } : {};
    delete o.raw_prompt;
    const setIf = (key: string, value: any) => { if (value !== "" && value !== null && value !== undefined && !(typeof value === "number" && Number.isNaN(value))) o[key] = value; };
    setIf("destination", form.destination.trim());
    if (form.days) setIf("days", Number(form.days));
    setIf("start_date", form.start_date);
    if (form.travelers_count) setIf("travelers_count", Number(form.travelers_count));
    setIf("children", form.children === "" ? undefined : Number(form.children));
    setIf("elderly", form.elderly === "" ? undefined : Number(form.elderly));
    if (form.budget_per_person !== "") setIf("budget_per_person", Number(form.budget_per_person)); else if (parsed) o.budget_per_person = null;
    if (form.budget_total !== "") setIf("budget_total", Number(form.budget_total)); else if (parsed) o.budget_total = null;
    o.pace = form.pace;
    o.transport = form.transport;
    setIf("dietary", form.dietary.trim());
    setIf("notes", form.notes.trim());
    const must = form.must_visit.split(/[,，、]/).map((s) => s.trim()).filter(Boolean);
    if (must.length || parsed) o.must_visit = must;
    if (interests.length || parsed) o.interests = interests;
    if (avoid.length || parsed) o.avoid = avoid;
    o.use_personalization = usePersonalization;
    return o;
  };

  const generate = async () => {
    if (!prompt.trim() && !form.destination.trim()) {
      setError("请输入旅行需求，或至少在高级选项中填写目的地。");
      return;
    }
    setError("");
    setGenerating(true);
    setProgress(0);
    timerRef.current = window.setInterval(() => {
      setProgress((p) => (p < STEP_LABELS.length - 1 ? p + 1 : p));
    }, 900);
    try {
      const res = await post<any>("/api/trips", { prompt: prompt.trim(), constraints: collectOverrides(), use_ai: true });
      navigate(`/trips/${res.id}`, { state: { justGenerated: true } });
    } catch (err: any) {
      setError(errorMessage(err));
      toast(errorMessage(err), "error");
    } finally {
      if (timerRef.current) window.clearInterval(timerRef.current);
      setGenerating(false);
    }
  };

  const missingLabels: Record<string, string> = { destination: "目的地", start_date: "出发日期", days: "天数", budget: "预算" };

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>AI 智能旅游规划</h1>
          <p>用自然语言描述需求，自动解析约束，生成 3 套可对比、可编辑、可执行的旅行方案。</p>
        </div>
        <div className="page-actions">
          <Link to="/destinations" className="btn btn-ghost">先看目的地知识库</Link>
        </div>
      </div>

      <div className="planner-layout">
        <div className="planner-side" style={{ gap: 16 }}>
          <section className="card planner-prompt-card">
            <div className="section-title">
              <h3><Wand2 size={18} /> 描述你的旅行想法</h3>
              <span className="sub">像跟朋友聊天一样，说清关键条件即可</span>
            </div>
            <div className="row wrap gap-6 mb-12">
              {EXAMPLE_PROMPTS.map((p, i) => (
                <button key={i} type="button" className="chip chip-button" onClick={() => { setPrompt(p); doParse(p); }}>
                  {i === 0 ? "杭州 · 美食本地 3 天" : i === 1 ? "北京 · 带父母 4 天" : i === 2 ? "成都 · 周末 2 天" : "上海 · 亲子 4 天"}
                </button>
              ))}
            </div>
            <textarea
              className="prompt-area"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              maxLength={3000}
              placeholder="例如：我准备元旦和三个朋友去杭州玩三天，预算每人 1500 元，希望体验当地特色美食，不想去太商业化的网红景点，希望路线合理，不要每天走太多路。"
              aria-label="旅行需求描述"
            />
            <div className="prompt-toolbar">
              <span className="small muted">{prompt.length} / 3000 字 · 支持目的地、天数、人数、日期、预算、偏好与忌好</span>
              <div className="row gap-8 wrap">
                <button type="button" className="btn" onClick={() => doParse(prompt)} disabled={parsing || generating || !prompt.trim()}>
                  {parsing ? <Loader2 size={15} className="spin" /> : <Sparkles size={15} />} 仅解析需求
                </button>
                <button type="button" className="btn btn-primary" onClick={generate} disabled={generating || parsing}>
                  {generating ? <Loader2 size={16} className="spin" /> : <Sparkles size={16} />} 生成 3 套方案
                </button>
              </div>
            </div>

            {error && <div className="alert alert-error mt-12" role="alert"><AlertCircle size={15} style={{ verticalAlign: "-2px" }} /> {error}</div>}

            {parsed && (
              <div className="parsed-panel">
                <div className="row-between">
                  <strong style={{ fontSize: 13.5 }}>需求解析结果 <span className="muted small" style={{ fontWeight: 400 }}>· {parsed.method === "rules+llm" ? `规则 + 大模型（${parsed.llm_model || "LLM"}）` : "规则引擎"}</span></strong>
                  {parsed.missing_fields?.length > 0 && <span className="badge badge-amber">待补充：{parsed.missing_fields.map((f: string) => missingLabels[f] || f).join("、")}</span>}
                </div>
                <div className="parsed-grid">
                  <ParsedItem k="目的地" v={form.destination || "未识别"} />
                  <ParsedItem k="出发日期" v={form.start_date || "未指定（默认一周后）"} />
                  <ParsedItem k="天数" v={form.days ? `${form.days} 天` : "默认 3 天"} />
                  <ParsedItem k="同行人数" v={`${form.travelers_count || 1} 人${Number(form.children) ? ` · 含儿童 ${form.children}` : ""}${Number(form.elderly) ? ` · 含老人 ${form.elderly}` : ""}`} />
                  <ParsedItem k="预算" v={`${form.budget_per_person ? `人均 ¥${form.budget_per_person}` : form.budget_total ? `总计 ¥${form.budget_total}` : "未设置"}`} />
                  <ParsedItem k="节奏" v={PACE_OPTIONS.find((p) => p.value === form.pace)?.label || form.pace} />
                  <ParsedItem k="交通" v={TRANSPORT_OPTIONS.find((p) => p.value === form.transport)?.label || form.transport} />
                  <ParsedItem k="兴趣" v={interests.length ? interests.join("、") : "未指定"} />
                  <ParsedItem k="避开" v={avoid.length ? avoid.join("、") : "无"} />
                  {form.dietary && <ParsedItem k="饮食" v={form.dietary} />}
                </div>
                {parsed.warnings?.length > 0 && (
                  <div className="alert alert-warn mt-12" style={{ marginBottom: 0 }}>
                    {parsed.warnings.map((w: string, i: number) => <div key={i}>· {w}</div>)}
                  </div>
                )}
                {parsed.missing_fields?.length > 0 && (
                  <p className="small muted mt-8">缺失项不会阻止生成：未指定日期默认一周后，未指定天数默认 3 天，未指定预算则不设上限。你也可以展开下方“高级选项”精确填写。</p>
                )}
              </div>
            )}

            <button type="button" className="advanced-toggle mt-12" onClick={() => setAdvancedOpen((v) => !v)}>
              {advancedOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />} 高级选项（精确控制约束）{advancedOpen ? "" : " · 可选"}
            </button>

            {advancedOpen && (
              <div className="advanced-panel">
                <div className="form-grid-3">
                  <label className="field">
                    <span>目的地</span>
                    <input list="dest-names" value={form.destination} onChange={(e) => setField("destination", e.target.value)} placeholder="如 杭州（也支持其他城市）" />
                    <datalist id="dest-names">{destNames.map((n) => <option key={n} value={n} />)}</datalist>
                  </label>
                  <label className="field"><span>出发日期</span><input type="date" value={form.start_date} onChange={(e) => setField("start_date", e.target.value)} /></label>
                  <label className="field"><span>天数</span><input type="number" min={1} max={15} value={form.days} onChange={(e) => setField("days", e.target.value)} placeholder="3" /></label>
                </div>
                <div className="form-grid-3">
                  <label className="field"><span>同行人数（含自己）</span><input type="number" min={1} max={20} value={form.travelers_count} onChange={(e) => setField("travelers_count", e.target.value)} placeholder="1" /></label>
                  <label className="field"><span>其中儿童</span><input type="number" min={0} max={10} value={form.children} onChange={(e) => setField("children", e.target.value)} placeholder="0" /></label>
                  <label className="field"><span>其中老人</span><input type="number" min={0} max={10} value={form.elderly} onChange={(e) => setField("elderly", e.target.value)} placeholder="0" /></label>
                </div>
                <div className="form-grid">
                  <label className="field"><span>人均预算（元）</span><input type="number" min={0} value={form.budget_per_person} onChange={(e) => setField("budget_per_person", e.target.value)} placeholder="留空表示不设限" /></label>
                  <label className="field"><span>总预算（元）</span><input type="number" min={0} value={form.budget_total} onChange={(e) => setField("budget_total", e.target.value)} placeholder="可选" /></label>
                </div>
                <div className="form-grid">
                  <label className="field"><span>行程节奏</span>
                    <select value={form.pace} onChange={(e) => setField("pace", e.target.value)}>{PACE_OPTIONS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}</select>
                  </label>
                  <label className="field"><span>市内交通方式</span>
                    <select value={form.transport} onChange={(e) => setField("transport", e.target.value)}>{TRANSPORT_OPTIONS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}</select>
                  </label>
                </div>
                <div className="field">
                  <span>兴趣偏好</span>
                  <div className="check-chips">{INTERESTS.map((i) => <button key={i} type="button" className={`chip chip-button ${interests.includes(i) ? "chip-active" : ""}`} onClick={() => toggle(interests, setInterests, i)}>{i}</button>)}</div>
                </div>
                <div className="field">
                  <span>想避开的类型</span>
                  <div className="check-chips">{AVOID_OPTIONS.map((i) => <button key={i} type="button" className={`chip chip-button ${avoid.includes(i) ? "chip-active" : ""}`} onClick={() => toggle(avoid, setAvoid, i)}>{i}</button>)}</div>
                </div>
                <div className="form-grid">
                  <label className="field"><span>饮食偏好 / 禁忌</span><input value={form.dietary} onChange={(e) => setField("dietary", e.target.value)} placeholder="如 不吃辣、素食、海鲜过敏" /></label>
                  <label className="field"><span>必去景点（逗号分隔）</span><input value={form.must_visit} onChange={(e) => setField("must_visit", e.target.value)} placeholder="如 灵隐寺、浙江省博物馆" /></label>
                </div>
                <label className="field"><span>其他要求</span><textarea rows={2} value={form.notes} onChange={(e) => setField("notes", e.target.value)} placeholder="例如：有一天想安排博物馆室内行程；需要无障碍路线…" /></label>
                <label className="checkbox-row">
                  <input type="checkbox" checked={usePersonalization} onChange={(e) => setUsePersonalization(e.target.checked)} />
                  参考我的个人知识库与偏好（去过的城市、喜欢的餐馆、避雷记录）
                </label>
              </div>
            )}

            {generating && (
              <div className="loading-panel">
                <div className="row gap-8"><span className="loader-ring" style={{ width: 20, height: 20, borderWidth: 2 }} /><strong>正在生成你的旅行方案…</strong></div>
                <div className="progress-steps">
                  {STEP_LABELS.map((label, i) => (
                    <div key={label} className={`progress-step ${i < progress ? "done" : i === progress ? "active" : ""}`}>
                      {i < progress ? <BadgeCheck size={14} /> : <span>{i + 1}.</span>} {label}
                    </div>
                  ))}
                </div>
                <p className="small muted mt-8">真实处理中：解析需求 → 读取目的地档案 → 实时天气预报 → 约束规划 → 预算与路线校验。通常需要 5-20 秒（启用云端大模型时略久；使用本机 Qwen3 1.7B 本地模型整趟生成约 40-60 秒）。</p>
              </div>
            )}
          </section>
        </div>

        <aside className="planner-side">
          <section className="section-card">
            <div className="section-title"><h3><Route size={18} /> 规划引擎如何工作</h3></div>
            <div className="how-step"><span className="how-num">1</span><div><strong>理解约束</strong><p>解析目的地、日期、天数、人数、预算、兴趣、忌好与节奏；配置模型后由大模型辅助补全。</p></div></div>
            <div className="how-step"><span className="how-num">2</span><div><strong>读取可验证档案</strong><p>使用本地目的地知识库或实时联网检索，记录来源、可信度与最后核实时间，不编造票价与开放时间。</p></div></div>
            <div className="how-step"><span className="how-num">3</span><div><strong>约束规划三套方案</strong><p>按片区聚类、闭馆日、节奏与预算生成 A 经典 / B 本地深度 / C 轻松高性价比三套路线，并实时查天气。</p></div></div>
            <div className="how-step"><span className="how-num">4</span><div><strong>评分、编辑与执行</strong><p>8 个维度对比评分；可手动编辑、AI 对话修改、看地图与预算、导出 PDF/Word/Excel，并扫码同步到手机。</p></div></div>
          </section>

          <section className="section-card">
            <div className="section-title"><h3><Cpu size={18} /> 当前 AI 配置</h3></div>
            {ai?.any_model_configured ? (
              <>
                <div className="alert alert-ok" style={{ marginBottom: 10 }}><BadgeCheck size={14} style={{ verticalAlign: "-2px" }} /> 已配置模型：{Object.entries(ai.functions || {}).filter(([, v]) => v.length > 0).length} 项功能可用</div>
                <p className="small muted">核心规划始终由确定性约束引擎完成；大模型仅负责需求理解增强、方案文案与解读，以及对话助手，不会绕过事实与预算校验。</p>
              </>
            ) : (
              <>
                <div className="alert alert-info" style={{ marginBottom: 10 }}><ShieldCheck size={14} style={{ verticalAlign: "-2px" }} /> 尚未配置大模型，核心规划仍可用</div>
                <p className="small muted">当前会用规则引擎完成需求解析、三套方案生成、天气与预算计算。配置 OpenAI 兼容模型后，可增强自然语言理解、文案解读与自由对话。</p>
              </>
            )}
            <Link to="/models" className="btn btn-soft btn-sm mt-12">前往模型管理 <MapPin size={14} /></Link>
          </section>

          <section className="section-card">
            <div className="section-title"><h3><ShieldCheck size={18} /> 透明与边界</h3></div>
            <p className="small muted" style={{ lineHeight: 1.75 }}>
              外部服务不伪造：AI 对话与生图必须由你填写自己的 API Key；天气、路线与检索使用真实公共或已配置服务，并标注是否估算。<br />
              票价、开放时间与预约规则可能变化，行程中会明确提示“以官方最新公告为准”。
            </p>
          </section>
        </aside>
      </div>
    </div>
  );
}

function ParsedItem({ k, v }: { k: string; v: string }) {
  return <div className="parsed-item"><div className="k">{k}</div><div className="v">{v}</div></div>;
}
