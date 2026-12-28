import { Link } from "react-router-dom";
import { CalendarDays, MapPin, Star, Users } from "lucide-react";
import type { Trip } from "../lib/types";
import { dateRange, money } from "../lib/format";

const ROLE_LABEL: Record<string, string> = { owner: "我的行程", editor: "协作 · 可编辑", viewer: "协作 · 只读" };

export function TripCard({ trip }: { trip: Trip }) {
  const plan = trip.selected_plan;
  return (
    <Link to={`/trips/${trip.id}`} className="trip-card">
      <div className="trip-cover">
        {trip.cover_image && <img src={trip.cover_image} alt="" />}
        <div className="trip-cover-meta">
          <span><MapPin size={13} style={{ verticalAlign: "-2px" }} /> {trip.destination_name}</span>
          <span className="trip-cover-role">{ROLE_LABEL[trip.access_role || "owner"] || "行程"}</span>
        </div>
        <div className="trip-cover-dest">{trip.destination_name}</div>
      </div>
      <div className="trip-body">
        <div className="trip-title">{trip.title}</div>
        <div className="trip-sub">
          <CalendarDays size={13} /> {dateRange(trip.start_date, trip.days)}
          <span>·</span>
          <Users size={13} /> {trip.travelers?.count || 1} 人
        </div>
        {plan ? (
          <div className="row wrap gap-6">
            <span className="badge badge-teal">{plan.code === "F" ? "融合方案" : `方案 ${plan.code}`}</span>
            <span className="chip">{plan.name}</span>
            {typeof plan.estimated_per_person === "number" && <span className="small muted">人均 {money(plan.estimated_per_person)}</span>}
          </div>
        ) : (
          <div className="small muted">尚未选择方案</div>
        )}
        <div className="trip-foot">
          {plan ? (
            <span className="row gap-4 small" style={{ fontWeight: 700, color: "var(--primary-text)" }}>
              <Star size={14} fill="currentColor" /> {plan.total_score} / 10
            </span>
          ) : <span />}
          <span className="btn btn-soft btn-sm">打开行程 →</span>
        </div>
      </div>
    </Link>
  );
}
