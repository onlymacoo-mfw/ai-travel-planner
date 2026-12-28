import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  BookMarked, BrainCircuit, Edit3, FileUp, Image as ImageIcon, Loader2, Plus, Save, Search, Sparkles, Star, Trash2, Upload,
} from "lucide-react";
import { Modal } from "../components/Modal";
import { api, del, get, post, put } from "../lib/api";
import { errorMessage, TYPE_LABELS } from "../lib/format";
import type { LocalAIStatus, Trip } from "../lib/types";
import { useToast } from "../context/ToastContext";

interface KBItem {
  id: number; type: string; title: string; content: string; destination: string; tags: string[]; rating: number | null;
  metadata: Record<string, any>; image_path?: string | null; score?: number; created_at?: string; updated_at?: string;
}

const TYPES = ["city", "poi", "restaurant", "note", "photo", "trip"];
const EMPTY_ITEM = { type: "note", title: "", content: "", destination: "", tags: "", rating: "", image_path: "" };

export function Knowledge() {
  const { toast } = useToast();
  const [items, setItems] = useState<KBItem[]>([]);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [retrievalInfo, setRetrievalInfo] = useState<any>({ retrieval: "" });
  const [deepSearch, setDeepSearch] = useState(false);
  const [deepAvailable, setDeepAvailable] = useState(false);
  const [loading, setLoading] = useState(true);
  const [stats, setStats] = useState<{ total: number; cities: string[]; by_type: Record<string, number> }>({ total: 0, cities: [], by_type: {} });
  const [prefs, setPrefs] = useState<any>({ likes: [], dislikes: [], pace: "moderate", dietary: "", notes: "" });
  const [prefForm, setPrefForm] = useState({ likes: "", dislikes: "", pace: "moderate", dietary: "", notes: "" });
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<KBItem | null>(null);
  const [form, setForm] = useState({ ...EMPTY_ITEM });
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [trips, setTrips] = useState<Trip[]>([]);
  const [importTripId, setImportTripId] = useState("");
  const [importBusy, setImportBusy] = useState(false);
  const timerRef = useRef<number | null>(null);

  const loadItems = useCallback(async (queryText: string, type: string, deep: boolean) => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (type) params.set("type", type);
      if (queryText.trim()) {
        params.set("q", queryText.trim());
        if (deep) params.set("deep", "true");
      }
      const res = await get<any>(`/api/knowledge${params.toString() ? `?${params.toString()}` : ""}`);
      setItems(res.items || []);
      setTotal(res.total || 0);
      setRetrievalInfo(res || {});
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setLoading(false); }
  }, [toast]);

  const loadMeta = useCallback(async () => {
    try {
      const [s, p] = await Promise.all([get<any>("/api/knowledge/stats"), get<{ preferences: any }>("/api/knowledge/preferences")]);
      setStats(s);
      setPrefs(p.preferences);
      setPrefForm({
        likes: (p.preferences.likes || []).join("、"), dislikes: (p.preferences.dislikes || []).join("、"),
        pace: p.preferences.pace || "moderate", dietary: p.preferences.dietary || "", notes: p.preferences.notes || "",
      });
    } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    loadMeta();
    get<LocalAIStatus>("/api/local-ai/status").then((st) => setDeepAvailable(Boolean(st.available))).catch(() => setDeepAvailable(false));
  }, [loadMeta]);

  useEffect(() => {
    if (timerRef.current) window.clearTimeout(timerRef.current);
    // Deep search calls local BGE embedding + reranker (slow first load), so debounce longer.
    timerRef.current = window.setTimeout(() => { setQuery(q); }, deepSearch ? 900 : 320);
    return () => { if (timerRef.current) window.clearTimeout(timerRef.current); };
  }, [q, deepSearch]);

  useEffect(() => { loadItems(query, typeFilter, deepSearch); }, [query, typeFilter, deepSearch, loadItems]);

  const openCreate = () => {
    setEditing(null);
    setForm({ ...EMPTY_ITEM });
    setModalOpen(true);
  };

  const openEdit = (item: KBItem) => {
    setEditing(item);
    setForm({
      type: item.type, title: item.title, content: item.content, destination: item.destination,
      tags: (item.tags || []).join("、"), rating: item.rating != null ? String(item.rating) : "", image_path: item.image_path || "",
    });
    setModalOpen(true);
  };

  const uploadPhoto = async (file: File) => {
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await api<{ image_path: string }>("/api/knowledge/upload-photo", { method: "POST", formData: fd });
      setForm((f) => ({ ...f, image_path: res.image_path }));
      toast("照片已上传", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setUploading(false); }
  };

  const saveItem = async () => {
    if (!form.title.trim()) { toast("请填写标题", "info"); return; }
    setSaving(true);
    try {
      const payload: any = {
        type: form.type, title: form.title.trim(), content: form.content.trim(), destination: form.destination.trim(),
        tags: form.tags, rating: form.rating === "" ? null : Number(form.rating), image_path: form.image_path || null,
      };
      if (editing) await put(`/api/knowledge/${editing.id}`, payload);
      else await post("/api/knowledge", payload);
      setModalOpen(false);
      await Promise.all([loadItems(query, typeFilter, deepSearch), loadMeta()]);
      toast(editing ? "知识条目已更新" : "已添加到个人旅行知识库", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setSaving(false); }
  };

  const removeItem = async (item: KBItem) => {
    if (!window.confirm(`确认删除「${item.title}」？`)) return;
    try {
      await del(`/api/knowledge/${item.id}`);
      await Promise.all([loadItems(query, typeFilter, deepSearch), loadMeta()]);
      toast("已删除", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); }
  };

  const savePrefs = async () => {
    setSavingPrefs(true);
    try {
      const res = await put<{ preferences: any }>("/api/knowledge/preferences", prefForm);
      setPrefs(res.preferences);
      toast("个人偏好已保存，下次规划会自动参考", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setSavingPrefs(false); }
  };

  const openImport = async () => {
    setImportOpen(true);
    try {
      const res = await get<{ trips: Trip[] }>("/api/trips");
      setTrips(res.trips || []);
      setImportTripId(res.trips?.[0] ? String(res.trips[0].id) : "");
    } catch (err: any) { toast(errorMessage(err), "error"); }
  };

  const doImport = async () => {
    if (!importTripId) { toast("请选择要导入的行程", "info"); return; }
    setImportBusy(true);
    try {
      const res = await post<any>(`/api/knowledge/import-trip/${importTripId}`, {});
      setImportOpen(false);
      await Promise.all([loadItems(query, typeFilter, deepSearch), loadMeta()]);
      toast(`已导入：${res.item?.title || "行程记录"}`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setImportBusy(false); }
  };

  const scoreOf = (item: KBItem) => (typeof item.score === "number" ? `相关度 ${(item.score * 100).toFixed(0)}%` : "");

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>个人旅行知识库</h1>
          <p>保存去过的城市、景点、喜欢的餐馆、旅行照片与笔记；使用本地向量检索，并在后续规划时自动参考你的偏好。</p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn" onClick={openImport}><FileUp size={15} /> 从历史行程导入</button>
          <button type="button" className="btn btn-primary" onClick={openCreate}><Plus size={16} /> 新增记录</button>
        </div>
      </div>

      <div className="row wrap gap-8 mb-16">
        <span className="chip chip-teal"><BookMarked size={13} /> 共 {stats.total} 条记录</span>
        <span className="chip">覆盖城市 {stats.cities.length} 个</span>
        {TYPES.map((t) => stats.by_type[t] ? <span key={t} className="chip">{TYPE_LABELS[t]} {stats.by_type[t]}</span> : null)}
      </div>

      <div className="kb-layout">
        <div>
          <div className="filter-bar">
            <div className="search-box">
              <Search size={16} />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="向量检索：如“本地人爱去的早餐”“海边安静的酒店”" aria-label="检索知识库" />
            </div>
            <div className="filter-chips">
              <button type="button" className={`chip chip-button ${typeFilter === "" ? "chip-active" : ""}`} onClick={() => setTypeFilter("")}>全部</button>
              {TYPES.map((t) => <button key={t} type="button" className={`chip chip-button ${typeFilter === t ? "chip-active" : ""}`} onClick={() => setTypeFilter(t)}>{TYPE_LABELS[t]}</button>)}
            </div>
            <button
              type="button"
              className={`chip chip-button ${deepSearch ? "chip-active" : ""}`}
              onClick={() => { if (deepAvailable) setDeepSearch((v) => !v); else toast("本地 AI 网关离线：请先启动本地模型服务，再到模型管理重新检测", "info"); }}
              title={deepAvailable ? "使用内置本地 BGE 向量 + BGE 重排（较慢）" : "需要本地 AI 网关在线"}
              style={deepAvailable ? undefined : { opacity: .55 }}
            >
              <BrainCircuit size={13} /> 本地 BGE 深度检索{deepSearch ? " · 已开启" : ""}
            </button>
          </div>
          {deepSearch && (
            <p className="tiny muted mb-12"><BrainCircuit size={12} style={{ verticalAlign: "-1px" }} /> 本地 BGE 深度检索已开启：调用 512 维中文嵌入 + BGE 重排模型（模型文件在本机，无需 Key），每次新查询约需 15-45 秒，请耐心等待；离线时自动回退哈希向量。</p>
          )}
          {!deepSearch && retrievalInfo.query && retrievalInfo.retrieval === "local_hash_vector_cosine" && (
            <p className="tiny muted mb-12"><Sparkles size={12} style={{ verticalAlign: "-1px" }} /> 使用本地快速向量（字符 n-gram 哈希 + 余弦相似度，显示 {total} 条）；开启“本地 BGE 深度检索”可调用内置 BGE 模型获得更准确的语义排序（较慢）。</p>
          )}
          {retrievalInfo.query && retrievalInfo.retrieval === "local_bge_embeddings_rerank" && (
            <p className="tiny muted mb-12"><BrainCircuit size={12} style={{ verticalAlign: "-1px" }} /> 已使用内置本地 BGE 中文向量（{retrievalInfo.dimension || 512} 维）+ BGE 重排模型排序，当前显示 {total} 条结果。</p>
          )}
          {retrievalInfo.query && retrievalInfo.retrieval === "local_bge_embeddings" && (
            <p className="tiny muted mb-12"><BrainCircuit size={12} style={{ verticalAlign: "-1px" }} /> 已使用内置本地 BGE 中文向量（{retrievalInfo.dimension || 512} 维）排序（重排模型本次不可用，已降级为向量排序）。</p>
          )}
          {retrievalInfo.query && retrievalInfo.local_ai_fallback && (
            <p className="tiny muted mb-12"><Sparkles size={12} style={{ verticalAlign: "-1px" }} /> 本地 BGE 模型本次不可用，已自动回退到快速哈希向量检索。</p>
          )}

          {loading ? (
            <div className="empty-state"><div className="loader-ring" style={{ margin: "0 auto 12px" }} /><p>{deepSearch && query ? "正在调用本地 BGE 模型进行深度检索（15-45 秒）…" : "正在检索…"}</p></div>
          ) : items.length === 0 ? (
            <div className="section-card empty-state">
              <div className="empty-icon"><BookMarked size={24} /></div>
              <h4>{query || typeFilter ? "没有找到相关记录" : "知识库还是空的"}</h4>
              <p>{query ? "换一个关键词，或减少筛选类型试试。" : "记录去过的城市、餐馆和踩雷/惊喜体验；也可以直接从历史行程导入。"}</p>
              {!query && <button type="button" className="btn btn-primary mt-12" onClick={openCreate}><Plus size={15} /> 添加第一条记录</button>}
            </div>
          ) : (
            <div className="kb-grid">
              {items.map((item) => (
                <article key={item.id} className="kb-card">
                  {item.image_path && <img src={item.image_path} alt={item.title} loading="lazy" />}
                  <div className="row-between">
                    <span className="badge badge-teal">{TYPE_LABELS[item.type] || item.type}</span>
                    <div className="row gap-6">
                      {item.rating != null && <span className="row gap-4 small" style={{ color: "var(--warn)", fontWeight: 700 }}><Star size={13} fill="currentColor" /> {item.rating}</span>}
                      {scoreOf(item) && <span className="kb-score">{scoreOf(item)}</span>}
                    </div>
                  </div>
                  <div className="kb-title">{item.title}</div>
                  {item.destination && <div className="small muted">📍 {item.destination}</div>}
                  {item.content && <div className="kb-content clamp-3">{item.content}</div>}
                  {(item.tags || []).length > 0 && <div className="kb-meta">{(item.tags || []).slice(0, 6).map((t) => <span key={t} className="chip">{t}</span>)}</div>}
                  <div className="kb-actions">
                    <button type="button" className="icon-btn" onClick={() => openEdit(item)} title="编辑" aria-label="编辑"><Edit3 size={15} /></button>
                    <button type="button" className="icon-btn" onClick={() => removeItem(item)} title="删除" aria-label="删除"><Trash2 size={15} /></button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>

        <aside className="planner-side">
          <section className="section-card">
            <div className="section-title"><h3><Sparkles size={18} /> 个人旅行偏好</h3></div>
            <p className="small muted mb-12">保存后会在生成行程时用于评分（偏好加分、避开项降权），并在需求未明确说明时补充饮食等信息。</p>
            <label className="field"><span>喜欢（顿号或逗号分隔）</span><input value={prefForm.likes} onChange={(e) => setPrefForm((f) => ({ ...f, likes: e.target.value }))} placeholder="如 博物馆、本地小吃、自然风光" /></label>
            <label className="field"><span>不喜欢 / 想避开</span><input value={prefForm.dislikes} onChange={(e) => setPrefForm((f) => ({ ...f, dislikes: e.target.value }))} placeholder="如 商业化、爬山、网红店" /></label>
            <div className="form-grid">
              <label className="field"><span>偏好节奏</span>
                <select value={prefForm.pace} onChange={(e) => setPrefForm((f) => ({ ...f, pace: e.target.value }))}>
                  <option value="relaxed">轻松</option><option value="moderate">适中</option><option value="intense">紧凑</option>
                </select>
              </label>
              <label className="field"><span>饮食偏好</span><input value={prefForm.dietary} onChange={(e) => setPrefForm((f) => ({ ...f, dietary: e.target.value }))} placeholder="如 不吃辣、清真" /></label>
            </div>
            <label className="field"><span>补充说明</span><textarea rows={3} value={prefForm.notes} onChange={(e) => setPrefForm((f) => ({ ...f, notes: e.target.value }))} placeholder="例如：带老人出行时尽量少爬山，喜欢住在地铁站附近…" /></label>
            <button type="button" className="btn btn-primary btn-block" onClick={savePrefs} disabled={savingPrefs}>{savingPrefs ? <Loader2 size={15} className="spin" /> : <Save size={15} />} 保存偏好</button>
          </section>
          <section className="section-card">
            <div className="section-title"><h3><ImageIcon size={18} /> 旅行照片与记录</h3></div>
            <p className="small muted">每条记录都可以上传一张旅行照片（JPG/PNG/WEBP/GIF，≤8MB），照片保存在本地数据目录，随备份一起加密保存。</p>
            <button type="button" className="btn btn-soft btn-sm mt-12" onClick={() => { setEditing(null); setForm({ ...EMPTY_ITEM, type: "photo" }); setModalOpen(true); }}><Plus size={14} /> 添加照片记录</button>
          </section>
        </aside>
      </div>

      <Modal open={modalOpen} title={editing ? "编辑知识记录" : "新增知识记录"} subtitle="保存后会生成本地向量索引，供语义检索与个性化规划使用" onClose={() => setModalOpen(false)} size="md" busy={saving || uploading}
        footer={<><button type="button" className="btn" onClick={() => setModalOpen(false)} disabled={saving}>取消</button><button type="button" className="btn btn-primary" onClick={saveItem} disabled={saving || uploading}>{saving ? <Loader2 size={14} className="spin" /> : <Save size={14} />} 保存记录</button></>}>
        <div className="form-grid">
          <label className="field"><span>记录类型</span>
            <select value={form.type} onChange={(e) => setForm((f) => ({ ...f, type: e.target.value }))}>{TYPES.map((t) => <option key={t} value={t}>{TYPE_LABELS[t]}</option>)}</select>
          </label>
          <label className="field"><span>所在城市</span><input value={form.destination} onChange={(e) => setForm((f) => ({ ...f, destination: e.target.value }))} placeholder="如 杭州" /></label>
        </div>
        <label className="field"><span>标题</span><input value={form.title} onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))} placeholder="如 大马弄的本地早餐" maxLength={120} /></label>
        <label className="field"><span>内容 / 笔记 / 评价</span><textarea rows={4} value={form.content} onChange={(e) => setForm((f) => ({ ...f, content: e.target.value }))} placeholder="记录你的真实体验：好吃/踩雷、排队情况、适合什么时间、给未来自己的提醒…" maxLength={5000} /></label>
        <div className="form-grid">
          <label className="field"><span>标签（顿号或逗号分隔）</span><input value={form.tags} onChange={(e) => setForm((f) => ({ ...f, tags: e.target.value }))} placeholder="如 早餐、本地、性价比" /></label>
          <label className="field"><span>评分（0-5，可选）</span><input type="number" min={0} max={5} step={0.5} value={form.rating} onChange={(e) => setForm((f) => ({ ...f, rating: e.target.value }))} placeholder="4.5" /></label>
        </div>
        <div className="field">
          <span>旅行照片（可选）</span>
          <label className="upload-box">
            <input type="file" accept="image/jpeg,image/png,image/webp,image/gif" onChange={(e) => { const file = e.target.files?.[0]; if (file) uploadPhoto(file); e.currentTarget.value = ""; }} disabled={uploading} />
            {uploading ? <span className="loader-inline"><Loader2 size={15} className="spin" /> 正在上传并校验图片…</span> : <span className="row gap-6" style={{ justifyContent: "center", color: "var(--muted)", fontSize: 12.5 }}><Upload size={15} /> 点击选择图片（JPG / PNG / WEBP / GIF，≤8MB）</span>}
            {form.image_path && <img src={form.image_path} alt="已上传预览" />}
          </label>
          {form.image_path && <button type="button" className="link-btn small" style={{ alignSelf: "flex-start" }} onClick={() => setForm((f) => ({ ...f, image_path: "" }))}>移除照片</button>}
        </div>
      </Modal>

      <Modal open={importOpen} title="从历史行程导入知识库" subtitle="把已选方案的每日景点与路线整理成一条“历史攻略”记录" onClose={() => setImportOpen(false)} size="sm" busy={importBusy}
        footer={<><button type="button" className="btn" onClick={() => setImportOpen(false)} disabled={importBusy}>取消</button><button type="button" className="btn btn-primary" onClick={doImport} disabled={importBusy || !importTripId}>{importBusy ? <Loader2 size={14} className="spin" /> : <FileUp size={14} />} 导入所选行程</button></>}>
        {trips.length === 0 ? <p className="muted">还没有可导入的行程。</p> : (
          <label className="field"><span>选择行程</span>
            <select value={importTripId} onChange={(e) => setImportTripId(e.target.value)}>
              {trips.map((t) => <option key={t.id} value={t.id}>{t.destination_name} · {t.days} 天 · {t.title}</option>)}
            </select>
          </label>
        )}
        <p className="small muted">同一个行程只能导入一次；导入后可在知识库中继续编辑笔记与照片，规划未来行程时会作为参考。</p>
      </Modal>
    </div>
  );
}
