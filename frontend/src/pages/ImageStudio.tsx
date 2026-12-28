import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle, BrainCircuit, CheckCircle2, Download, Image as ImageIcon, Loader2, Settings2, Sparkles, Trash2,
  Upload, Video, Wand2, X,
} from "lucide-react";
import { Modal } from "../components/Modal";
import { RichText } from "../components/RichText";
import { del, get, post } from "../lib/api";
import { IMAGE_RATIOS, IMAGE_STYLES, IMAGE_TEMPLATES } from "../lib/constants";
import { dateTime, errorMessage } from "../lib/format";
import type { Trip } from "../lib/types";
import { useToast } from "../context/ToastContext";

interface Asset {
  id: number; trip_id?: number | null; prompt: string; style: string; ratio: string; file_path: string;
  provider_model: string; created_at: string;
}
interface AIStatus { any_model_configured: boolean; image_ready: boolean; chat_ready: boolean; local_ai_available?: boolean; functions: Record<string, string[]> }

function readAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取文件失败"));
    reader.readAsDataURL(file);
  });
}

function ratioBox(ratio: string) {
  const [w, h] = ratio.split(":").map(Number);
  const scale = 14 / Math.max(w, h);
  return { width: Math.round(w * scale), height: Math.round(h * scale) };
}

