import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowRight, BookMarked, Bot, CalendarRange, CheckCircle2, Compass, Cpu, Image, MapPinned, Plus,
  Route, Sparkles, TrendingUp, Wallet, CloudSun, AlertCircle,
} from "lucide-react";
import { get } from "../lib/api";
import { EXAMPLE_PROMPTS } from "../lib/constants";
import { dateRange, errorMessage, money } from "../lib/format";
import type { Trip } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { TripCard } from "../components/TripCard";

interface KBStats { total: number; cities: string[]; by_type: Record<string, number> }
interface AIStatus { chat_ready: boolean; image_ready: boolean; any_model_configured: boolean; functions: Record<string, string[]> }

export function Dashboard() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [trips, setTrips] = useState<Trip[]>([]);
  const [kb, setKb] = useState<KBStats>({ total: 0, cities: [], by_type: {} });
  const [ai, setAi] = useState<AIStatus | null>(null);
  const [destCount, setDestCount] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [prompt, setPrompt] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    Promise.all([
      get<{ trips: Trip[] }>("/api/trips").catch(() => ({ trips: [] })),
      get<KBStats>("/api/knowledge/stats").catch(() => ({ total: 0, cities: [], by_type: {} })),
      get<AIStatus>("/api/ai/status").catch(() => null),
      get<{ total: number }>("/api/destinations").catch(() => ({ total: 0 })),
    ]).then(([t, k, a, d]) => {
      if (!alive) return;
      setTrips(t.trips || []);
      setKb(k);
      setAi(a);
      setDestCount(d.total || 0);
      setLoading(false);
    }).catch((err) => { if (alive) { setError(errorMessage(err)); setLoading(false); } });
    return () => { alive = false; };
  }, []);

  const upcoming = useMemo(() => {
    const today = new Date().toISOString().slice(0, 10);
    return trips.filter((t) => t.start_date && t.start_date >= today).sort((a, b) => (a.start_date || "").localeCompare(b.start_date || ""));
  }, [trips]);

  const plannedDays = useMemo(() => trips.reduce((sum, t) => sum + (t.days || 0), 0), [trips]);
  const estSpend = useMemo(() => trips.reduce((sum, t) => sum + Number(t.selected_plan?.estimated_total || 0), 0), [trips]);

  const submitHero = (text?: string) => {
    const value = (text ?? prompt).trim();
    if (!value) return;
    navigate("/planner", { state: { prompt: value } });
  };

  return (
    <div>
      <section className="hero-planner">
        <div className="hero-planner-inner">
          <h1>{user?.display_name || user?.username}，今天想去哪里？</h1>
          <p>用一句话告诉我目的地、天数、人数、预算和偏好。我会先理解需求，再结合目的地知识库、实时天气与路线服务，生成 3 套可对比、可编辑、可执行的旅行方案。</p>
          <div className="hero-prompt-box">
            <textarea
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="例如：元旦和三个朋友去杭州玩三天，人均预算 1500 元，想体验本地美食，不去太商业化的网红景点，路线别太累…"
              onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submitHero(); }}
              aria-label="输入旅行需求"
            />
            <button type="button" className="btn" onClick={() => submitHero()} disabled={!prompt.trim()}>
              <Sparkles size={16} /> 生成 3 套方案
            </button>
          </div>
          <div className="hero-chips">
            {EXAMPLE_PROMPTS.map((p, idx) => (
              <button key={idx} type="button" className="hero-chip" onClick={() => submitHero(p)}>
                {idx === 0 ? "杭州 3 天 · 美食本地" : idx === 1 ? "北京 4 天 · 带父母" : idx === 2 ? "成都 2 天 · 周末" : "上海 4 天 · 亲子"}
              </button>
            ))}
            <button type="button" className="hero-chip" onClick={() => navigate("/planner")}>进入高级规划 →</button>
          </div>
        </div>
      </section>

      {error && <div className="alert alert-error">{error}</div>}

      <div className="stat-grid">
        <div className="stat-card">
          <span className="stat-icon" style={{ background: "var(--primary-soft)", color: "var(--primary-text)" }}><MapPinned size={19} /></span>
          <div>
            <div className="stat-label">我的行程</div>
            <div className="stat-value">{loading ? "—" : trips.length}</div>
            <div className="stat-sub">共规划 {plannedDays} 天</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon" style={{ background: "var(--accent-soft)", color: "var(--accent)" }}><CalendarRange size={19} /></span>
          <div>
            <div className="stat-label">即将出发</div>
            <div className="stat-value">{loading ? "—" : upcoming.length}</div>
            <div className="stat-sub">{upcoming[0] ? `最近：${upcoming[0].destination_name} · ${dateRange(upcoming[0].start_date, upcoming[0].days)}` : "还没有未来行程"}</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}><Wallet size={19} /></span>
          <div>
            <div className="stat-label">方案预算合计</div>
            <div className="stat-value">{loading ? "—" : money(estSpend)}</div>
            <div className="stat-sub">按每个行程已选方案估算</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon" style={{ background: "var(--purple-soft)", color: "var(--purple)" }}><BookMarked size={19} /></span>
          <div>
            <div className="stat-label">个人知识库</div>
            <div className="stat-value">{loading ? "—" : kb.total}</div>
            <div className="stat-sub">{kb.cities.length ? `覆盖 ${kb.cities.length} 个城市` : "记录去过的城市与喜欢的店"}</div>
          </div>
        </div>
      </div>

      <div className="dash-grid">
        <section className="section-card">
          <div className="section-title">
            <h3><MapPinned size={18} /> 最近行程</h3>
            <Link to="/trips" className="text-link small">查看全部 <ArrowRight size={13} style={{ verticalAlign: "-1px" }} /></Link>
          </div>
          {trips.length === 0 && !loading ? (
            <div className="empty-state">
              <div className="empty-icon"><Route size={24} /></div>
              <h4>还没有旅行计划</h4>
              <p>在上方输入一句旅行需求，或选择示例，30 秒内得到 3 套可对比方案。</p>
              <button type="button" className="btn btn-primary mt-12" onClick={() => navigate("/planner")}><Plus size={16} /> 开始第一次规划</button>
            </div>
          ) : (
            <div className="trip-grid">
              {trips.slice(0, 6).map((t) => <TripCard key={t.id} trip={t} />)}
            </div>
          )}
        </section>

        <aside className="planner-side">
          <section className="section-card">
            <div className="section-title"><h3><Compass size={18} /> 快捷入口</h3></div>
            <div className="quick-links">
              <Link to="/destinations" className="quick-link">
                <span className="quick-link-icon" style={{ background: "var(--primary-soft)", color: "var(--primary-text)" }}><Compass size={17} /></span>
                <div><strong>目的地研究</strong><span>{destCount} 座城市知识库</span></div>
              </Link>
              <Link to="/knowledge" className="quick-link">
                <span className="quick-link-icon" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}><BookMarked size={17} /></span>
                <div><strong>旅行知识库</strong><span>偏好与历史记录</span></div>
              </Link>
              <Link to="/assistant" className="quick-link">
                <span className="quick-link-icon" style={{ background: "var(--accent-soft)", color: "var(--accent)" }}><Bot size={17} /></span>
                <div><strong>AI 对话助手</strong><span>一句话改行程</span></div>
              </Link>
              <Link to="/images" className="quick-link">
                <span className="quick-link-icon" style={{ background: "var(--purple-soft)", color: "var(--purple)" }}><Image size={17} /></span>
                <div><strong>图片工坊</strong><span>海报 / 封面生成</span></div>
              </Link>
            </div>
          </section>

          <section className="section-card">
            <div className="section-title"><h3><Cpu size={18} /> 能力与服务状态</h3></div>
            <div className="how-step">
              <span className="how-num"><CheckCircle2 size={14} /></span>
              <div><strong>联网搜索与来源分级</strong><p>百度 / 360 / Bing RSS 实时检索与自动回退；也可在系统设置切换 Tavily / Serper / 博查。</p></div>
            </div>
            <div className="how-step">
              <span className="how-num"><CheckCircle2 size={14} /></span>
              <div><strong>天气 / 路线 / 地图</strong><p>Open-Meteo 天气预报、OSRM 步行与驾车路线、OpenStreetMap 地图瓦片。</p></div>
            </div>
            <div className="how-step">
              <span className="how-num" style={{ background: ai?.any_model_configured ? "var(--ok-soft)" : "var(--warn-soft)", color: ai?.any_model_configured ? "var(--ok)" : "var(--warn)" }}>
                {ai?.any_model_configured ? <CheckCircle2 size={14} /> : <AlertCircle size={14} />}
              </span>
              <div>
                <strong>AI 大模型：{ai?.any_model_configured ? (ai.chat_ready ? "已就绪" : "已配置但无可用对话模型") : "尚未配置"}</strong>
                <p>
                  {ai?.any_model_configured
                    ? "需求理解、方案解读与对话助手将由你配置的模型增强；所有输出仍受事实约束。"
                    : "当前使用确定性约束引擎生成方案，核心功能可用；配置模型后可解锁 LLM 需求增强、文案解读与开放问答。"}
                  {" "}<Link to="/models" className="text-link">前往模型管理 →</Link>
                </p>
              </div>
            </div>
          </section>

          {upcoming.length > 0 && (
            <section className="section-card">
              <div className="section-title"><h3><CloudSun size={18} /> 下一趟行程</h3></div>
              <div style={{ fontWeight: 700, fontSize: 15 }}>{upcoming[0].destination_name} · {upcoming[0].days} 天</div>
              <p className="small muted mt-4">{dateRange(upcoming[0].start_date, upcoming[0].days)} ｜ {upcoming[0].travelers?.count || 1} 人</p>
              <p className="small muted mt-8">出发前 7 天可在行程页查看逐日天气预报，并让 AI 助手按天气把户外景点换成室内备选。</p>
              <Link to={`/trips/${upcoming[0].id}`} className="btn btn-soft btn-sm mt-12">进入行程工作台 <ArrowRight size={14} /></Link>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}
