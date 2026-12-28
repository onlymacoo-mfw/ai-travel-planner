import React, { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ArrowRight, BadgeCheck, BrainCircuit, MapPinned, ShieldCheck, Sparkles } from "lucide-react";
import { LogoMark } from "../components/Logo";
import { get } from "../lib/api";
import { errorMessage } from "../lib/format";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";

export function Login() {
  const { user, login, register } = useAuth();
  const { toast } = useToast();
  const navigate = useNavigate();
  const location = useLocation() as any;
  const from = location.state?.from || "/";
  const [checking, setChecking] = useState(true);
  const [hasUsers, setHasUsers] = useState(true);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (user) navigate(from, { replace: true });
  }, [user, from, navigate]);

  useEffect(() => {
    try {
      const n = sessionStorage.getItem("atp_login_notice") || "";
      if (n) { setNotice(n); sessionStorage.removeItem("atp_login_notice"); }
    } catch { /* ignore */ }
    get<{ has_users: boolean }>("/api/auth/setup-status")
      .then((res) => {
        setHasUsers(res.has_users);
        setMode(res.has_users ? "login" : "register");
      })
      .catch((err) => setError(errorMessage(err)))
      .finally(() => setChecking(false));
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    if (!username.trim() || !password) { setError("请输入用户名和密码"); return; }
    if (mode === "register") {
      if (password.length < 8) { setError("密码至少 8 位，建议包含字母与数字"); return; }
      if (password !== confirm) { setError("两次输入的密码不一致"); return; }
    }
    setBusy(true);
    try {
      if (mode === "login") {
        await login(username.trim(), password);
      } else {
        await register({ username: username.trim(), password, display_name: displayName.trim() || undefined });
        toast(hasUsers ? "成员账号创建成功，已自动登录" : "管理员账号创建成功，欢迎使用", "success");
      }
      navigate(from, { replace: true });
    } catch (err: any) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-page">
      <section className="login-hero">
        <div className="login-hero-inner">
          <div className="login-brand">
            <LogoMark size={46} />
            <div>
              <div className="login-brand-name">AI 智能旅游规划</div>
              <div className="login-brand-sub">TravelMind · 决策级旅行助手</div>
            </div>
          </div>
          <h1>把旅行决策，交给一个<br /><span>会研究、会推理、会执行</span>的智能体</h1>
          <p className="login-lead">
            不是景点列表，也不是模板攻略。它会先理解你的预算、同行人与偏好，再结合目的地知识库、实时天气与路线服务，生成可选择、可编辑、能直接执行的旅行方案。
          </p>
          <div className="login-features">
            <div className="login-feature">
              <span className="lf-icon"><BadgeCheck size={19} /></span>
              <div><strong>真实优先</strong><p>信息分级与来源可追溯，未核实内容明确标注，不让 AI 编造票价与营业时间。</p></div>
            </div>
            <div className="login-feature">
              <span className="lf-icon"><BrainCircuit size={19} /></span>
              <div><strong>约束推理</strong><p>自动解析人数、天数、预算与忌好，按地理位置聚类，生成经典 / 本地深度 / 轻松高性价比三套方案。</p></div>
            </div>
            <div className="login-feature">
              <span className="lf-icon"><MapPinned size={19} /></span>
              <div><strong>动态执行</strong><p>AI 助手可真正改顺序、删景点、降预算、换交通、按天气调整；地图、预算、导出与手机同步一应俱全。</p></div>
            </div>
          </div>
          <div className="login-stats">
            <span><strong>10</strong> 座城市结构化知识库</span>
            <span><strong>3</strong> 套差异化方案对比</span>
            <span><strong>8</strong> 维路线与预算评分</span>
          </div>
        </div>
      </section>

      <section className="login-panel">
        <form className="login-card" onSubmit={submit}>
          <div className="login-card-badge"><Sparkles size={14} /> 本地桌面端 · Windows 10/11</div>
          <h2>{mode === "register" ? (hasUsers ? "创建成员账号" : "创建本地管理员账号") : "欢迎回来"}</h2>
          <p className="muted">
            {mode === "register"
              ? (hasUsers ? "新账号默认是普通成员，可创建和管理自己的行程与知识库。" : "这是第一次启动。首位注册用户将成为管理员，可配置模型、地图和系统设置。")
              : "登录后即可查看你的行程、预算与个人旅行知识库。"}
          </p>
          {notice && <div className="alert alert-info">{notice}</div>}
          {error && <div className="alert alert-error" role="alert">{error}</div>}

          {mode === "register" && (
            <label className="field">
              <span>昵称（可选）</span>
              <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="例如：小林" maxLength={40} autoComplete="nickname" />
            </label>
          )}
          <label className="field">
            <span>用户名</span>
            <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="2-32 位中文、字母、数字、下划线" autoComplete="username" autoFocus />
          </label>
          <label className="field">
            <span>密码</span>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder={mode === "register" ? "至少 8 位" : "请输入密码"} autoComplete={mode === "register" ? "new-password" : "current-password"} />
          </label>
          {mode === "register" && (
            <label className="field">
              <span>确认密码</span>
              <input type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} placeholder="再次输入密码" autoComplete="new-password" />
            </label>
          )}
          <button type="submit" className="btn btn-primary btn-lg btn-block" disabled={busy || checking}>
            {busy ? "请稍候…" : mode === "login" ? "登录" : "创建账号并进入"} <ArrowRight size={17} />
          </button>
          {checking ? (
            <p className="muted small center">正在检查本地服务…</p>
          ) : hasUsers ? (
            <p className="login-switch">
              {mode === "login" ? "还没有账号？" : "已有账号？"}
              <button type="button" className="link-btn" onClick={() => { setMode(mode === "login" ? "register" : "login"); setError(""); }}>
                {mode === "login" ? "创建成员账号" : "返回登录"}
              </button>
            </p>
          ) : (
            <p className="login-switch muted small">首次使用：首个账号自动成为管理员。</p>
          )}
          <div className="login-security"><ShieldCheck size={14} /> 密码使用 PBKDF2 加盐哈希保存；API Key 加密存储且不回传前端。</div>
        </form>
      </section>
    </div>
  );
}
