import { useState } from "react";
import { Download, FileSpreadsheet, FileText, Loader2 } from "lucide-react";
import { Modal } from "./Modal";
import { downloadFile } from "../lib/api";
import { errorMessage, money } from "../lib/format";
import type { Plan, Trip } from "../lib/types";
import { useToast } from "../context/ToastContext";

const FORMATS = [
  { key: "pdf", label: "PDF", desc: "适合打印与手机查看，含排版与页脚", icon: FileText, color: "#dc2626", bg: "var(--danger-soft)", ext: "pdf" },
  { key: "docx", label: "Word", desc: "可继续编辑排版（.docx）", icon: FileText, color: "#2563eb", bg: "var(--accent-soft)", ext: "docx" },
  { key: "xlsx", label: "Excel", desc: "总览、每日行程、预算、注意事项四个工作表", icon: FileSpreadsheet, color: "#15803d", bg: "var(--ok-soft)", ext: "xlsx" },
];

export function ExportModal({ open, trip, plan, onClose }: { open: boolean; trip: Trip; plan: Plan | null; onClose: () => void }) {
  const { toast } = useToast();
  const [busy, setBusy] = useState("");

  const download = async (fmt: string, ext: string) => {
    if (!plan) { toast("当前行程暂无可导出的方案", "error"); return; }
    setBusy(fmt);
    try {
      await downloadFile(`/api/trips/${trip.id}/export?format=${fmt}&plan_id=${plan.id}`, `${trip.destination_name}_${trip.days}天攻略.${ext}`);
      toast(`${fmt.toUpperCase()} 攻略已开始下载`, "success");
    } catch (err: any) {
      toast(errorMessage(err), "error");
    } finally { setBusy(""); }
  };

  return (
    <Modal open={open} title="导出旅行攻略" subtitle="导出当前已选方案：概览、每日行程、预算与注意事项" onClose={onClose} size="md" busy={Boolean(busy)}>
      {plan ? (
        <>
          <div className="alert alert-info">
            <strong>导出方案：</strong>方案 {plan.code} · {plan.name} ｜ 预计人均 {money(plan.budget?.estimated_per_person)} ｜ {trip.days} 天 {Math.max(trip.days - 1, 0)} 晚
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {FORMATS.map((f) => {
              const Icon = f.icon;
              return (
                <div key={f.key} className="pick-row">
                  <div className="row gap-12">
                    <span className="quick-link-icon" style={{ background: f.bg, color: f.color, width: 40, height: 40 }}><Icon size={20} /></span>
                    <div><div className="pr-title">{f.label}</div><div className="pr-sub">{f.desc}</div></div>
                  </div>
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => download(f.key, f.ext)} disabled={Boolean(busy)}>
                    {busy === f.key ? <Loader2 size={14} className="spin" /> : <Download size={14} />} 导出
                  </button>
                </div>
              );
            })}
          </div>
          <p className="small muted mt-12">导出文件包含信息来源与免责声明；带“估算”标记的交通与预算数据请以实际为准。</p>
        </>
      ) : (
        <div className="empty-state"><p>当前行程还没有方案可导出。</p></div>
      )}
    </Modal>
  );
}
