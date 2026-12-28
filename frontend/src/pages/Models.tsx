import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle, BadgeCheck, CheckCircle2, Cpu, Edit3, HardDrive, Image as ImageIcon, KeyRound, Loader2, Plus, RefreshCw,
  Route, ShieldCheck, Star, Trash2, Wifi, Zap,
} from "lucide-react";
import { Modal } from "../components/Modal";
import { del, get, post, put } from "../lib/api";
import { MODEL_PRESETS, PLANNER_FUNCTION_LABELS } from "../lib/constants";
import { dateTime, errorMessage } from "../lib/format";
import type { LocalAIStatus, ModelConfig } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";

interface ModelsResponse {
  models: ModelConfig[];
  routes: Record<string, number | null>;
  functions: { key: string; label: string }[];
  model_types: { key: string; label: string }[];
}

const CHAT_TYPES = ["chat", "reasoning", "multimodal"];
const CHAT_FUNCTIONS = ["requirement_parsing", "deep_reasoning", "guide_generation", "summarization", "assistant"];
const TYPE_LABEL: Record<string, string> = { chat: "通用对话", reasoning: "深度推理", multimodal: "多模态对话", image: "图片生成", video: "视频生成（预留）", embedding: "向量嵌入（预留）" };
const TYPE_BADGE: Record<string, string> = { chat: "badge-teal", reasoning: "badge-purple", multimodal: "badge-blue", image: "badge-amber", video: "badge-gray", embedding: "badge-gray" };

function functionsForType(type: string): string[] {
  if (type === "image") return ["image_generation"];
  if (type === "video") return ["video_generation"];
  if (type === "embedding") return ["embedding"];
  return CHAT_FUNCTIONS;
}
function isCompatible(type: string, fn: string): boolean {
  if (fn === "image_generation") return type === "image";
  if (fn === "video_generation") return type === "video";
  if (fn === "embedding") return type === "embedding";
  return CHAT_TYPES.includes(type);
}

const EMPTY_FORM = {
  name: "", provider: "custom", base_url: "", api_key: "", model_id: "", model_type: "chat", functions: ["requirement_parsing", "summarization", "guide_generation", "assistant"] as string[],
  priority: "100", temperature: "0.3", max_tokens: "2048", timeout_sec: "90", image_size: "", enabled: true,
};

