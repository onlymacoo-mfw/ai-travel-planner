import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle, BadgeCheck, CheckCircle2, Cloud, DatabaseBackup, Download, Info, Loader2, LogOut, Plug, Puzzle, RefreshCw,
  Save, ScrollText, Server, ShieldCheck, SlidersHorizontal, Trash2, Upload, User as UserIcon, Users, Wifi,
} from "lucide-react";
import { downloadFile, get, post, put, del, api } from "../lib/api";
import { dateTime, errorMessage, relativeTime } from "../lib/format";
import type { User } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { useNavigate } from "react-router-dom";

type TabKey = "profile" | "services" | "sync" | "backup" | "users" | "plugins" | "logs" | "about";

const TABS: { key: TabKey; label: string; icon: any; admin?: boolean }[] = [
  { key: "profile", label: "个人账户", icon: UserIcon },
  { key: "services", label: "服务配置", icon: SlidersHorizontal, admin: true },
  { key: "sync", label: "云端同步", icon: Cloud, admin: true },
  { key: "backup", label: "数据备份", icon: DatabaseBackup, admin: true },
  { key: "users", label: "用户与权限", icon: Users, admin: true },
  { key: "plugins", label: "插件机制", icon: Puzzle, admin: true },
  { key: "logs", label: "日志与更新", icon: ScrollText, admin: true },
  { key: "about", label: "关于系统", icon: Info },
];

const EMPTY_SERVICES = {
  map_provider: "osm", tile_url: "https://tile.openstreetmap.de/{z}/{x}/{y}.png", amap_js_key: "", amap_web_key: "", amap_security_code: "",
  weather_provider: "open-meteo", amap_weather_key: "", search_provider: "baidu", tavily_key: "", serper_key: "", bocha_key: "",
  update_feed_url: "",
};

