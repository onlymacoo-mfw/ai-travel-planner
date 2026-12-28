import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { MapPinned, Plus, Search, Sparkles } from "lucide-react";
import { get } from "../lib/api";
import { errorMessage } from "../lib/format";
import type { Trip } from "../lib/types";
import { TripCard } from "../components/TripCard";

export function Trips() {
  const [trips, setTrips] = useState<Trip[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<"all" | "mine" | "shared">("all");

  useEffect(() => {
    get<{ trips: Trip[] }>("/api/trips")
      .then((res) => setTrips(res.trips || []))
      .catch((err) => setError(errorMessage(err)))
      .finally(() => setLoading(false));
  }, []);

  const filtered = useMemo(() => {
    return trips.filter((t) => {
      if (filter === "mine" && t.access_role !== "owner") return false;
      if (filter === "shared" && t.access_role === "owner") return false;
      if (q.trim()) {
        const text = `${t.title} ${t.destination_name}`.toLowerCase();
        if (!text.includes(q.trim().toLowerCase())) return false;
      }
      return true;
    });
  }, [trips, q, filter]);

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>我的行程</h1>
          <p>管理自己创建的行程，以及他人共享给你的协作行程；手机端与电脑端数据实时同步。</p>
        </div>
        <div className="page-actions">
          <Link to="/planner" className="btn btn-primary"><Plus size={16} /> 新建 AI 规划</Link>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      <div className="filter-bar">
        <div className="search-box">
          <Search size={16} />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="搜索目的地或行程标题" aria-label="搜索行程" />
        </div>
        <div className="filter-chips">
          {([["all", "全部"], ["mine", "我创建的"], ["shared", "共享给我"]] as const).map(([key, label]) => (
            <button key={key} type="button" className={`chip chip-button ${filter === key ? "chip-active" : ""}`} onClick={() => setFilter(key)}>{label}</button>
          ))}
        </div>
      </div>

      {loading ? (
        <div className="empty-state"><div className="loader-ring" style={{ margin: "0 auto 12px" }} /><p>正在加载行程…</p></div>
      ) : filtered.length === 0 ? (
        <div className="section-card empty-state">
          <div className="empty-icon"><MapPinned size={24} /></div>
          <h4>{trips.length === 0 ? "还没有行程" : "没有匹配的行程"}</h4>
          <p>{trips.length === 0 ? "用一句自然语言描述你的旅行想法，AI 会生成 3 套可对比方案。" : "换个搜索词或筛选条件试试。"}</p>
          {trips.length === 0 && <Link to="/planner" className="btn btn-primary mt-12"><Sparkles size={16} /> 开始 AI 规划</Link>}
        </div>
      ) : (
        <div className="trip-grid">
          {filtered.map((t) => <TripCard key={t.id} trip={t} />)}
        </div>
      )}
    </div>
  );
}