export function Models() {
  const { user } = useAuth();
  const { toast } = useToast();
  const isAdmin = user?.role === "admin";
  const [data, setData] = useState<ModelsResponse | null>(null);
  const [localAi, setLocalAi] = useState<LocalAIStatus | null>(null);
  const [refreshingLocal, setRefreshingLocal] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ModelConfig | null>(null);
  const [form, setForm] = useState({ ...EMPTY_FORM });
  const [presetKey, setPresetKey] = useState("custom");
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState("");
  const [testResults, setTestResults] = useState<Record<number, { kind: string; ok: boolean; message: string; reply?: string; latency_ms?: number; http_status?: number | null }>>({});
  const [routeBusy, setRouteBusy] = useState("");

  const load = useCallback(async () => {
    try {
      const [res, local] = await Promise.all([
        get<ModelsResponse>("/api/models"),
        get<LocalAIStatus>("/api/local-ai/status").catch(() => null),
      ]);
      setData(res);
      setLocalAi(local);
      setError("");
    } catch (err: any) { setError(errorMessage(err)); } finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const refreshLocalAi = async () => {
    setRefreshingLocal(true);
    try {
      const local = await post<LocalAIStatus>("/api/local-ai/refresh", {});
      setLocalAi(local);
      const res = await get<ModelsResponse>("/api/models");
      setData(res);
      toast(local.available ? `本地 AI 网关在线，已接入 ${local.capabilities.filter((c) => c.registered_model_id).length} 个内置模型` : "未检测到本地 AI 网关，请先启动本机本地模型服务", local.available ? "success" : "info");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setRefreshingLocal(false); }
  };

  const openCreate = () => {
    setEditing(null);
    setForm({ ...EMPTY_FORM });
    setPresetKey("custom");
    setModalOpen(true);
  };

  const openEdit = (m: ModelConfig) => {
    setEditing(m);
    const params = m.params || {};
    setPresetKey("custom");
    setForm({
      name: m.name, provider: m.provider, base_url: m.base_url, api_key: "", model_id: m.model_id, model_type: m.model_type,
      functions: m.functions || [], priority: String(m.priority ?? 100),
      temperature: params.temperature != null ? String(params.temperature) : "", max_tokens: params.max_tokens != null ? String(params.max_tokens) : "",
      timeout_sec: params.timeout_sec != null ? String(params.timeout_sec) : "", image_size: params.image_size || "", enabled: m.enabled,
    });
    setModalOpen(true);
  };

  const applyPreset = (key: string) => {
    const preset = MODEL_PRESETS.find((p) => p.key === key);
    setPresetKey(key);
    if (!preset) return;
    setForm((f) => ({
      ...f, name: editing ? f.name : preset.name, provider: preset.provider, base_url: preset.base_url,
      model_type: preset.types[0], functions: preset.functions.filter((fn) => functionsForType(preset.types[0]).includes(fn)),
    }));
  };

  const changeType = (type: string) => {
    setForm((f) => {
      const allowed = functionsForType(type);
      let fns = f.functions.filter((x) => allowed.includes(x));
      if (fns.length === 0) fns = [allowed[0]];
      return { ...f, model_type: type, functions: fns };
    });
  };

  const toggleFunction = (fn: string) => {
    setForm((f) => ({ ...f, functions: f.functions.includes(fn) ? f.functions.filter((x) => x !== fn) : [...f.functions, fn] }));
  };

  const save = async () => {
    if (!form.name.trim() || !form.base_url.trim() || !form.model_id.trim()) { toast("请填写供应商名称、接口地址和模型 ID", "info"); return; }
    if (!editing && !form.api_key.trim()) { toast("首次添加请填写 API Key（部分自建网关可留空，但需确认其允许无鉴权调用）", "info"); }
    const params: Record<string, any> = {};
    const numField = (v: string) => { if (v === "") return undefined; const n = Number(v); return Number.isFinite(n) ? n : undefined; };
    const temp = numField(form.temperature); if (temp !== undefined) params.temperature = temp;
    const mt = numField(form.max_tokens); if (mt !== undefined) params.max_tokens = Math.round(mt);
    const to = numField(form.timeout_sec); if (to !== undefined) params.timeout_sec = to;
    if (form.image_size.trim()) params.image_size = form.image_size.trim();
    const payload: any = {
      name: form.name.trim(), provider: form.provider, base_url: form.base_url.trim(), model_id: form.model_id.trim(),
      model_type: form.model_type, functions: presetKey === "custom" || editing ? form.functions : MODEL_PRESETS.find((p) => p.key === presetKey)?.functions || form.functions,
      priority: Number(form.priority) || 100, params, enabled: form.enabled,
    };
    payload.functions = payload.functions.filter((fn: string) => functionsForType(form.model_type).includes(fn));
    if (form.api_key.trim()) payload.api_key = form.api_key.trim();
    setSaving(true);
    try {
      if (editing) await put(`/api/models/${editing.id}`, payload);
      else await post("/api/models", payload);
      setModalOpen(false);
      await load();
      toast(editing ? "模型配置已更新" : "模型已添加，可点击“测试连接 / 调用测试”验证", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setSaving(false); }
  };

  const toggleEnabled = async (m: ModelConfig) => {
    if (!isAdmin) return;
    setBusy(`toggle-${m.id}`);
    try {
      await put(`/api/models/${m.id}`, { enabled: !m.enabled });
      await load();
      toast(m.enabled ? `已停用「${m.name}」` : `已启用「${m.name}」`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const setDefault = async (m: ModelConfig) => {
    setBusy(`default-${m.id}`);
    try {
      await post(`/api/models/${m.id}/default`, {});
      await load();
      toast(`已将「${m.name}」设为默认对话模型`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const testModel = async (m: ModelConfig, kind: "connection" | "call") => {
    setBusy(`${kind}-${m.id}`);
    try {
      const res = await post<any>(`/api/models/${m.id}/${kind === "connection" ? "test-connection" : "test-call"}`, {});
      setTestResults((prev) => ({ ...prev, [m.id]: { kind, ...res } }));
      toast(res.ok ? (kind === "connection" ? "接口连接成功" : "模型调用成功") : `测试未通过：${res.message}`, res.ok ? "success" : "error");
      await load();
    } catch (err: any) {
      toast(errorMessage(err), "error");
    } finally { setBusy(""); }
  };

  const removeModel = async (m: ModelConfig) => {
    if (!window.confirm(`确认删除模型配置「${m.name}」？对应的功能路由会变为自动选择。`)) return;
    setBusy(`del-${m.id}`);
    try {
      await del(`/api/models/${m.id}`);
      await load();
      toast("模型配置已删除", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const updateRoute = async (fn: string, value: string) => {
    if (!data) return;
    const nextRoutes = { ...data.routes, [fn]: value ? Number(value) : null };
    setRouteBusy(fn);
    try {
      const res = await put<{ routes: Record<string, number | null> }>("/api/models/routes", { routes: nextRoutes });
      setData({ ...data, routes: res.routes });
      toast(`「${PLANNER_FUNCTION_LABELS[fn] || fn}」路由已更新`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setRouteBusy(""); }
  };

  const models = data?.models || [];
  const allowedFunctions = useMemo(() => functionsForType(form.model_type), [form.model_type]);

  if (loading) return <div className="section-card empty-state"><div className="loader-ring" style={{ margin: "0 auto 12px" }} /><p>正在加载模型配置…</p></div>;

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>模型管理</h1>
          <p>接入任意 OpenAI 兼容模型（对话 / 推理 / 图片），为不同功能分配模型；支持连接测试、调用测试、启用停用、默认模型与失败回退。</p>
        </div>
        {isAdmin && <div className="page-actions"><button type="button" className="btn btn-primary" onClick={openCreate}><Plus size={16} /> 添加模型供应商</button></div>}
      </div>

      <div className="alert alert-info models-note">
        <div className="alert-title"><ShieldCheck size={15} style={{ verticalAlign: "-2px" }} /> 安全与真实性说明</div>
        <div className="row wrap gap-12 small">
          <span><KeyRound size={13} style={{ verticalAlign: "-2px" }} /> API Key 使用 Fernet 加密保存在本地数据库，列表仅返回掩码，不会回传明文。</span>
          <span><ShieldCheck size={13} style={{ verticalAlign: "-2px" }} /> 自定义云端模型的接口地址必须是公网 http/https，<code>localhost</code>、内网与保留地址会被拒绝；内置本地模型仅通过固定回环网关调用，不接受用户填写地址。</span>
          <span><BadgeCheck size={13} style={{ verticalAlign: "-2px" }} /> 所有测试均为真实请求；没有 Key 时不会伪造“已接通”。</span>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {!isAdmin && <div className="alert alert-warn"><AlertCircle size={14} style={{ verticalAlign: "-2px" }} /> 只有管理员可以新增、修改或测试模型；你当前是成员账号，只能查看配置。</div>}

      <section className="section-card mb-20 local-ai-panel">
        <div className="section-title">
          <h3><HardDrive size={18} /> 内置本地模型（本机 AI 网关）</h3>
          <div className="row gap-8 wrap">
            <span className={`badge ${localAi?.available ? "badge-green" : "badge-amber"}`}>
              {localAi?.available ? <CheckCircle2 size={12} /> : <AlertCircle size={12} />} {localAi?.available ? "网关在线" : "网关离线"}
            </span>
            {isAdmin && (
              <button type="button" className="btn btn-sm btn-soft" onClick={refreshLocalAi} disabled={refreshingLocal}>
                {refreshingLocal ? <Loader2 size={13} className="spin" /> : <RefreshCw size={13} />} 重新检测
              </button>
            )}
          </div>
        </div>
        <p className="small muted" style={{ marginBottom: 10 }}>
          自动检测本机固定网关 <code>{localAi?.gateway_label || "http://127.0.0.1:11436/v1"}</code>（由本机本地 AI 服务提供，模型权重保存在本机，不随安装包分发、不需要 API Key）。
          在线时自动注册下方可调用的内置模型；**自动选择与默认模型优先使用你配置的模型，内置本地模型作为兜底（显式路由到本地模型时除外）**；离线时保留配置并在调用失败时给出明确提示，规划/哈希检索仍可回退使用。
        </p>
        <div className="alert alert-info small" style={{ marginBottom: 12 }}>
          {localAi?.hint || "正在检测本地 AI 网关…"}
          {!localAi?.available && localAi?.error ? <span className="muted">（{localAi.error}）</span> : null}
        </div>
        <div className="local-cap-grid">
          {(localAi?.capabilities || []).map((cap) => (
            <div key={cap.model_id} className={`local-cap-item ${cap.present_in_gateway ? "" : "offline"}`}>
              <div className="row-between gap-6">
                <strong>{cap.label}</strong>
                <span className={`badge ${cap.registered_model_id ? (cap.enabled ? "badge-teal" : "badge-gray") : cap.present_in_gateway ? "badge-blue" : "badge-gray"}`}>
                  {cap.registered_model_id ? (cap.enabled ? "已接入 · 已启用" : "已接入 · 已停用") : cap.present_in_gateway ? "服务内置调用" : "网关未提供"}
                </span>
              </div>
              <div className="tiny muted" style={{ marginTop: 3 }}><code>{cap.model_id}</code> · {cap.present_in_gateway ? "网关已装载" : "网关未提供"}</div>
              <div className="small" style={{ marginTop: 5, color: "var(--text-2)" }}>{cap.usage}</div>
            </div>
          ))}
        </div>
        <p className="tiny muted" style={{ marginTop: 10, marginBottom: 0 }}>
          说明：本地模型网关由本机本地 AI 服务（监听 127.0.0.1:11436）提供。若显示离线，请先启动本机本地模型服务后点击“重新检测”。
          实测 4.9GB 模型权重保留在原始目录，不复制进安装包（否则安装包将从约 166MB 增至 5GB 以上）。
        </p>
      </section>

      <section className="section-card mb-20">
        <div className="section-title">
          <h3><Route size={18} /> 功能路由分配</h3>
          <span className="sub">不指定时自动选择：已配置模型优先于内置本地模型；同组内：已启用且勾选该功能的模型 → 默认对话模型 → 其他已启用对话模型（失败时依次回退）；显式指定（含本地模型）最优先</span>
        </div>
        <div className="route-grid">
          {(data?.functions || []).map((f) => {
            const options = models.filter((m) => m.enabled && isCompatible(m.model_type, f.key));
            const value = data?.routes?.[f.key] || "";
            const routed = models.find((m) => m.id === Number(value));
            return (
              <div key={f.key} className="route-item">
                <label>{f.label} {routeBusy === f.key && <Loader2 size={12} className="spin" />}</label>
                <select value={value} onChange={(e) => updateRoute(f.key, e.target.value)} disabled={!isAdmin || routeBusy === f.key} aria-label={`${f.label} 使用模型`}>
                  <option value="">自动选择（推荐）</option>
                  {options.map((m) => <option key={m.id} value={m.id}>{m.name} · {m.model_id}</option>)}
                </select>
                <span className="tiny muted">{options.length === 0 ? "暂无可用模型（需启用并具备对应类型）" : routed ? `当前指定：${routed.name}` : "当前按自动回退链选择"}</span>
              </div>
            );
          })}
        </div>
      </section>

      <div className="row-between mb-12 wrap gap-8">
        <h3 style={{ fontSize: 16.5 }}><Cpu size={18} style={{ verticalAlign: "-3px" }} /> 已配置模型（{models.length}）</h3>
        <button type="button" className="btn btn-sm btn-ghost" onClick={load}><RefreshCw size={14} /> 刷新</button>
      </div>

      {models.length === 0 ? (
        <div className="section-card empty-state">
          <div className="empty-icon"><Cpu size={24} /></div>
          <h4>还没有配置任何模型</h4>
          <p>未配置时，三套方案生成、行程编辑、预算、地图、导出等功能仍然可用（规则引擎）；配置后可解锁大模型需求解析、方案解读、自由对话与 AI 生图。</p>
          {isAdmin && <button type="button" className="btn btn-primary mt-12" onClick={openCreate}><Plus size={15} /> 添加第一个模型</button>}
        </div>
      ) : (
        <div className="model-grid">
          {models.map((m) => {
            const tr = testResults[m.id];
            const compatibleAny = data?.functions?.some((f) => isCompatible(m.model_type, f.key)) ?? false;
            const isLocal = m.provider === "local-ai";
            const bindingText = (m.functions || []).length
              ? (m.functions || []).map((f) => PLANNER_FUNCTION_LABELS[f] || f).join("、")
              : isLocal && m.model_id === "qwen3-vl-2b"
                ? "视觉理解专用（图片/视频，AI 图片工坊）+ 同类型对话回退"
                : "未勾选（仅作为同类型回退模型）";
            return (
              <article key={m.id} className={`model-card ${m.enabled ? "" : "disabled"} ${isLocal ? "model-card-local" : ""}`}>
                <div className="model-head">
                  <div>
                    <div className="model-name">
                      {m.name}
                      {isLocal && <span className="badge badge-teal"><HardDrive size={11} /> 本地内置</span>}
                      {m.is_default && <span className="badge badge-amber"><Star size={11} fill="currentColor" /> 默认</span>}
                      <span className={`badge ${TYPE_BADGE[m.model_type] || "badge-gray"}`}>{TYPE_LABEL[m.model_type] || m.model_type}</span>
                    </div>
                    <div className="model-url">{isLocal ? "本机 AI 网关 127.0.0.1:11436（内置，系统自动管理）" : m.base_url}</div>
                  </div>
                  <label className="switch" title={m.enabled ? "已启用" : "已停用"}>
                    <input type="checkbox" checked={m.enabled} onChange={() => toggleEnabled(m)} disabled={!isAdmin || busy === `toggle-${m.id}`} aria-label={`启用或停用 ${m.name}`} />
                    <span className="switch-slider" />
                  </label>
                </div>
                <div className="model-kv">
                  <div><b>模型 ID</b>{m.model_id}</div>
                  <div><b>API Key</b>{isLocal ? "无需 Key（仅通过固定回环网关调用）" : m.has_api_key ? `${m.api_key_masked}（已加密保存）` : "未填写 / 无鉴权"}</div>
                  <div><b>优先级</b>{m.priority}（数字越小越先尝试）</div>
                  <div><b>绑定功能</b>{bindingText}</div>
                  <div><b>调用参数</b>{Object.keys(m.params || {}).length ? Object.entries(m.params || {}).map(([k, v]) => `${k}=${v}`).join("，") : "使用接口默认值"}</div>
                  <div><b>上次测试</b>{m.last_test_at ? <>{m.last_test_status === "ok" ? <span style={{ color: "var(--ok)", fontWeight: 700 }}>通过</span> : <span style={{ color: "var(--danger)", fontWeight: 700 }}>失败</span>} · {dateTime(m.last_test_at)}{m.last_test_message ? ` · ${m.last_test_message}` : ""}</> : "尚未测试"}</div>
                </div>
                {tr && (
                  <div className={`test-result ${tr.ok ? "alert-ok" : "alert-error"} alert`} style={{ marginBottom: 0 }}>
                    <strong>{tr.kind === "connection" ? "连接测试" : "调用测试"}：{tr.ok ? "成功" : "失败"}</strong>{tr.latency_ms != null ? `（${tr.latency_ms} ms）` : ""}
                    <div>{tr.ok && tr.kind === "call" && tr.reply ? `模型回复：${tr.reply}` : tr.message}</div>
                  </div>
                )}
                <div className="model-actions">
                  <button type="button" className="btn btn-sm" onClick={() => testModel(m, "connection")} disabled={!isAdmin || Boolean(busy)} title="GET /models 验证地址、网络与鉴权">
                    {busy === `connection-${m.id}` ? <Loader2 size={13} className="spin" /> : <Wifi size={13} />} 测试连接
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => testModel(m, "call")} disabled={!isAdmin || Boolean(busy) || !CHAT_TYPES.includes(m.model_type)} title="发起一次最小对话调用">
                    {busy === `call-${m.id}` ? <Loader2 size={13} className="spin" /> : <Zap size={13} />} 调用测试
                  </button>
                  {CHAT_TYPES.includes(m.model_type) && (() => {
                    const configuredChatExists = models.some((x) => x.provider !== "local-ai" && x.enabled && CHAT_TYPES.includes(x.model_type));
                    const localBlocked = isLocal && configuredChatExists && !m.is_default;
                    return (
                      <button type="button" className="btn btn-sm" onClick={() => setDefault(m)} disabled={!isAdmin || m.is_default || busy === `default-${m.id}` || localBlocked} title={localBlocked ? "已配置的对话模型优先作为默认；如需使用本地模型，请在“功能路由分配”中显式指定，或停用已配置模型" : undefined}>
                        <Star size={13} /> {m.is_default ? "当前默认" : localBlocked ? "已配置模型优先" : "设为默认"}
                      </button>
                    );
                  })()}
                  {isAdmin && !isLocal && <button type="button" className="btn btn-sm btn-ghost" onClick={() => openEdit(m)}><Edit3 size={13} /> 编辑</button>}
                  {isAdmin && !isLocal && <button type="button" className="btn btn-sm btn-ghost" onClick={() => removeModel(m)} disabled={busy === `del-${m.id}`} aria-label="删除模型"><Trash2 size={13} /></button>}
                </div>
                {isLocal && <div className="tiny muted">内置本地模型：无需配置地址/Key；未显式路由时，已配置模型优先于内置本地模型，本地模型作为兜底；可停用、测试或在“功能路由分配”中显式指定；系统不会覆盖你的启用/停用状态。</div>}
                {!compatibleAny && !isLocal && <div className="tiny muted">该类型为预留能力（如视频/嵌入），当前版本不会在主流程中调用。</div>}
              </article>
            );
          })}
        </div>
      )}

      <Modal open={modalOpen} title={editing ? `编辑模型 · ${editing.name}` : "添加模型供应商"} subtitle="兼容 OpenAI Chat Completions / Images API 的服务均可接入" onClose={() => setModalOpen(false)} size="lg" busy={saving}
        footer={<><button type="button" className="btn" onClick={() => setModalOpen(false)} disabled={saving}>取消</button><button type="button" className="btn btn-primary" onClick={save} disabled={saving}>{saving ? <Loader2 size={14} className="spin" /> : <CheckCircle2 size={14} />} 保存模型配置</button></>}>
        {!editing && (
          <div className="field">
            <span>选择供应商预设（仅自动填入接口地址与推荐功能，模型 ID 以供应商文档为准）</span>
            <div className="preset-grid">
              {MODEL_PRESETS.map((p) => <button key={p.key} type="button" className={`preset-btn ${presetKey === p.key ? "active" : ""}`} onClick={() => applyPreset(p.key)}>{p.name}</button>)}
            </div>
          </div>
        )}
        <div className="form-grid">
          <label className="field"><span>供应商名称（自定义备注）</span><input value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} placeholder="如 DeepSeek 主账号" maxLength={60} /></label>
          <label className="field"><span>供应商类型标识</span><input value={form.provider} onChange={(e) => setForm((f) => ({ ...f, provider: e.target.value }))} placeholder="deepseek / volcengine / dashscope / zhipu / openai / custom" maxLength={40} /></label>
        </div>
        <label className="field"><span>API 接口地址（Base URL）</span><input value={form.base_url} onChange={(e) => setForm((f) => ({ ...f, base_url: e.target.value }))} placeholder="例如 https://api.deepseek.com/v1" /><span className="hint">系统会在其后拼接 /chat/completions、/models 或 /images/generations；仅允许公网 http/https 地址。</span></label>
        <div className="form-grid">
          <label className="field"><span>API Key {editing ? "（留空表示保持不变）" : ""}</span><input type="password" value={form.api_key} onChange={(e) => setForm((f) => ({ ...f, api_key: e.target.value }))} placeholder={editing ? (editing.has_api_key ? `已保存 ${editing.api_key_masked}，留空不修改` : "未设置，填写以添加") : "粘贴你的 API Key"} autoComplete="new-password" /></label>
          <label className="field"><span>模型 ID</span><input value={form.model_id} onChange={(e) => setForm((f) => ({ ...f, model_id: e.target.value }))} placeholder={MODEL_PRESETS.find((p) => p.key === presetKey)?.model_hint || "以供应商文档为准"} /></label>
        </div>
        <div className="form-grid">
          <label className="field"><span>模型类型</span>
            <select value={form.model_type} onChange={(e) => changeType(e.target.value)} disabled={Boolean(editing && models.some((m) => m.id === editing.id && m.is_default))}>
              {Object.entries(TYPE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
            {editing && editing.is_default && <span className="hint">默认对话模型不可改为非对话类型；如需更改请先设置其他默认模型。</span>}
          </label>
          <label className="field"><span>优先级（越小越先尝试）</span><input type="number" min={1} max={999} value={form.priority} onChange={(e) => setForm((f) => ({ ...f, priority: e.target.value }))} /></label>
        </div>
        <div className="field">
          <span>用于哪些功能（路由未指定时优先选择勾选该功能的模型）</span>
          <div className="check-chips">
            {allowedFunctions.map((fn) => <button key={fn} type="button" className={`chip chip-button ${form.functions.includes(fn) ? "chip-active" : ""}`} onClick={() => toggleFunction(fn)}>{PLANNER_FUNCTION_LABELS[fn] || fn}</button>)}
          </div>
          <span className="hint">{form.model_type === "image" ? "图片模型请确认支持 OpenAI 兼容的 /images/generations（返回 url 或 b64_json）。" : form.model_type === "video" || form.model_type === "embedding" ? "预留类型：当前版本仅保存配置，不会在主流程调用。" : "对话类模型可同时勾选多个功能；未勾选时仍会作为同类型的自动回退模型参与尝试。"}</span>
        </div>
        <div className="form-grid-3">
          <label className="field"><span>temperature</span><input type="number" step="0.1" min={0} max={2} value={form.temperature} onChange={(e) => setForm((f) => ({ ...f, temperature: e.target.value }))} placeholder="0.3" /></label>
          <label className="field"><span>max_tokens</span><input type="number" min={1} value={form.max_tokens} onChange={(e) => setForm((f) => ({ ...f, max_tokens: e.target.value }))} placeholder="2048" /></label>
          <label className="field"><span>超时时间（秒）</span><input type="number" min={5} max={300} value={form.timeout_sec} onChange={(e) => setForm((f) => ({ ...f, timeout_sec: e.target.value }))} placeholder="90" /></label>
        </div>
        {form.model_type === "image" && <label className="field"><span>图片尺寸（可选）</span><input value={form.image_size} onChange={(e) => setForm((f) => ({ ...f, image_size: e.target.value }))} placeholder="如 1024x1024（留空按画幅自动映射）" /></label>}
        <label className="checkbox-row"><input type="checkbox" checked={form.enabled} onChange={(e) => setForm((f) => ({ ...f, enabled: e.target.checked }))} /> 保存后立即启用该模型</label>
      </Modal>
    </div>
  );
}
