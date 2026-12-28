import { useEffect, useMemo, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  BookMarked, Cpu, Image, LayoutDashboard, LogOut, MapPinned, Menu, MessageSquareText, Moon, Mountain, Plus, Settings,
  Sparkles, Sun, Compass, X,
} from "lucide-react";
import { Logo } from "./Logo";
import { AssistantDrawer } from "./AssistantDrawer";
import { useAuth } from "../context/AuthContext";

const NAV_MAIN = [
  { to: "/", label: "工作台", icon: LayoutDashboard, end: true },
  { to: "/planner", label: "AI 智能规划", icon: Sparkles },
  { to: "/trips", label: "我的行程", icon: MapPinned },
  { to: "/destinations", label: "目的地研究", icon: Compass },
  { to: "/hiking", label: "徒步专题", icon: Mountain },
  { to: "/knowledge", label: "旅行知识库", icon: BookMarked },
  { to: "/assistant", label: "AI 助手", icon: MessageSquareText },
  { to: "/images", label: "图片工坊", icon: Image },
];
const NAV_ADMIN = [
  { to: "/models", label: "模型管理", icon: Cpu },
  { to: "/settings", label: "系统设置", icon: Settings },
];

const PAGE_TITLES: [string, string][] = [
  ["/planner", "AI 智能旅游规划"],
  ["/trips", "我的行程"],
  ["/destinations", "目的地研究"],
  ["/hiking", "全国徒步专题"],
  ["/knowledge", "个人旅行知识库"],
  ["/assistant", "AI 对话助手"],
  ["/images", "AI 图片工坊"],
  ["/models", "模型管理"],
  ["/settings", "系统设置"],
  ["/", "工作台"],
];

function useTheme() {
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    const saved = localStorage.getItem("atp_theme");
    if (saved === "dark" || saved === "light") return saved;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("atp_theme", theme);
  }, [theme]);
  return { theme, toggle: () => setTheme((t) => (t === "dark" ? "light" : "dark")) };
}

export function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const { theme, toggle } = useTheme();
  const [sidebarOpen, setSidebarOpen] = useState(false);

  useEffect(() => { setSidebarOpen(false); }, [location.pathname]);

  const title = useMemo(() => {
    if (location.pathname.startsWith("/trips/")) return "行程工作台";
    if (location.pathname.startsWith("/destinations/")) return "目的地档案";
    return PAGE_TITLES.find(([prefix]) => location.pathname === prefix) ?.[1] || "旅行工作台";
  }, [location.pathname]);

  const initials = (user?.display_name || user?.username || "旅").slice(0, 1).toUpperCase();

  const renderLink = (item: { to: string; label: string; icon: any; end?: boolean }) => {
    const Icon = item.icon;
    return (
      <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
        <Icon size={18} strokeWidth={2} />
        <span>{item.label}</span>
      </NavLink>
    );
  };

  return (
    <div className="app-shell">
      {sidebarOpen && <div className="sidebar-backdrop" onClick={() => setSidebarOpen(false)} />}
      <aside className={`sidebar ${sidebarOpen ? "open" : ""}`}>
        <div className="sidebar-head">
          <Logo />
          <button type="button" className="icon-btn sidebar-close" onClick={() => setSidebarOpen(false)} aria-label="关闭导航"><X size={18} /></button>
        </div>
        <nav className="sidebar-nav" aria-label="主导航">
          <div className="nav-group-label">旅行规划</div>
          {NAV_MAIN.map(renderLink)}
          <div className="nav-group-label">系统管理</div>
          {NAV_ADMIN.map(renderLink)}
        </nav>
        <div className="sidebar-foot">
          <div className="user-card">
            <div className="avatar">{initials}</div>
            <div className="user-meta">
              <div className="user-name">{user?.display_name || user?.username}</div>
              <div className="user-role">{user?.role === "admin" ? "管理员" : "成员"} · @{user?.username}</div>
            </div>
            <button type="button" className="icon-btn" onClick={() => { logout(); navigate("/login"); }} title="退出登录" aria-label="退出登录">
              <LogOut size={17} />
            </button>
          </div>
          <div className="sidebar-note">本地运行 · 数据保存在你的电脑</div>
        </div>
      </aside>

      <div className="main-wrap">
        <header className="topbar">
          <div className="topbar-left">
            <button type="button" className="icon-btn menu-btn" onClick={() => setSidebarOpen(true)} aria-label="打开导航"><Menu size={20} /></button>
            <div>
              <div className="topbar-title">{title}</div>
              <div className="topbar-sub">真实信息 · 深度推理 · 可执行路线</div>
            </div>
          </div>
          <div className="topbar-right">
            <button type="button" className="icon-btn" onClick={toggle} title={theme === "dark" ? "切换浅色模式" : "切换深色模式"} aria-label="切换主题">
              {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
            </button>
            <NavLink to="/planner" className="btn btn-primary btn-sm topbar-new"><Plus size={16} /> 新建行程</NavLink>
          </div>
        </header>
        <main className="main-content">
          <Outlet />
        </main>
      </div>
      <AssistantDrawer />
    </div>
  );
}
