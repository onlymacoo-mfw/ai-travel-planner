import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowRight, Bot, Cpu, Lightbulb, ShieldCheck, Sparkles, Wrench } from "lucide-react";
import { ChatPanel } from "../components/ChatPanel";
import { get } from "../lib/api";
import type { Trip } from "../lib/types";

interface AIStatus { any_model_configured: boolean; chat_ready: boolean; image_ready: boolean; functions: Record<string, string[]> }

const CAPABILITIES = [
  { title: "调整顺序与天数", example: "把第二天的行程和第三天交换一下" },
  { title: "增删与移动景点", example: "不去灵隐寺了 / 把西湖调到第三天" },
  { title: "降低节奏与步行量", example: "我们今天不想走太多路，重新规划一下" },
  { title: "预算降本", example: "预算超了，帮我降低一点成本" },
  { title: "交通方式切换", example: "全程改成打车 / 都坐地铁" },
  { title: "按天气换室内备选", example: "把第二天改成雨天室内方案" },
  { title: "调整出发时间", example: "第二天改成 9:30 出发 / 推迟一小时" },
  { title: "查询本地餐饮与距离", example: "帮我找一下当地人经常吃的餐馆" },
];

export function Assistant() {
  const [params] = useSearchParams();
  const initialTrip = params.get("tripId") ? Number(params.get("tripId")) : null;
  const [tripId, setTripId] = useState<number | null>(initialTrip);
  const [updatedTrip, setUpdatedTrip] = useState<Trip | null>(null);
  const [ai, setAi] = useState<AIStatus | null>(null);

  useEffect(() => { get<AIStatus>("/api/ai/status").then(setAi).catch(() => undefined); }, []);

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>AI 对话式旅行助手</h1>
          <p>不仅回答问题，还会直接修改并保存当前行程数据（顺序、景点、预算、交通、时间、天气备选），不只是聊天给建议。</p>
        </div>
        {updatedTrip && (
          <div className="page-actions">
            <Link to={`/trips/${updatedTrip.id}/itinerary`} className="btn btn-primary btn-sm">查看修改后的行程 <ArrowRight size={14} /></Link>
          </div>
        )}
      </div>

      <div className="assistant-page-layout">
        <ChatPanel
          tripId={tripId}
          onTripChange={(id) => { setTripId(id); setUpdatedTrip(null); }}
          onTripUpdated={(trip) => { if (trip) setUpdatedTrip(trip); }}
          showTripSelector
        />
        <aside className="planner-side aside-scroll">
          <section className="section-card">
            <div className="section-title"><h3><Bot size={18} /> 它能直接做什么</h3></div>
            {CAPABILITIES.map((c) => (
              <div key={c.title} className="how-step">
                <span className="how-num"><Wrench size={13} /></span>
                <div><strong>{c.title}</strong><p>“{c.example}”</p></div>
              </div>
            ))}
          </section>
          <section className="section-card">
            <div className="section-title"><h3><Cpu size={18} /> 运行方式与透明度</h3></div>
            <div className="alert alert-info small" style={{ marginBottom: 10 }}>
              {ai?.chat_ready ? <><Sparkles size={13} style={{ verticalAlign: "-2px" }} /> 已配置对话模型：常规指令由本地确定性引擎执行；复杂问法会由大模型解析为白名单动作后再执行。</> : <><ShieldCheck size={13} style={{ verticalAlign: "-2px" }} /> 尚未配置对话模型：常见指令仍可执行；自由问答暂不可用。</>}
            </div>
            <p className="small muted" style={{ lineHeight: 1.7 }}>每条修改都会写回当前方案并重算时间线、预算与评分。你可以在每日行程页查看具体变化；若不满意，可在“方案对比”重新采用原方案，或让助手“交换回来”。</p>
            <Link to="/models" className="btn btn-soft btn-sm mt-12">模型管理 <ArrowRight size={14} /></Link>
          </section>
          <section className="section-card">
            <div className="section-title"><h3><Lightbulb size={18} /> 使用建议</h3></div>
            <ul className="small muted" style={{ lineHeight: 1.8 }}>
              <li>· 说清“第几天”和具体景点名，执行最准确。</li>
              <li>· 只读协作者可以提问，但只有创建者/可编辑协作者能改行程。</li>
              <li>· “明天”按真实日期理解；若明天不在行程日期内，会明确告诉你而不会乱改。</li>
              <li>· 天气换室内依赖知识库里还有未使用的室内备选。</li>
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}
