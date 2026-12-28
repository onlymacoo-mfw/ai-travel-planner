export const MODE_LABELS: Record<string, string> = {
  public_transit: "公交/地铁",
  walking: "步行",
  driving: "自驾",
  rideshare: "打车",
  bicycle: "骑行",
  mixed: "智能混搭",
};

export const PACE_LABELS: Record<string, string> = {
  relaxed: "轻松",
  moderate: "适中",
  intense: "紧凑",
};

export const BUDGET_LABELS: Record<string, string> = {
  transport: "交通",
  accommodation: "住宿",
  food: "餐饮",
  tickets: "景点门票",
  entertainment: "娱乐消费",
  shopping: "购物",
  other: "其他支出",
};

export const STYLE_LABELS: Record<string, string> = {
  classic: "经典路线",
  local: "本地深度",
  relax: "轻松高性价比",
};

export const TYPE_LABELS: Record<string, string> = {
  city: "去过的城市",
  poi: "去过的景点",
  restaurant: "喜欢的餐馆",
  note: "旅行笔记",
  photo: "旅行照片",
  preference: "个人偏好",
  trip: "历史攻略",
};

export function money(value: any, digits = 0): string {
  const n = Number(value || 0);
  if (!Number.isFinite(n)) return "¥0";
  return "¥" + n.toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function num(value: any, fallback = 0): number {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

export function shortDate(value?: string | null): string {
  if (!value) return "";
  const m = value.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return value;
  return `${Number(m[2])}月${Number(m[3])}日`;
}

export function dateRange(start?: string | null, days?: number): string {
  if (!start) return `${days || 0} 天`;
  try {
    const [y, m, d] = start.split("-").map(Number);
    const s = new Date(y, (m || 1) - 1, d || 1);
    const e = new Date(s.getTime() + Math.max((days || 1) - 1, 0) * 86400000);
    const fmt = (dt: Date) => `${dt.getMonth() + 1}月${dt.getDate()}日`;
    return `${y}年${fmt(s)} - ${fmt(e)}`;
  } catch {
    return start;
  }
}

export function dateTime(value?: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
}

export function relativeTime(value?: string | null): string {
  if (!value) return "";
  const d = new Date(value).getTime();
  if (Number.isNaN(d)) return "";
  const diff = Date.now() - d;
  if (diff < 60000) return "刚刚";
  if (diff < 3600000) return `${Math.floor(diff / 60000)} 分钟前`;
  if (diff < 86400000) return `${Math.floor(diff / 3600000)} 小时前`;
  if (diff < 86400000 * 7) return `${Math.floor(diff / 86400000)} 天前`;
  return dateTime(value);
}

export function weatherEmoji(icon?: string): string {
  switch (icon) {
    case "sun":
      return "☀️";
    case "sun-cloud":
      return "⛅";
    case "rain":
      return "🌧️";
    case "snow":
      return "❄️";
    case "storm":
      return "⛈️";
    case "fog":
      return "🌫️";
    default:
      return "☁️";
  }
}

export function itemIcon(type: string, meal?: string): string {
  if (type === "attraction") return "📍";
  if (type === "meal") return meal === "breakfast" ? "🥣" : meal === "lunch" ? "🍜" : "🍽️";
  if (type === "transport") return "🚇";
  return "☕";
}

export function scoreTone(score: number): string {
  if (score >= 8) return "score-good";
  if (score >= 6) return "score-mid";
  return "score-low";
}

export function errorMessage(err: any): string {
  return err?.message || "操作失败，请稍后重试";
}
