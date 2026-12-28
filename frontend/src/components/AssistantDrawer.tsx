import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { Bot, X } from "lucide-react";
import { ChatPanel } from "./ChatPanel";

export function AssistantDrawer() {
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const match = location.pathname.match(/^\/trips\/(\d+)/);
  const routeTripId = match ? Number(match[1]) : null;
  const [tripId, setTripId] = useState<number | null>(routeTripId);

  useEffect(() => {
    if (routeTripId) setTripId(routeTripId);
  }, [routeTripId]);

  if (location.pathname === "/assistant" || location.pathname === "/planner") return null;

  return (
    <>
      {!open && (
        <button type="button" className="assistant-fab" onClick={() => setOpen(true)} aria-label="打开 AI 旅行助手">
          <Bot size={22} />
          <span>AI 助手</span>
        </button>
      )}
      {open && (
        <div className="drawer-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}>
          <aside className="assistant-drawer" aria-label="AI 旅行助手">
            <div className="drawer-head">
              <div className="row gap-8">
                <span className="drawer-icon"><Bot size={18} /></span>
                <div>
                  <strong>AI 旅行助手</strong>
                  <div className="muted small">能查会改，修改实时保存到行程</div>
                </div>
              </div>
              <button type="button" className="icon-btn" onClick={() => setOpen(false)} aria-label="收起助手"><X size={18} /></button>
            </div>
            <div className="drawer-body">
              <ChatPanel
                tripId={tripId}
                onTripChange={(id) => setTripId(id)}
                onTripUpdated={() => undefined}
                showTripSelector
                compact
              />
            </div>
          </aside>
        </div>
      )}
    </>
  );
}