export function Settings() {
  const { user, setUser, logout } = useAuth();
  const { toast } = useToast();
  const navigate = useNavigate();
  const isAdmin = user?.role === "admin";
  const [tab, setTab] = useState<TabKey>("profile");
  const [sysInfo, setSysInfo] = useState<any>(null);

  // profile
  const [displayName, setDisplayName] = useState(user?.display_name || "");
  const [pwForm, setPwForm] = useState({ old_password: "", new_password: "", confirm: "" });
  const [profileBusy, setProfileBusy] = useState("");

  // services / sync
  const [servicesMeta, setServicesMeta] = useState<any>(null);
  const [svc, setSvc] = useState({ ...EMPTY_SERVICES });
  const [sync, setSync] = useState({ enabled: false, webdav_url: "", username: "", auth_value: "", remote_path: "/aitravelplanner/backup.atpsync", passphrase: "" });
  const [svcBusy, setSvcBusy] = useState("");
  const [syncBusy, setSyncBusy] = useState("");
  const [syncResult, setSyncResult] = useState<any>(null);

  // backup
  const [backups, setBackups] = useState<any[]>([]);
  const [backupPass, setBackupPass] = useState("");
  const [backupBusy, setBackupBusy] = useState("");
  const [restoreFile, setRestoreFile] = useState<File | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  // users
  const [users, setUsers] = useState<User[]>([]);
  const [usersBusy, setUsersBusy] = useState("");

  // plugins
  const [plugins, setPlugins] = useState<any[]>([]);
  const [pluginBusy, setPluginBusy] = useState("");

  // logs / update
  const [logLines, setLogLines] = useState<string[]>([]);
  const [logsLoading, setLogsLoading] = useState(false);
  const [updateInfo, setUpdateInfo] = useState<any>(null);
  const [updateLoading, setUpdateLoading] = useState(false);

  const fetchSysInfo = useCallback(async () => { try { setSysInfo(await get("/api/system/info")); } catch { /* ignore */ } }, []);

  const fetchServices = useCallback(async () => {
    if (!isAdmin) return;
    try {
      const meta = await get<any>("/api/settings/services");
      setServicesMeta(meta);
      setSvc({
        ...EMPTY_SERVICES,
        map_provider: meta.map?.provider || "osm", tile_url: meta.map?.tile_url || EMPTY_SERVICES.tile_url, amap_js_key: meta.map?.amap_js_key || "",
        weather_provider: meta.weather?.provider || "open-meteo", search_provider: meta.search?.provider || "baidu",
        update_feed_url: meta.general?.update_feed_url || "",
      });
      setSync((s) => ({
        ...s, enabled: Boolean(meta.sync?.enabled), webdav_url: meta.sync?.webdav_url || "", username: meta.sync?.username || "",
        remote_path: meta.sync?.remote_path || "/aitravelplanner/backup.atpsync", auth_value: "",
      }));
    } catch (err: any) { toast(errorMessage(err), "error"); }
  }, [isAdmin, toast]);

  const fetchBackups = useCallback(async () => { if (!isAdmin) return; try { const r = await get<{ backups: any[] }>("/api/system/backups"); setBackups(r.backups || []); } catch { /* ignore */ } }, [isAdmin]);
  const fetchUsers = useCallback(async () => { if (!isAdmin) return; try { const r = await get<{ users: User[] }>("/api/users"); setUsers(r.users || []); } catch { /* ignore */ } }, [isAdmin]);
  const fetchPlugins = useCallback(async () => { if (!isAdmin) return; try { const r = await get<{ plugins: any[] }>("/api/plugins"); setPlugins(r.plugins || []); } catch { /* ignore */ } }, [isAdmin]);
  const fetchLogs = useCallback(async () => {
    if (!isAdmin) return;
    setLogsLoading(true);
    try { const r = await get<{ lines: string[] }>("/api/system/logs?lines=300"); setLogLines(r.lines || []); } catch (err: any) { toast(errorMessage(err), "error"); } finally { setLogsLoading(false); }
  }, [isAdmin, toast]);

  useEffect(() => { fetchSysInfo(); fetchServices(); }, [fetchSysInfo, fetchServices]);
  useEffect(() => { if (!isAdmin && !TABS.find((t) => t.key === tab)?.admin) return; if (!isAdmin) setTab("profile"); }, [isAdmin, tab]);
  useEffect(() => {
    if (!isAdmin) return;
    if (tab === "backup") fetchBackups();
    if (tab === "users") fetchUsers();
    if (tab === "plugins") fetchPlugins();
    if (tab === "logs") fetchLogs();
  }, [tab, isAdmin, fetchBackups, fetchUsers, fetchPlugins, fetchLogs]);

  const visibleTabs = TABS.filter((t) => !t.admin || isAdmin);

  // ---- profile actions ----
  const saveProfile = async () => {
    setProfileBusy("profile");
    try {
      const r = await put<{ user: User }>("/api/auth/profile", { display_name: displayName.trim() });
      setUser(r.user);
      toast("昵称已更新", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setProfileBusy(""); }
  };
  const changePassword = async () => {
    if (pwForm.new_password.length < 8) { toast("新密码至少 8 位", "info"); return; }
    if (pwForm.new_password !== pwForm.confirm) { toast("两次输入的新密码不一致", "info"); return; }
    setProfileBusy("pw");
    try {
      await post("/api/auth/change-password", { old_password: pwForm.old_password, new_password: pwForm.new_password });
      setPwForm({ old_password: "", new_password: "", confirm: "" });
      toast("密码已修改", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setProfileBusy(""); }
  };

  // ---- services ----
  const saveServices = async () => {
    setSvcBusy("save");
    try {
      const patch: any = {
        map: { provider: svc.map_provider, tile_url: svc.tile_url.trim(), amap_js_key: svc.amap_js_key.trim() },
        weather: { provider: svc.weather_provider },
        search: { provider: svc.search_provider },
        general: { update_feed_url: svc.update_feed_url.trim() },
      };
      if (svc.amap_web_key.trim()) patch.map.amap_web_key = svc.amap_web_key.trim();
      if (svc.amap_security_code.trim()) patch.map.amap_security_code = svc.amap_security_code.trim();
      if (svc.amap_weather_key.trim()) patch.weather.amap_weather_key = svc.amap_weather_key.trim();
      if (svc.tavily_key.trim()) patch.search.tavily_key = svc.tavily_key.trim();
      if (svc.serper_key.trim()) patch.search.serper_key = svc.serper_key.trim();
      if (svc.bocha_key.trim()) patch.search.bocha_key = svc.bocha_key.trim();
      const meta = await put<any>("/api/settings/services", patch);
      setServicesMeta(meta);
      setSvc((f) => ({ ...f, amap_web_key: "", amap_security_code: "", amap_weather_key: "", tavily_key: "", serper_key: "", bocha_key: "" }));
      toast("服务配置已保存，新请求立即生效", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setSvcBusy(""); }
  };

  // ---- sync ----
  const saveSync = async (): Promise<boolean> => {
    setSyncBusy("save");
    try {
      const patch: any = { enabled: sync.enabled, webdav_url: sync.webdav_url.trim(), username: sync.username.trim(), remote_path: sync.remote_path.trim() };
      if (sync.auth_value.trim()) patch.auth_value = sync.auth_value.trim();
      const meta = await put<any>("/api/settings/services", { sync: patch });
      setServicesMeta(meta);
      setSync((s) => ({ ...s, auth_value: "" }));
      toast("云端同步配置已保存", "success");
      return true;
    } catch (err: any) { toast(errorMessage(err), "error"); return false; }
    finally { setSyncBusy(""); }
  };
  const syncAction = async (kind: "test" | "upload" | "download") => {
    setSyncBusy(kind);
    setSyncResult(null);
    try {
      if (kind !== "test" && !(await saveSync())) return;
      if (kind === "download" && !window.confirm("从云端下载并恢复会覆盖本机当前数据（会先自动创建一份本地安全备份）。确认继续？")) return;
      const body = sync.passphrase.trim() ? { passphrase: sync.passphrase.trim() } : {};
      if (kind === "test") setSyncResult(await post("/api/sync/test", {}));
      if (kind === "upload") setSyncResult(await post("/api/sync/upload", body));
      if (kind === "download") {
        const res = await post<any>("/api/sync/download", body);
        setSyncResult(res);
        toast("云端数据已下载并恢复，请重新登录", "success");
        window.setTimeout(() => { logout("已从云端恢复数据，请重新登录。"); navigate("/login"); }, 1200);
        return;
      }
      if (kind === "upload") { await fetchServices(); }
      toast(kind === "test" ? "WebDAV 连接测试通过" : "已加密上传到云端", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); setSyncResult({ ok: false, message: errorMessage(err) }); }
    finally { setSyncBusy(""); }
  };

  // ---- backup ----
  const createBackup = async () => {
    if (backupPass.length < 6) { toast("请设置至少 6 位的备份加密口令", "info"); return; }
    setBackupBusy("create");
    try {
      const res = await post<any>("/api/system/backups", { passphrase: backupPass });
      await fetchBackups();
      toast(`加密备份已创建：${res.filename}（${(res.size_bytes / 1024).toFixed(0)} KB）`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBackupBusy(""); }
  };
  const downloadBackup = async (filename: string) => {
    try { await downloadFile(`/api/system/backups/${filename}/download`, filename); } catch (err: any) { toast(errorMessage(err), "error"); }
  };
  const deleteBackup = async (filename: string) => {
    if (!window.confirm(`确认删除备份文件 ${filename}？`)) return;
    try { await del(`/api/system/backups/${filename}`); await fetchBackups(); toast("备份已删除", "success"); } catch (err: any) { toast(errorMessage(err), "error"); }
  };
  const restoreLocalBackup = async (filename: string) => {
    if (backupPass.length < 6) { toast("请输入该备份的加密口令", "info"); return; }
    if (!window.confirm("从本地备份恢复会覆盖当前全部数据（会先自动生成一份安全备份）。确认继续？")) return;
    setBackupBusy(`restore-${filename}`);
    try {
      const res = await post<any>("/api/system/backups/restore-local", { filename, passphrase: backupPass });
      toast(res.note || "数据已恢复，请重新登录", "success");
      window.setTimeout(() => { logout("数据已从本地备份恢复，请重新登录。"); navigate("/login"); }, 1000);
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBackupBusy(""); }
  };
  const restoreFromFile = async () => {
    if (!restoreFile) { toast("请选择 .atpbak 备份文件", "info"); return; }
    if (backupPass.length < 6) { toast("请输入备份加密口令", "info"); return; }
    if (!window.confirm("从上传的备份文件恢复会覆盖当前全部数据（会先自动生成一份安全备份）。确认继续？")) return;
    setBackupBusy("restore-file");
    try {
      const fd = new FormData();
      fd.append("file", restoreFile);
      fd.append("passphrase", backupPass);
      const res = await api<any>("/api/system/backups/restore", { method: "POST", formData: fd });
      toast(res.note || "数据已恢复，请重新登录", "success");
      window.setTimeout(() => { logout("数据已从备份文件恢复，请重新登录。"); navigate("/login"); }, 1000);
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBackupBusy(""); }
  };

  // ---- users ----
  const updateUserRow = async (u: User, patch: Partial<User>) => {
    setUsersBusy(`u-${u.id}`);
    try {
      const res = await put<{ user: User }>(`/api/users/${u.id}`, patch);
      setUsers((prev) => prev.map((x) => x.id === u.id ? res.user : x));
      toast(`已更新用户 ${u.username}`, "success");
      if (u.id === user?.id) { setUser(res.user); }
    } catch (err: any) { toast(errorMessage(err), "error"); await fetchUsers(); } finally { setUsersBusy(""); }
  };

  // ---- plugins ----
  const togglePlugin = async (p: any) => {
    setPluginBusy(p.id);
    try {
      const res = await put<{ plugins: any[] }>(`/api/plugins/${p.id}`, { enabled: !p.enabled });
      setPlugins(res.plugins || []);
      toast(!p.enabled ? `已启用插件「${p.name}」，下次生成攻略会自动追加打包清单` : `已停用插件「${p.name}」`, "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setPluginBusy(""); }
  };

  // ---- update ----
  const checkUpdate = async () => {
    setUpdateLoading(true);
    try { setUpdateInfo(await get("/api/system/update-check")); } catch (err: any) { toast(errorMessage(err), "error"); setUpdateInfo({ configured: true, error: errorMessage(err) }); } finally { setUpdateLoading(false); }
  };

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>系统设置中心</h1>
          <p>管理账户、地图/天气/搜索服务、云端同步、加密备份、用户权限、插件、日志与版本更新。</p>
        </div>
      </div>

      <div className="settings-layout">
        <nav className="settings-nav" aria-label="设置分类">
          {visibleTabs.map((t) => {
            const Icon = t.icon;
            return <button key={t.key} type="button" className={tab === t.key ? "active" : ""} onClick={() => setTab(t.key)}><Icon size={16} /> {t.label}</button>;
          })}
        </nav>

        <div className="section-card settings-panel">
          {tab === "profile" && (
            <>
              <h3>个人账户</h3>
              <p className="panel-desc">当前账号：@{user?.username} · {isAdmin ? "管理员（可配置模型与系统服务）" : "普通成员（可创建行程、知识库与协作）"}</p>
              <div className="settings-section">
                <h4>基本资料</h4>
                <div className="form-grid">
                  <label className="field"><span>用户名（不可修改）</span><input value={user?.username || ""} disabled /></label>
                  <label className="field"><span>显示昵称</span><input value={displayName} onChange={(e) => setDisplayName(e.target.value)} maxLength={40} /></label>
                </div>
                <button type="button" className="btn btn-primary" onClick={saveProfile} disabled={profileBusy === "profile"}>{profileBusy === "profile" ? <Loader2 size={14} className="spin" /> : <Save size={14} />} 保存资料</button>
              </div>
              <div className="settings-section">
                <h4>修改密码</h4>
                <div className="form-grid-3">
                  <label className="field"><span>原密码</span><input type="password" value={pwForm.old_password} onChange={(e) => setPwForm((f) => ({ ...f, old_password: e.target.value }))} autoComplete="current-password" /></label>
                  <label className="field"><span>新密码（至少 8 位）</span><input type="password" value={pwForm.new_password} onChange={(e) => setPwForm((f) => ({ ...f, new_password: e.target.value }))} autoComplete="new-password" /></label>
                  <label className="field"><span>确认新密码</span><input type="password" value={pwForm.confirm} onChange={(e) => setPwForm((f) => ({ ...f, confirm: e.target.value }))} autoComplete="new-password" /></label>
                </div>
                <button type="button" className="btn" onClick={changePassword} disabled={profileBusy === "pw" || !pwForm.old_password || !pwForm.new_password}>{profileBusy === "pw" ? <Loader2 size={14} className="spin" /> : <ShieldCheck size={14} />} 修改密码</button>
              </div>
            </>
          )}

          {tab === "services" && isAdmin && (
            <>
              <h3>服务配置</h3>
              <p className="panel-desc">配置地图、天气与联网检索服务。密钥类字段保存后只显示“已保存”，不会回传明文；留空表示保持原值。</p>
              <div className="settings-section">
                <h4><SlidersHorizontal size={15} /> 地图与路线服务</h4>
                <div className="form-grid">
                  <label className="field"><span>地图方案</span>
                    <select value={svc.map_provider} onChange={(e) => setSvc((f) => ({ ...f, map_provider: e.target.value }))}><option value="osm">OpenStreetMap 瓦片 + OSRM（默认，无需 Key）</option><option value="amap">高德地图增强（需 Web 服务 Key）</option></select>
                  </label>
                  <label className="field"><span>地图瓦片 URL 模板</span><input value={svc.tile_url} onChange={(e) => setSvc((f) => ({ ...f, tile_url: e.target.value }))} placeholder="https://tile.openstreetmap.de/{z}/{x}/{y}.png" /></label>
                </div>
                <div className="form-grid-3">
                  <label className="field"><span>高德 Web 服务 Key（用于公交/地铁路线规划）</span><input type="password" value={svc.amap_web_key} onChange={(e) => setSvc((f) => ({ ...f, amap_web_key: e.target.value }))} placeholder={servicesMeta?.map?.has_amap_web_key ? `已保存 ${servicesMeta.map.amap_web_key_masked || ""}，留空保持` : "未配置（公交/地铁将使用里程估算）"} autoComplete="new-password" /></label>
                  <label className="field"><span>高德 JavaScript API Key（可选）</span><input value={svc.amap_js_key} onChange={(e) => setSvc((f) => ({ ...f, amap_js_key: e.target.value }))} placeholder="用于后续高德 JS 地图扩展" /></label>
                  <label className="field"><span>高德安全密钥 securityJsCode（可选）</span><input type="password" value={svc.amap_security_code} onChange={(e) => setSvc((f) => ({ ...f, amap_security_code: e.target.value }))} placeholder={servicesMeta?.map?.has_amap_security_code ? "已保存，留空保持" : "未配置"} autoComplete="new-password" /></label>
                </div>
                <p className="small muted">步行/骑行/自驾/打车使用 OSRM 开源路径规划；提供高德 Web 服务 Key 后，公交/地铁路线将优先调用高德公交规划 API（失败自动回退估算）。</p>
                {servicesMeta?.map?.provider === "amap" && !servicesMeta?.map?.has_amap_web_key && <div className="alert alert-warn mt-8">已选择高德增强但未配置 Web 服务 Key，公交/地铁仍会使用估算。</div>}
              </div>
              <div className="settings-section">
                <h4><Wifi size={15} /> 天气服务</h4>
                <div className="form-grid">
                  <label className="field"><span>天气服务商</span>
                    <select value={svc.weather_provider} onChange={(e) => setSvc((f) => ({ ...f, weather_provider: e.target.value }))}><option value="open-meteo">Open-Meteo（默认，无需 Key，未来 15 天）</option><option value="amap">高德天气（需 Key，约 4 天预报）</option></select>
                  </label>
                  <label className="field"><span>高德天气 Key（可选）</span><input type="password" value={svc.amap_weather_key} onChange={(e) => setSvc((f) => ({ ...f, amap_weather_key: e.target.value }))} placeholder={servicesMeta?.weather?.has_amap_weather_key ? "已保存，留空保持" : "选择高德天气时填写"} autoComplete="new-password" /></label>
                </div>
              </div>
              <div className="settings-section">
                <h4><Server size={15} /> 联网检索服务（目的地研究）</h4>
                <div className="form-grid">
                  <label className="field"><span>检索服务商</span>
                    <select value={svc.search_provider} onChange={(e) => setSvc((f) => ({ ...f, search_provider: e.target.value }))}>
                      <option value="baidu">百度网页搜索（默认，无需 Key，中文结果相关度高）</option><option value="so360">360 搜索（备用，无需 Key；高频访问可能触发验证）</option><option value="bing_rss">Bing RSS（备用，无需 Key；复杂中文查询可能泛化）</option><option value="tavily">Tavily（需 API Key，推荐生产使用）</option><option value="serper">Serper / Google（需 API Key）</option><option value="bocha">博查 Web Search（需 API Key）</option>
                    </select>
                  </label>
                  <div />
                  <label className="field"><span>Tavily API Key</span><input type="password" value={svc.tavily_key} onChange={(e) => setSvc((f) => ({ ...f, tavily_key: e.target.value }))} placeholder={servicesMeta?.search?.has_tavily_key ? "已保存，留空保持" : "选择 Tavily 时填写"} autoComplete="new-password" /></label>
                  <label className="field"><span>Serper API Key</span><input type="password" value={svc.serper_key} onChange={(e) => setSvc((f) => ({ ...f, serper_key: e.target.value }))} placeholder={servicesMeta?.search?.has_serper_key ? "已保存，留空保持" : "选择 Serper 时填写"} autoComplete="new-password" /></label>
                  <label className="field"><span>博查 API Key</span><input type="password" value={svc.bocha_key} onChange={(e) => setSvc((f) => ({ ...f, bocha_key: e.target.value }))} placeholder={servicesMeta?.search?.has_bocha_key ? "已保存，留空保持" : "选择博查时填写"} autoComplete="new-password" /></label>
                </div>
                <p className="small muted">若所选检索服务失败或未配置 Key，目的地研究会自动回退到备用检索（百度 / 360 / Bing RSS）并在结果中提示。公共搜索引擎可能限流或改版；正式使用建议配置 Tavily / Serper / 博查等带 Key 的搜索服务。</p>
              </div>
              <div className="settings-section">
                <h4><RefreshCw size={15} /> 版本更新源（可选）</h4>
                <label className="field"><span>更新清单 URL（返回 JSON：version / notes / download_url）</span><input value={svc.update_feed_url} onChange={(e) => setSvc((f) => ({ ...f, update_feed_url: e.target.value }))} placeholder="例如 https://你的域名/aitravelplanner-update.json" /><span className="hint">仅允许公网 http/https 地址；留空时“检查更新”会提示未配置更新源，不会伪造更新。</span></label>
              </div>
              <button type="button" className="btn btn-primary" onClick={saveServices} disabled={svcBusy === "save"}>{svcBusy === "save" ? <Loader2 size={14} className="spin" /> : <Save size={14} />} 保存服务配置</button>
            </>
          )}

          {tab === "sync" && isAdmin && (
            <>
              <h3>云端数据同步</h3>
              <p className="panel-desc">通过标准 WebDAV（坚果云、Nextcloud、群晖等）同步加密快照。上传前会用口令加密整个数据库与上传文件，云端只保存密文；下载恢复前会先自动备份本机数据。</p>
              <div className="settings-section">
                <div className="row-between mb-12">
                  <div><strong>启用云端同步配置</strong><div className="small muted">关闭时仍可手动测试/上传/下载；开启后便于在设置页查看同步状态。</div></div>
                  <label className="switch"><input type="checkbox" checked={sync.enabled} onChange={(e) => setSync((s) => ({ ...s, enabled: e.target.checked }))} /><span className="switch-slider" /></label>
                </div>
                <div className="form-grid">
                  <label className="field"><span>WebDAV 服务地址</span><input value={sync.webdav_url} onChange={(e) => setSync((s) => ({ ...s, webdav_url: e.target.value }))} placeholder="例如 https://dav.jianguoyun.com/dav/" /><span className="hint">必须为公网 http/https 地址；坚果云使用“应用密码”，不要填写登录密码。</span></label>
                  <label className="field"><span>用户名 / 账号</span><input value={sync.username} onChange={(e) => setSync((s) => ({ ...s, username: e.target.value }))} placeholder="WebDAV 用户名" autoComplete="off" /></label>
                  <label className="field"><span>WebDAV 密码 / 应用密码</span><input type="password" value={sync.auth_value} onChange={(e) => setSync((s) => ({ ...s, auth_value: e.target.value }))} placeholder={servicesMeta?.sync?.has_auth_value ? "已保存，留空保持不变" : "应用密码或授权码"} autoComplete="new-password" /><span className="hint">同时作为默认的备份加密口令来源，云端无法读取明文。</span></label>
                  <label className="field"><span>远程文件路径</span><input value={sync.remote_path} onChange={(e) => setSync((s) => ({ ...s, remote_path: e.target.value }))} placeholder="/aitravelplanner/backup.atpsync" /></label>
                </div>
                <label className="field"><span>本次操作使用的加密口令（可选，至少 6 位；留空则使用 WebDAV 密码）</span><input type="password" value={sync.passphrase} onChange={(e) => setSync((s) => ({ ...s, passphrase: e.target.value }))} placeholder="建议填写独立口令；多台设备需保持一致" autoComplete="new-password" /></label>
                <div className="form-actions">
                  <button type="button" className="btn" onClick={saveSync} disabled={Boolean(syncBusy)}>{syncBusy === "save" ? <Loader2 size={14} className="spin" /> : <Save size={14} />} 保存同步配置</button>
                  <button type="button" className="btn" onClick={() => syncAction("test")} disabled={Boolean(syncBusy)}>{syncBusy === "test" ? <Loader2 size={14} className="spin" /> : <Wifi size={14} />} 测试连接</button>
                  <button type="button" className="btn btn-primary" onClick={() => syncAction("upload")} disabled={Boolean(syncBusy)}>{syncBusy === "upload" ? <Loader2 size={14} className="spin" /> : <Upload size={14} />} 上传本地数据到云端</button>
                  <button type="button" className="btn" onClick={() => syncAction("download")} disabled={Boolean(syncBusy)}>{syncBusy === "download" ? <Loader2 size={14} className="spin" /> : <Download size={14} />} 从云端下载并恢复</button>
                </div>
                {syncResult && (
                  <div className={`alert mt-12 ${syncResult.ok === false ? "alert-error" : "alert-ok"}`} style={{ marginBottom: 0 }}>
                    {syncResult.ok === false ? <AlertCircle size={14} style={{ verticalAlign: "-2px" }} /> : <CheckCircle2 size={14} style={{ verticalAlign: "-2px" }} />} {syncResult.message || (syncResult.direction === "upload" ? "上传成功" : syncResult.direction === "download" ? "恢复成功" : "连接成功")}
                    {syncResult.remote_url && <div className="tiny muted mt-4">{syncResult.remote_url}</div>}
                  </div>
                )}
                <p className="small muted mt-12">上次同步时间：{servicesMeta?.sync?.last_sync_at ? dateTime(servicesMeta.sync.last_sync_at) : "尚未同步"}。多设备同步策略为“整库快照覆盖”：下载端会先自动备份当前数据，再替换为云端版本，请确认后再操作。</p>
              </div>
            </>
          )}

          {tab === "backup" && isAdmin && (
            <>
              <h3>本地数据备份与恢复</h3>
              <p className="panel-desc">备份内容包含 SQLite 数据库、上传/生成图片与加密密钥，使用你设置的口令进行 AES 级加密（Fernet + PBKDF2 60 万次迭代）。口令遗失无法恢复。</p>
              <div className="settings-section">
                <h4><DatabaseBackup size={15} /> 创建加密备份</h4>
                <div className="row gap-8 wrap">
                  <input style={{ maxWidth: 300 }} type="password" value={backupPass} onChange={(e) => setBackupPass(e.target.value)} placeholder="设置备份加密口令（至少 6 位）" autoComplete="new-password" />
                  <button type="button" className="btn btn-primary" onClick={createBackup} disabled={backupBusy === "create"}>{backupBusy === "create" ? <Loader2 size={14} className="spin" /> : <Save size={14} />} 创建加密备份</button>
                  <button type="button" className="btn" onClick={fetchBackups}><RefreshCw size={14} /> 刷新列表</button>
                </div>
                <p className="small muted mt-8">本地备份保存在数据目录的 backups 文件夹中，可从列表下载后拷贝到 U 盘或网盘保存。</p>
              </div>
              <div className="settings-section">
                <h4><Download size={15} /> 本地备份列表（{backups.length}）</h4>
                {backups.length === 0 ? <p className="small muted">还没有本地备份。</p> : backups.map((b) => (
                  <div key={b.filename} className="backup-row">
                    <div><strong className="small">{b.filename}</strong><div className="tiny muted">{(b.size_bytes / 1024).toFixed(0)} KB · {relativeTime(b.modified_at)} · {dateTime(b.modified_at)}</div></div>
                    <div className="row gap-6 wrap">
                      <button type="button" className="btn btn-sm" onClick={() => downloadBackup(b.filename)}><Download size={13} /> 下载</button>
                      <button type="button" className="btn btn-sm btn-soft" onClick={() => restoreLocalBackup(b.filename)} disabled={Boolean(backupBusy)}>{backupBusy === `restore-${b.filename}` ? <Loader2 size={13} className="spin" /> : <Upload size={13} />} 恢复此备份</button>
                      <button type="button" className="btn btn-sm btn-ghost" onClick={() => deleteBackup(b.filename)} aria-label="删除备份"><Trash2 size={14} /></button>
                    </div>
                  </div>
                ))}
              </div>
              <div className="settings-section">
                <h4><Upload size={15} /> 从备份文件恢复（换机/迁移）</h4>
                <div className="row gap-8 wrap">
                  <input ref={fileRef} type="file" accept=".atpbak,application/octet-stream" style={{ display: "none" }} onChange={(e) => setRestoreFile(e.target.files?.[0] || null)} />
                  <button type="button" className="btn" onClick={() => fileRef.current?.click()}><Upload size={14} /> {restoreFile ? restoreFile.name : "选择 .atpbak 备份文件"}</button>
                  <button type="button" className="btn btn-outline-danger" onClick={restoreFromFile} disabled={!restoreFile || backupBusy === "restore-file"}>{backupBusy === "restore-file" ? <Loader2 size={14} className="spin" /> : <DatabaseBackup size={14} />} 恢复上传的备份</button>
                </div>
                <p className="small muted mt-8">恢复会覆盖当前数据库与上传文件（上传前会自动保留一份安全备份，口令为上方输入的备份口令）。恢复后需要重新登录。</p>
              </div>
            </>
          )}

          {tab === "users" && isAdmin && (
            <>
              <h3>用户与权限管理</h3>
              <p className="panel-desc">首次注册账号为管理员；后续注册为普通成员。成员可创建自己的行程、知识库并接受他人协作邀请；管理员额外可配置模型、服务与系统设置。</p>
              <div className="compare-table-wrap" style={{ marginTop: 0 }}>
                <table className="data-table">
                  <thead><tr><th>ID</th><th>用户名</th><th>显示昵称</th><th>角色</th><th>状态</th><th>创建时间</th><th>操作</th></tr></thead>
                  <tbody>
                    {users.map((u) => <UserRow key={u.id} u={u} isSelf={u.id === user?.id} busy={usersBusy === `u-${u.id}`} onSave={updateUserRow} />)}
                  </tbody>
                </table>
              </div>
              <p className="small muted mt-12">为避免锁死系统，不能停用或降级当前登录的管理员，也不能停用/降级最后一个活跃管理员。成员注册入口在登录页“创建成员账号”。</p>
            </>
          )}

          {tab === "plugins" && isAdmin && (
            <>
              <h3>插件机制</h3>
              <p className="panel-desc">V1.0 提供可用的规划后置钩子插件（智能打包清单），并预留酒店预订、机票/火车票查询、餐饮预订等扩展位。自定义插件可通过数据目录下 plugins/*.json 声明清单，但不会执行未签名代码。</p>
              {plugins.map((p) => (
                <div key={p.id} className={`plugin-card ${p.status === "reserved" ? "reserved" : ""}`}>
                  <div className="row gap-12" style={{ alignItems: "flex-start" }}>
                    <span className="quick-link-icon" style={{ background: p.status === "available" ? "var(--primary-soft)" : "var(--surface-3)", color: p.status === "available" ? "var(--primary-text)" : "var(--muted)" }}><Puzzle size={18} /></span>
                    <div>
                      <div className="row gap-8 wrap"><strong>{p.name}</strong><span className="badge badge-gray">v{p.version}</span><span className={`badge ${p.status === "available" ? "badge-teal" : "badge-gray"}`}>{p.status === "available" ? "可用" : p.status === "reserved" ? "预留扩展位" : "外部清单（仅展示）"}</span>{p.enabled && <span className="badge badge-green">已启用</span>}</div>
                      <p className="small muted mt-4">{p.description}</p>
                      <div className="tiny muted mt-4">钩子位：{p.slot}</div>
                    </div>
                  </div>
                  {p.toggleable ? (
                    <label className="switch" title={p.enabled ? "已启用" : "未启用"}>
                      <input type="checkbox" checked={p.enabled} onChange={() => togglePlugin(p)} disabled={pluginBusy === p.id} aria-label={`启用或停用 ${p.name}`} />
                      <span className="switch-slider" />
                    </label>
                  ) : <span className="badge badge-gray">不可启用</span>}
                </div>
              ))}
              <p className="small muted mt-8">启用“智能打包清单”后，下一次生成的攻略会在注意事项中自动追加按天数、天气与同行人定制的打包清单，并随导出与分享一起呈现。</p>
            </>
          )}

          {tab === "logs" && isAdmin && (
            <>
              <h3>日志管理与版本更新</h3>
              <p className="panel-desc">查看脱敏后的本地运行日志（API Key 模式已自动掩码），并检查你配置的更新源是否发布新版本。</p>
              <div className="settings-section">
                <h4><ScrollText size={15} /> 运行日志（最近 300 行）</h4>
                <div className="row gap-8 mb-12 wrap">
                  <button type="button" className="btn btn-sm" onClick={fetchLogs} disabled={logsLoading}>{logsLoading ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />} 刷新日志</button>
                  <span className="tiny muted">日志文件：数据目录/logs/app.log（自动轮转，单文件 2MB × 4）</span>
                </div>
                <div className="log-viewer">{logsLoading ? "正在读取日志…" : logLines.length === 0 ? "暂无日志" : logLines.join("\n")}</div>
              </div>
              <div className="settings-section">
                <h4><RefreshCw size={15} /> 检查更新</h4>
                <div className="row gap-8 wrap">
                  <button type="button" className="btn btn-primary" onClick={checkUpdate} disabled={updateLoading}>{updateLoading ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />} 检查更新</button>
                  <span className="small muted">当前版本：{sysInfo?.version || "1.0.0"}</span>
                </div>
                {updateInfo && (
                  <div className={`alert mt-12 ${updateInfo.error ? "alert-error" : updateInfo.has_update ? "alert-ok" : "alert-info"}`} style={{ marginBottom: 0 }}>
                    {updateInfo.error ? updateInfo.error : <>{updateInfo.message}{updateInfo.notes && <div className="small mt-4">{updateInfo.notes}</div>}{updateInfo.download_url && updateInfo.has_update && <div className="mt-8"><a className="btn btn-sm btn-primary" href={updateInfo.download_url} target="_blank" rel="noreferrer">打开下载页面</a></div>}</>}
                  </div>
                )}
                <p className="small muted mt-8">未配置更新源时不会联网检查；正式升级步骤见项目文档《后续版本升级说明》。</p>
              </div>
            </>
          )}

          {tab === "about" && (
            <>
              <h3>关于系统</h3>
              <p className="panel-desc">AI 智能旅游规划与决策系统（TravelMind）V1.0 · 本地桌面应用 + 手机扫码访问。</p>
              <div className="about-grid">
                <div className="about-item"><b>应用版本</b>{sysInfo?.version || "1.0.0"}</div>
                <div className="about-item"><b>运行环境</b>{sysInfo?.platform || "Windows"}</div>
                <div className="about-item"><b>数据目录</b>{sysInfo?.data_dir || "—"}</div>
                <div className="about-item"><b>数据库大小</b>{sysInfo ? `${((sysInfo.db_size_bytes || 0) / 1024).toFixed(1)} KB` : "—"} · 上传文件 {sysInfo?.upload_files ?? 0} 个</div>
                <div className="about-item"><b>服务启动时间</b>{sysInfo?.started_at ? dateTime(sysInfo.started_at) : "—"}</div>
                <div className="about-item"><b>Python 版本</b>{sysInfo?.python || "—"}</div>
              </div>
              <div className="settings-section mt-16">
                <h4><Wifi size={15} /> 局域网与手机访问</h4>
                <p className="small" style={{ lineHeight: 1.8 }}>
                  本机地址：<code>{sysInfo?.network?.localhost_url || "http://127.0.0.1:8765"}</code><br />
                  手机访问地址：{(sysInfo?.network?.lan_urls || []).length ? sysInfo.network.lan_urls.map((u: string) => <code key={u} style={{ marginRight: 8 }}>{u}</code>) : "未检测到局域网 IP"}
                </p>
                <p className="small muted mt-8">{sysInfo?.network?.mobile_hint || "手机与电脑需连接同一 Wi-Fi。"} 首次启动若弹出 Windows 防火墙提示，请允许“专用网络”访问，否则手机无法连接。</p>
              </div>
              <div className="settings-section">
                <h4><Info size={15} /> 接口文档与数据安全</h4>
                <p className="small muted" style={{ lineHeight: 1.8 }}>后端 OpenAPI 文档：<a className="text-link" href="/api/docs" target="_blank" rel="noreferrer">/api/docs</a>（开发调试用）。密码采用 PBKDF2 加盐哈希；模型 API Key 与云同步/服务密钥使用 Fernet 加密保存在本地；所有数据库查询使用参数绑定；对外请求校验公网地址并拒绝 localhost/内网/保留地址。</p>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function UserRow({ u, isSelf, busy, onSave }: { u: User; isSelf: boolean; busy: boolean; onSave: (u: User, patch: Partial<User>) => void }) {
  const [role, setRole] = useState(u.role);
  const [active, setActive] = useState(u.is_active);
  const [name, setName] = useState(u.display_name || u.username);
  useEffect(() => { setRole(u.role); setActive(u.is_active); setName(u.display_name || u.username); }, [u.role, u.is_active, u.display_name]);
  const dirty = role !== u.role || active !== u.is_active || name !== (u.display_name || u.username);
  return (
    <tr>
      <td>{u.id}</td>
      <td>@{u.username} {isSelf && <span className="badge badge-teal">当前</span>}</td>
      <td><input value={name} onChange={(e) => setName(e.target.value)} style={{ padding: "5px 8px", fontSize: 12.5 }} maxLength={40} /></td>
      <td><select value={role} onChange={(e) => setRole(e.target.value as "admin" | "member")} style={{ padding: "5px 8px", fontSize: 12.5, width: 96 }}><option value="admin">管理员</option><option value="member">成员</option></select></td>
      <td><label className="checkbox-row"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> {active ? "启用" : "停用"}</label></td>
      <td className="small muted">{dateTime(u.created_at)}</td>
      <td><button type="button" className="btn btn-sm btn-soft" disabled={busy || !dirty} onClick={() => onSave(u, { role, is_active: active, display_name: name })}>{busy ? <Loader2 size={13} className="spin" /> : <Save size={13} />} 保存</button></td>
    </tr>
  );
}
