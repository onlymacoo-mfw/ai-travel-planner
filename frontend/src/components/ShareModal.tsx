import { useEffect, useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { Check, Copy, Link2, Loader2, Share2, Smartphone, UserPlus, Users } from "lucide-react";
import { Modal } from "./Modal";
import { del, get, post, put } from "../lib/api";
import { errorMessage } from "../lib/format";
import type { Trip } from "../lib/types";
import { useToast } from "../context/ToastContext";

interface NetworkInfo {
  port: number; lan_ips: string[]; lan_urls: string[]; primary_lan_url: string | null; localhost_url: string; mobile_hint: string;
}

export function ShareModal({ open, trip, onClose, onUpdated }: { open: boolean; trip: Trip; onClose: () => void; onUpdated: () => Promise<void> | void }) {
  const { toast } = useToast();
  const [network, setNetwork] = useState<NetworkInfo | null>(null);
  const [busy, setBusy] = useState("");
  const [copied, setCopied] = useState("");
  const [username, setUsername] = useState("");
  const [role, setRole] = useState("editor");
  const [shareEnabled, setShareEnabled] = useState(trip.share_enabled);
  const [shareToken, setShareToken] = useState(trip.share_token || "");
  const [members, setMembers] = useState(trip.members || []);
  const isOwner = trip.access_role === "owner";
  const canEdit = trip.access_role === "owner" || trip.access_role === "editor";

  useEffect(() => {
    if (!open) return;
    setShareEnabled(trip.share_enabled);
    setShareToken(trip.share_token || "");
    setMembers(trip.members || []);
    get<NetworkInfo>("/api/system/network").then(setNetwork).catch((err) => toast(errorMessage(err), "error"));
  }, [open, trip, toast]);

  const appUrl = network?.primary_lan_url || network?.localhost_url || window.location.origin;
  const shareBase = network?.primary_lan_url || window.location.origin;
  const publicUrl = shareEnabled && shareToken ? `${shareBase}/s/${shareToken}` : "";
  const shareUrl = `${window.location.origin}/s/${shareToken}`;

  const copy = async (text: string, key: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(key);
      window.setTimeout(() => setCopied(""), 1800);
      toast("已复制到剪贴板", "success");
    } catch {
      toast("复制失败，请手动选择链接复制", "error");
    }
  };

  const toggleShare = async () => {
    if (!canEdit) { toast("只读协作者不能修改分享设置", "info"); return; }
    setBusy("share");
    try {
      const res = await put<Trip>(`/api/trips/${trip.id}`, { share_enabled: !shareEnabled });
      setShareEnabled(res.share_enabled);
      setShareToken(res.share_token || "");
      await onUpdated();
      toast(res.share_enabled ? "公开分享已开启，链接与二维码已生成" : "公开分享已关闭，原链接立即失效", "success");
    } catch (err: any) {
      toast(errorMessage(err), "error");
    } finally { setBusy(""); }
  };

  const addMember = async () => {
    if (!username.trim()) { toast("请输入协作者用户名", "info"); return; }
    setBusy("add");
    try {
      const res = await post<Trip>(`/api/trips/${trip.id}/members`, { username: username.trim(), role });
      setMembers(res.members || []);
      setUsername("");
      await onUpdated();
      toast(role === "editor" ? "已添加可编辑协作者" : "已添加只读协作者", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  const removeMember = async (userId: number) => {
    setBusy(`rm-${userId}`);
    try {
      const res = await del<Trip>(`/api/trips/${trip.id}/members/${userId}`);
      setMembers(res.members || []);
      await onUpdated();
      toast("已移除协作者", "success");
    } catch (err: any) { toast(errorMessage(err), "error"); } finally { setBusy(""); }
  };

  return (
    <Modal open={open} title="手机扫码 · 分享与协作" subtitle="同一 Wi-Fi 下手机可直接使用核心功能；也可生成只读公开攻略链接" onClose={onClose} size="lg" busy={Boolean(busy)}>
      <div className="qr-grid">
        <div className="qr-box">
          <div className="row gap-6" style={{ fontWeight: 700 }}><Smartphone size={17} /> 手机访问本系统（可编辑）</div>
          <div className="qr-code-wrap"><QRCodeSVG value={appUrl} size={172} level="M" marginSize={1} /></div>
          <div className="qr-url">{appUrl}</div>
          <p className="small muted">手机与电脑连接同一 Wi-Fi，扫码打开后登录<strong>同一账号</strong>，即可查看、创建、修改行程，数据实时同步。</p>
          <div className="row gap-6 wrap" style={{ justifyContent: "center" }}>
            <button type="button" className="btn btn-sm" onClick={() => copy(appUrl, "app")}>{copied === "app" ? <Check size={14} /> : <Copy size={14} />} 复制地址</button>
          </div>
          {network && !network.primary_lan_url && (
            <div className="alert alert-warn small" style={{ marginBottom: 0 }}>未检测到局域网 IP。请确认电脑已连接 Wi-Fi/路由器，并允许 Windows 防火墙放行本应用。</div>
          )}
        </div>

        <div className="qr-box">
          <div className="row gap-6" style={{ fontWeight: 700 }}><Share2 size={17} /> 公开攻略分享（只读）</div>
          {shareEnabled && shareToken ? (
            <>
              <div className="qr-code-wrap"><QRCodeSVG value={publicUrl || shareUrl} size={172} level="M" marginSize={1} /></div>
              <div className="qr-url">{publicUrl || shareUrl}</div>
              <p className="small muted">只展示当前已选方案，适合发给同行人或家人查看；不暴露账号、预算明细设置与个人知识库。</p>
              <div className="row gap-6 wrap" style={{ justifyContent: "center" }}>
                <button type="button" className="btn btn-sm" onClick={() => copy(publicUrl || shareUrl, "pub")}>{copied === "pub" ? <Check size={14} /> : <Copy size={14} />} 复制链接</button>
                <a className="btn btn-sm" href={shareUrl} target="_blank" rel="noreferrer"><Link2 size={14} /> 预览</a>
                {canEdit && <button type="button" className="btn btn-sm btn-outline-danger" onClick={toggleShare} disabled={busy === "share"}>关闭分享</button>}
              </div>
            </>
          ) : (
            <>
              <div className="qr-placeholder"><Share2 size={36} /></div>
              <p className="small muted">开启后会生成一个只读攻略页面和二维码。同行人无需登录即可在手机查看每日行程、预算与注意事项。</p>
              {canEdit ? (
                <button type="button" className="btn btn-primary btn-sm" onClick={toggleShare} disabled={busy === "share"}>{busy === "share" ? <Loader2 size={14} className="spin" /> : <Share2 size={14} />} 开启公开分享</button>
              ) : <span className="badge badge-gray">只读协作者不可修改分享</span>}
            </>
          )}
        </div>
      </div>

      <div className="divider" />
      <div className="section-title" style={{ marginBottom: 10 }}>
        <h3 style={{ fontSize: 14.5 }}><Users size={17} /> 行程协作者</h3>
        <span className="sub">同一安装实例内已注册的用户可按用户名协作</span>
      </div>
      {members.map((m) => (
        <div key={m.user_id} className="member-row">
          <div className="row gap-8">
            <div className="avatar" style={{ width: 28, height: 28, borderRadius: 9, fontSize: 12 }}>{(m.display_name || m.username).slice(0, 1).toUpperCase()}</div>
            <div><strong>{m.display_name || m.username}</strong> <span className="muted small">@{m.username}</span></div>
            <span className={`badge ${m.role === "owner" ? "badge-teal" : m.role === "editor" ? "badge-blue" : "badge-gray"}`}>{m.role === "owner" ? "创建者" : m.role === "editor" ? "可编辑" : "只读"}</span>
          </div>
          {isOwner && m.role !== "owner" && (
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => removeMember(m.user_id)} disabled={busy === `rm-${m.user_id}`}>移除</button>
          )}
        </div>
      ))}
      {isOwner && (
        <div className="row gap-8 wrap mt-12">
          <input style={{ flex: 1, minWidth: 160 }} value={username} onChange={(e) => setUsername(e.target.value)} placeholder="协作者用户名" aria-label="协作者用户名" />
          <select style={{ width: 130 }} value={role} onChange={(e) => setRole(e.target.value)} aria-label="协作者权限">
            <option value="editor">可编辑</option>
            <option value="viewer">只读</option>
          </select>
          <button type="button" className="btn btn-soft" onClick={addMember} disabled={busy === "add" || !username.trim()}>{busy === "add" ? <Loader2 size={14} className="spin" /> : <UserPlus size={15} />} 添加协作者</button>
        </div>
      )}
      {!isOwner && <p className="small muted mt-8">只有行程创建者可以邀请或移除协作者。</p>}
    </Modal>
  );
}
