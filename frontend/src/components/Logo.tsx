export function LogoMark({ size = 36 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" role="img" aria-label="AI 智能旅游规划 Logo">
      <defs>
        <linearGradient id="atp-logo-grad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#0f766e" />
          <stop offset="55%" stopColor="#0e7490" />
          <stop offset="100%" stopColor="#2563eb" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="17" fill="url(#atp-logo-grad)" />
      <path d="M10 47c8.5-1.6 8-11.8 15.6-15.6 6.4-3.2 10.6 3.2 17.4-1.8 5.6-4.1 7.6-11.4 10-17.2" stroke="#ffffff" strokeOpacity="0.55" strokeWidth="3.4" fill="none" strokeLinecap="round" strokeDasharray="0.1 7" />
      <circle cx="11" cy="47" r="4" fill="#fde68a" />
      <circle cx="53" cy="12" r="4" fill="#fde68a" />
      <path d="M32 9.5c-7.6 0-13.2 5.7-13.2 13 0 9.7 13.2 22 13.2 22s13.2-12.3 13.2-22c0-7.3-5.6-13-13.2-13zm0 18a5 5 0 1 1 0-10 5 5 0 0 1 0 10z" fill="#ffffff" />
      <path d="M50 38l1.4 4.1 4.1 1.4-4.1 1.4L50 49l-1.4-4.1-4.1-1.4 4.1-1.4z" fill="#fde68a" />
    </svg>
  );
}

export function Logo({ collapsed = false, light = false }: { collapsed?: boolean; light?: boolean }) {
  return (
    <div className={`brand ${collapsed ? "brand-collapsed" : ""} ${light ? "brand-light" : ""}`}>
      <LogoMark size={38} />
      {!collapsed && (
        <div className="brand-text">
          <div className="brand-name">AI 智能旅游规划</div>
          <div className="brand-sub">TravelMind · 决策级旅行助手</div>
        </div>
      )}
    </div>
  );
}
