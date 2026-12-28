import React, { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUp, Bot, CheckCircle2, Sparkles, User, Wrench } from "lucide-react";
import { get, post } from "../lib/api";
import { errorMessage } from "../lib/format";
import type { ChatMessage, Trip } from "../lib/types";
import { useToast } from "../context/ToastContext";
import { RichText } from "./RichText";

const QUICK_PROMPTS = [
  "把第二天的行程和第三天交换一下",
  "我们今天不想走太多路，重新规划一下",
  "预算超了，帮我降低一点成本",
  "帮我找一下当地人经常吃的餐馆",
  "把第二天改成雨天室内方案",
];

interface ChatPanelProps {
  tripId: number | null;
  onTripChange?: (tripId: number | null) => void;
  onTripUpdated?: (trip: Trip | null) => void;
  showTripSelector?: boolean;
  compact?: boolean;
  seedPrompt?: string;
}

export function ChatPanel({ tripId, onTripChange, onTripUpdated, showTripSelector = true, compact = false, seedPrompt }: ChatPanelProps) {
  const { toast } = useToast();
  const [trips, setTrips] = useState<Trip[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(tripId);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState(seedPrompt || "");
  const [sending, setSending] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [modelNote, setModelNote] = useState<string>("");
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => { setSelectedId(tripId); }, [tripId]);
  useEffect(() => { if (seedPrompt) setInput(seedPrompt); }, [seedPrompt]);

  useEffect(() => {
    if (!showTripSelector) return;
    get<{ trips: Trip[] }>("/api/trips").then((res) => setTrips(res.trips || [])).catch(() => undefined);
  }, [showTripSelector]);

  const loadHistory = useCallback(async (id: number | null) => {
    setLoadingHistory(true);
    try {
      const path = id ? `/api/ai/assistant/history?trip_id=${id}` : "/api/ai/assistant/history";
      const res = await get<{ messages: ChatMessage[] }>(path);
      setMessages(res.messages || []);
    } catch {
      setMessages([]);
    } finally {
      setLoadingHistory(false);
    }
  }, []);

  useEffect(() => { loadHistory(selectedId); }, [selectedId, loadHistory]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, sending]);

  const send = useCallback(async (raw?: string) => {
    const text = (raw !== undefined ? raw : input).trim();
    if (!text || sending) return;
    setInput("");
    setMessages((prev) => [...prev, { role: "user", content: text }]);
    setSending(true);
    try {
      const res = await post<any>("/api/ai/assistant", { message: text, trip_id: selectedId || undefined });
      setMessages((prev) => [...prev, { role: "assistant", content: res.reply, actions: res.applied_actions || [], model: res.model }]);
      setModelNote(res.model ? `本次由 ${res.model} 处理` : "规则 + 知识库引擎处理（未调用大模型）");
      if (res.changed) {
        toast("行程已按你的要求更新", "success");
        onTripUpdated?.(res.trip || null);
        window.dispatchEvent(new CustomEvent("atp:trip-updated", { detail: { tripId: res.trip_id, trip: res.trip } }));
      }
    } catch (err: any) {
      toast(errorMessage(err), "error");
      setMessages((prev) => [...prev, { role: "assistant", content: `抱歉，这次没有处理成功：${errorMessage(err)}` }]);
    } finally {
      setSending(false);
    }
  }, [input, sending, selectedId, toast, onTripUpdated]);

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  };

  const handleSelect = (value: string) => {
    const id = value ? Number(value) : null;
    setSelectedId(id);
    onTripChange?.(id);
  };

  const currentTrip = trips.find((t) => t.id === selectedId);

  return (
    <div className={`chat-panel ${compact ? "chat-compact" : ""}`}>
      <div className="chat-top">
        {showTripSelector && (
          <div className="chat-trip-select">
            <label className="small muted">当前行程</label>
            <select value={selectedId || ""} onChange={(e) => handleSelect(e.target.value)} aria-label="选择要操作的行程">
              <option value="">不绑定行程（通用问答）</option>
              {trips.map((t) => (
                <option key={t.id} value={t.id}>{t.destination_name} · {t.days}天 · {t.title}</option>
              ))}
              {selectedId && !currentTrip && <option value={selectedId}>当前行程 #{selectedId}</option>}
            </select>
          </div>
        )}
        {currentTrip && (
          <div className="chat-context-pill">
            <Sparkles size={13} /> 可读取并修改「{currentTrip.title}」
          </div>
        )}
      </div>

      <div className="chat-messages">
        {loadingHistory ? (
          <div className="chat-empty muted">正在加载对话记录…</div>
        ) : messages.length === 0 ? (
          <div className="chat-empty">
            <div className="chat-empty-icon"><Bot size={26} /></div>
            <h4>我是你的 AI 旅行助手</h4>
            <p className="muted">
              {selectedId
                ? "我不只给建议，还会直接修改当前行程里的景点、顺序、交通、时间和预算；每次修改都会保存并重算。"
                : "先在上方选择一个行程，我就能读取行程数据并直接帮你调整；未选择时可以进行通用旅行问答（需配置对话模型）。"}
            </p>
          </div>
        ) : (
          messages.map((m, idx) => (
            <div key={m.id || idx} className={`chat-msg chat-${m.role}`}>
              <div className="chat-avatar">{m.role === "user" ? <User size={15} /> : <Bot size={15} />}</div>
              <div className="chat-bubble">
                <RichText text={m.content} />
                {m.actions && m.actions.length > 0 && (
                  <div className="chat-actions">
                    {m.actions.map((a, i) => (
                      <div key={i} className="chat-action">
                        <CheckCircle2 size={14} />
                        <div><strong>已执行：</strong>{a.description}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))
        )}
        {sending && (
          <div className="chat-msg chat-assistant">
            <div className="chat-avatar"><Bot size={15} /></div>
            <div className="chat-bubble typing"><span /><span /><span /></div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      <div className="chat-composer">
        <div className="chat-quick">
          {QUICK_PROMPTS.slice(0, compact ? 4 : 5).map((p) => (
            <button key={p} type="button" className="chip chip-button" onClick={() => send(p)} disabled={sending}>
              {p}
            </button>
          ))}
        </div>
        <div className="chat-input-row">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={selectedId ? "例如：把第二天的行程和第三天交换一下…" : "输入旅行问题，或先选择上方行程…"}
            rows={compact ? 2 : 3}
            maxLength={1500}
            aria-label="输入消息"
          />
          <button type="button" className="btn btn-primary chat-send" onClick={() => send()} disabled={sending || !input.trim()} aria-label="发送">
            <ArrowUp size={18} />
          </button>
        </div>
        <div className="chat-footnote">
          <Wrench size={12} /> {modelNote || "常见改行程指令由本地确定性引擎执行；复杂问答在配置模型后由大模型增强，不会伪造已修改。"}
        </div>
      </div>
    </div>
  );
}