export function ImageStudio() {
  const { toast } = useToast();
  const [prompt, setPrompt] = useState("");
  const [style, setStyle] = useState(IMAGE_STYLES[0]);
  const [ratio, setRatio] = useState("4:3");
  const [tripId, setTripId] = useState("");
  const [setCover, setSetCover] = useState(false);
  const [busy, setBusy] = useState(false);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [trips, setTrips] = useState<Trip[]>([]);
  const [ai, setAi] = useState<AIStatus | null>(null);
  const [coverAsset, setCoverAsset] = useState<Asset | null>(null);
  const [coverTripId, setCoverTripId] = useState("");
  const [coverBusy, setCoverBusy] = useState(false);
  // Local AI: reference image for img2img + Qwen3-VL image/video understanding
  const [refImage, setRefImage] = useState("");
  const [refName, setRefName] = useState("");
  const [visionMode, setVisionMode] = useState<"image" | "video">("image");
  const [visionPrompt, setVisionPrompt] = useState("请用简洁的中文描述图片或视频的内容；如果是旅行场景，请指出目的地特征、氛围和适合的旅行建议。");
  const [visionData, setVisionData] = useState("");
  const [visionName, setVisionName] = useState("");
  const [visionBusy, setVisionBusy] = useState(false);
  const [visionResult, setVisionResult] = useState<any>(null);
  const [visionError, setVisionError] = useState("");

  useEffect(() => {
    get<{ assets: Asset[] }>("/api/media").then((r) => setAssets(r.assets || [])).catch(() => undefined);
    get<{ trips: Trip[] }>("/api/trips").then((r) => setTrips(r.trips || [])).catch(() => undefined);
    get<AIStatus>("/api/ai/status").then(setAi).catch(() => undefined);
  }, []);

  const fillFromTrip = () => {
    const chosen = trips.find((t) => String(t.id) === tripId) || trips[0];
    if (!chosen) { toast("还没有行程，可先创建一份旅行计划", "info"); return; }
    if (!tripId) setTripId(String(chosen.id));
    setPrompt(`为「${chosen.title}」制作一张旅行攻略封面：目的地${chosen.destination_name}，${chosen.days}天行程，画面有城市地标与旅行氛围，清晨柔和光线，构图干净、有故事感，不出现文字`);
    setStyle("写实旅行摄影");
    setRatio("16:9");
    toast("已根据行程填充描述，可继续修改后生成", "info");
  };

  const generate = async () => {
    if (!prompt.trim() || prompt.trim().length < 2) { toast("请先描述想生成的图片", "info"); return; }
    setBusy(true);
    try {
      const res = await post<{ asset: Asset }>("/api/media/generate", {
        prompt: prompt.trim(), style, ratio, trip_id: tripId ? Number(tripId) : undefined, set_as_cover: Boolean(tripId && setCover),
        reference_image: refImage || undefined,
      });
      setAssets((prev) => [res.asset, ...prev]);
      toast("图片生成完成并已保存到本地图库", "success");
      if (tripId && setCover) toast("已同时设为所选行程的封面", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(false); }
  };

  const removeAsset = async (asset: Asset) => {
    if (!window.confirm("确认删除这张生成图片？本地文件也会一并删除。")) return;
    try {
      await del(`/api/media/${asset.id}`);
      setAssets((prev) => prev.filter((a) => a.id !== asset.id));
      toast("图片已删除", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); }
  };

  const openCoverModal = (asset: Asset) => {
    setCoverAsset(asset);
    setCoverTripId(asset.trip_id ? String(asset.trip_id) : (trips[0] ? String(trips[0].id) : ""));
  };

  const applyCover = async () => {
    if (!coverAsset || !coverTripId) { toast("请选择要设置封面的行程", "info"); return; }
    setCoverBusy(true);
    try {
      await post(`/api/media/${coverAsset.id}/cover`, { trip_id: Number(coverTripId) });
      toast("已设为该行程的封面", "success");
      setCoverAsset(null);
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setCoverBusy(false); }
  };

  const ready = Boolean(ai?.image_ready);
  const visionAvailable = Boolean(ai?.local_ai_available);

  const pickReference = async (file: File | null | undefined) => {
    if (!file) return;
    if (!/^image\/(png|jpeg|jpg|webp)$/i.test(file.type)) { toast("参考图仅支持 PNG / JPG / WEBP", "info"); return; }
    if (file.size > 4 * 1024 * 1024) { toast("参考图不能超过 4MB", "error"); return; }
    try {
      setRefImage(await readAsDataUrl(file));
      setRefName(file.name);
    } catch (err: any) { toast(errorMessage(err), "error"); }
  };

  const pickVisionFile = async (file: File | null | undefined) => {
    if (!file) return;
    if (visionMode === "image") {
      if (!/^image\/(png|jpeg|jpg|webp)$/i.test(file.type)) { toast("图片理解仅支持 PNG / JPG / WEBP", "info"); return; }
      if (file.size > 6 * 1024 * 1024) { toast("图片不能超过 6MB", "error"); return; }
    } else {
      if (!/^video\/(mp4|webm|quicktime|x-matroska)$/i.test(file.type)) { toast("视频理解支持 MP4 / WEBM / MOV（MOV 与 MKV 建议先转为 MP4）", "info"); return; }
      if (file.size > 8 * 1024 * 1024) { toast("视频不能超过 8MB（本地网关会抽取 4 帧进行理解）", "error"); return; }
    }
    try {
      setVisionData(await readAsDataUrl(file));
      setVisionName(file.name);
      setVisionResult(null);
      setVisionError("");
    } catch (err: any) { toast(errorMessage(err), "error"); }
  };

  const switchVisionMode = (next: "image" | "video") => {
    setVisionMode(next);
    setVisionData("");
    setVisionName("");
    setVisionResult(null);
    setVisionError("");
  };

  const runVision = async () => {
    if (!visionData) { toast(visionMode === "image" ? "请先选择一张图片" : "请先选择一段视频", "info"); return; }
    setVisionBusy(true);
    setVisionError("");
    setVisionResult(null);
    try {
      const payload: any = { prompt: visionPrompt.trim() || undefined };
      if (visionMode === "image") payload.image_data_url = visionData; else payload.video_data_url = visionData;
      const res = await post<any>("/api/ai/vision", payload);
      setVisionResult(res);
    } catch (err: any) {
      setVisionError(errorMessage(err));
      toast(errorMessage(err), "error");
    } finally { setVisionBusy(false); }
  };

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>AI 图片工坊</h1>
          <p>使用内置本地 Tiny-SD（文生图 / 参考图编辑）或你配置的图片模型生成旅行海报、封面与配图；并用本地 Qwen3-VL 2B 理解图片和视频。</p>
        </div>
        <Link to="/models" className="btn btn-sm"><Settings2 size={15} /> 配置图片模型</Link>
      </div>

      {!ready && (
        <div className="alert alert-warn">
          <div className="alert-title"><AlertCircle size={15} style={{ verticalAlign: "-2px" }} /> 还没有可用的图片生成模型</div>
          <div>可启动本机本地 AI 服务（内置网关 127.0.0.1:11436，提供 Tiny-SD，无需 Key），或前往 <Link to="/models" className="text-link">模型管理</Link> 添加类型为“图片生成（image）”且兼容 <code>/images/generations</code> 的模型；启用后即可在此生成。本页不会用假图片冒充 AI 生成结果。
          </div>
        </div>
      )}

      <div className="image-layout">
        <section className="section-card">
          <div className="section-title"><h3><Wand2 size={18} /> 生成设置</h3></div>
          <div className="image-form">
            <div className="field">
              <span>快捷模板</span>
              <div className="row wrap gap-6">
                {IMAGE_TEMPLATES.map((t) => (
                  <button key={t.label} type="button" className="chip chip-button" onClick={() => { setPrompt(t.prompt); setStyle(t.style); setRatio(t.ratio); }}>{t.label}</button>
                ))}
              </div>
            </div>
            <label className="field">
              <span>画面描述（提示词）</span>
              <textarea rows={5} value={prompt} onChange={(e) => setPrompt(e.target.value)} maxLength={1000} placeholder="描述主体、场景、构图、光线与色调，例如：清晨的西湖断桥，薄雾与柳树，一位背包旅行者沿白堤行走，柔和侧光，写实摄影…" />
              <span className="hint">{prompt.length} / 1000 字 · 提示词会追加风格词与“高质量、构图完整、无文字水印”</span>
            </label>
            <div className="field">
              <span>画面风格</span>
              <div className="check-chips">{IMAGE_STYLES.map((s) => <button key={s} type="button" className={`chip chip-button ${style === s ? "chip-active" : ""}`} onClick={() => setStyle(s)}>{s}</button>)}</div>
            </div>
            <div className="field">
              <span>画幅比例</span>
              <div className="ratio-row">
                {IMAGE_RATIOS.map((r) => {
                  const box = ratioBox(r);
                  return <button key={r} type="button" className={`ratio-btn ${ratio === r ? "active" : ""}`} onClick={() => setRatio(r)}><i className="ratio-shape" style={{ width: box.width, height: box.height }} /> {r}</button>;
                })}
              </div>
              <span className="hint">内置本地 Tiny-SD 默认 512×512（受本地模型能力限制，可在模型参数 image_size 调整，最大 1024）；云端模型按各自默认尺寸映射。</span>
            </div>
            <div className="field">
              <span>参考图（可选 · 图生图 / 参考图编辑）</span>
              {!refImage ? (
                <label className="upload-box">
                  <input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => { pickReference(e.target.files?.[0]); e.currentTarget.value = ""; }} />
                  <span className="row gap-6" style={{ justifyContent: "center", color: "var(--muted)", fontSize: 12.5 }}><Upload size={15} /> 选择参考图（PNG / JPG / WEBP，≤4MB）</span>
                </label>
              ) : (
                <div className="ref-preview">
                  <img src={refImage} alt="参考图预览" />
                  <div className="grow">
                    <div className="row gap-6" style={{ fontWeight: 700, fontSize: 13 }}><ImageIcon size={14} /> {refName || "参考图"}</div>
                    <div className="tiny muted mt-4">将把这张图作为参考进行编辑（仅内置本地 Tiny-SD 支持；如当前选用云端图片模型请移除参考图）。</div>
                    <button type="button" className="btn btn-sm mt-8" onClick={() => { setRefImage(""); setRefName(""); }}><X size={13} /> 移除参考图</button>
                  </div>
                </div>
              )}
              <span className="hint">留空为普通文生图；上传参考图后，本地 Tiny-SD 将按提示词对参考图进行改绘。</span>
            </div>
            <div className="form-grid">
              <label className="field"><span>关联行程（可选）</span>
                <select value={tripId} onChange={(e) => { setTripId(e.target.value); if (!e.target.value) setSetCover(false); }}>
                  <option value="">不关联行程</option>
                  {trips.map((t) => <option key={t.id} value={t.id}>{t.destination_name} · {t.days}天 · {t.title}</option>)}
                </select>
              </label>
              <div className="field">
                <span>封面选项</span>
                <label className="checkbox-row" style={{ paddingTop: 8 }}>
                  <input type="checkbox" checked={setCover} disabled={!tripId} onChange={(e) => setSetCover(e.target.checked)} /> 生成后设为该行程封面
                </label>
                <button type="button" className="link-btn small" style={{ alignSelf: "flex-start", paddingLeft: 0 }} onClick={fillFromTrip} disabled={trips.length === 0}>根据所选行程填充描述 →</button>
              </div>
            </div>
            <button type="button" className="btn btn-primary btn-lg btn-block mt-8" onClick={generate} disabled={busy || !prompt.trim() || !ready}>
              {busy ? <Loader2 size={16} className="spin" /> : <Sparkles size={16} />} {busy ? "正在调用图片模型生成（本地 Tiny-SD 约 30-60 秒）…" : !ready ? "生成图片（需先启动本地网关或配置图片模型）" : refImage ? "生成图片（参考图生图 · 本地 Tiny-SD）" : "生成图片"}
            </button>
            {busy && <p className="small muted center mt-8">正在请求模型并下载结果到本地，请勿关闭页面（本地 Tiny-SD 512×512 实测约 36 秒）。</p>}
          </div>
        </section>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <section className="section-card">
            <div className="section-title">
              <h3><ImageIcon size={18} /> 我的图库</h3>
              <span className="sub">{assets.length} 张生成图片</span>
            </div>
            {assets.length === 0 ? (
              <div className="empty-state">
                <div className="empty-icon"><ImageIcon size={24} /></div>
                <h4>还没有生成图片</h4>
                <p>配置图片模型后，在左侧填写描述或选择模板生成。每次生成都会保存在本地图库中。</p>
              </div>
            ) : (
              <div className="gallery-grid">
                {assets.map((a) => (
                  <article key={a.id} className="gallery-card">
                    <div className="g-img"><img src={a.file_path} alt={a.prompt.slice(0, 40)} loading="lazy" /></div>
                    <div className="gallery-body">
                      <div className="gallery-prompt clamp-3">{a.prompt}</div>
                      <div className="gallery-meta">
                        <span>{a.style || "默认风格"} · {a.ratio}</span>
                        <span>{dateTime(a.created_at)}</span>
                      </div>
                      <div className="gallery-actions">
                        <a className="btn btn-sm" href={a.file_path} target="_blank" rel="noreferrer"><Download size={13} /> 打开原图</a>
                        <button type="button" className="btn btn-sm btn-soft" onClick={() => openCoverModal(a)} disabled={trips.length === 0}><CheckCircle2 size={13} /> 设为封面</button>
                        <button type="button" className="btn btn-sm btn-ghost" onClick={() => removeAsset(a)} aria-label="删除图片"><Trash2 size={14} /></button>
                      </div>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>

      <section className="section-card mt-20">
        <div className="section-title">
          <h3><BrainCircuit size={18} /> 本地视觉理解（Qwen3-VL 2B）</h3>
          <div className="row gap-8 wrap">
            <span className={`badge ${visionAvailable ? "badge-green" : "badge-amber"}`}>
              {visionAvailable ? <CheckCircle2 size={12} /> : <AlertCircle size={12} />} {visionAvailable ? "本地网关在线" : "本地网关离线"}
            </span>
            <span className="sub">图片 / 视频理解 · 无需 API Key</span>
          </div>
        </div>
        <p className="small muted" style={{ marginBottom: 12 }}>
          上传旅行照片或短视频，由内置本地 Qwen3-VL 2B 模型识别画面内容（主色、地标、场景、氛围等）。视频由本地网关自动抽取 4 帧后理解，限制 8MB。
        </p>
        {!visionAvailable && (
          <div className="alert alert-warn">本地 AI 网关（127.0.0.1:11436）当前离线：请先启动本机本地模型服务，再到「模型管理 → 内置本地模型」点击“重新检测”，之后刷新本页。</div>
        )}
        <div className="vision-grid">
          <div>
            <div className="row gap-6 wrap mb-12">
              <button type="button" className={`chip chip-button ${visionMode === "image" ? "chip-active" : ""}`} onClick={() => switchVisionMode("image")}><ImageIcon size={13} /> 图片理解</button>
              <button type="button" className={`chip chip-button ${visionMode === "video" ? "chip-active" : ""}`} onClick={() => switchVisionMode("video")}><Video size={13} /> 视频理解</button>
            </div>
            <div className="field">
              <span>{visionMode === "image" ? "选择图片（PNG / JPG / WEBP，≤6MB）" : "选择视频（MP4 / WEBM / MOV，≤8MB）"}</span>
              {!visionData ? (
                <label className="upload-box">
                  <input
                    type="file"
                    accept={visionMode === "image" ? "image/png,image/jpeg,image/webp" : "video/mp4,video/webm,video/quicktime"}
                    onChange={(e) => { pickVisionFile(e.target.files?.[0]); e.currentTarget.value = ""; }}
                  />
                  <span className="row gap-6" style={{ justifyContent: "center", color: "var(--muted)", fontSize: 12.5 }}>
                    <Upload size={15} /> {visionMode === "image" ? "点击选择图片" : "点击选择视频（本地网关将用 FFmpeg 抽帧）"}
                  </span>
                </label>
              ) : (
                <div className="ref-preview">
                  {visionMode === "image" ? <img src={visionData} alt="待理解图片" /> : <div className="vision-video-badge"><Video size={22} /></div>}
                  <div className="grow">
                    <div className="row gap-6" style={{ fontWeight: 700, fontSize: 13 }}>{visionName || (visionMode === "image" ? "已选择图片" : "已选择视频")}</div>
                    <div className="tiny muted mt-4">{visionMode === "image" ? "将调用本地 Qwen3-VL 2B 识别图片内容" : "将上传至本地网关抽取 4 帧并识别内容"}</div>
                    <button type="button" className="btn btn-sm mt-8" onClick={() => { setVisionData(""); setVisionName(""); setVisionResult(null); setVisionError(""); }}><X size={13} /> 移除</button>
                  </div>
                </div>
              )}
            </div>
            <label className="field">
              <span>理解提示词</span>
              <textarea rows={3} value={visionPrompt} onChange={(e) => setVisionPrompt(e.target.value)} maxLength={1000} placeholder="例如：识别这张照片里的建筑风格和主色调，并给出旅行拍照建议" />
            </label>
            <button type="button" className="btn btn-primary" onClick={runVision} disabled={visionBusy || !visionData || !visionAvailable}>
              {visionBusy ? <Loader2 size={15} className="spin" /> : <BrainCircuit size={15} />} {visionBusy ? "Qwen3-VL 正在理解（首次约数秒）…" : "开始理解"}
            </button>
          </div>
          <div className="vision-result">
            {visionError && <div className="alert alert-error" style={{ marginBottom: 0 }}>{visionError}</div>}
            {visionResult ? (
              <>
                <div className="row wrap gap-6 mb-8">
                  <span className="badge badge-teal"><BrainCircuit size={12} /> {visionResult.model_label || "本地 Qwen3-VL 2B"}</span>
                  <span className="badge badge-gray">{visionResult.model}</span>
                  <span className="badge badge-blue">{visionResult.kind === "video" ? "视频理解" : "图片理解"}</span>
                  {visionResult.usage?.total_tokens ? <span className="chip">tokens {visionResult.usage.total_tokens}</span> : null}
                </div>
                <RichText text={visionResult.reply || ""} />
                <p className="tiny muted mt-12" style={{ marginBottom: 0 }}>由本机 Qwen3-VL 2B 生成，仅描述画面内容，可能存在识别误差；重要信息请人工核对。</p>
              </>
            ) : !visionError ? (
              <div className="muted small" style={{ textAlign: "center", padding: "26px 10px" }}>
                <BrainCircuit size={26} style={{ opacity: .55, marginBottom: 8 }} />
                <div>理解结果会显示在这里。{visionAvailable ? "" : " 请先启动本地 AI 网关。"}</div>
              </div>
            ) : null}
          </div>
        </div>
      </section>

      <Modal open={Boolean(coverAsset)} title="设为行程封面" subtitle="封面会显示在行程卡片与工作台顶部" onClose={() => setCoverAsset(null)} size="sm" busy={coverBusy}
        footer={<><button type="button" className="btn" onClick={() => setCoverAsset(null)} disabled={coverBusy}>取消</button><button type="button" className="btn btn-primary" onClick={applyCover} disabled={coverBusy || !coverTripId}>{coverBusy ? <Loader2 size={14} className="spin" /> : <CheckCircle2 size={14} />} 设为封面</button></>}>
        <label className="field"><span>选择行程</span>
          <select value={coverTripId} onChange={(e) => setCoverTripId(e.target.value)}>
            {trips.map((t) => <option key={t.id} value={t.id}>{t.destination_name} · {t.days}天 · {t.title}</option>)}
          </select>
        </label>
        <p className="small muted">只有行程创建者或可编辑协作者可以设置封面。</p>
      </Modal>
    </div>
  );
}
