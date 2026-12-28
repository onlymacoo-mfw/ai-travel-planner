const API_BASE = (import.meta as any).env?.VITE_API_BASE || "";

export class ApiError extends Error {
  code: string;
  status: number;
  constructor(message: string, code = "error", status = 400) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

let token = localStorage.getItem("atp_token") || "";

export function getToken(): string {
  return token;
}

export function setToken(next: string | null): void {
  token = next || "";
  if (token) localStorage.setItem("atp_token", token);
  else localStorage.removeItem("atp_token");
}

type ApiOptions = {
  method?: string;
  body?: any;
  formData?: FormData;
  signal?: AbortSignal;
  skipAuthEvent?: boolean;
};

function parseError(payload: any, status: number): ApiError {
  const detail = payload?.detail;
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    return new ApiError(detail.message || detail.msg || "请求失败", detail.code || "error", status);
  }
  if (typeof detail === "string") return new ApiError(detail, "error", status);
  if (Array.isArray(detail) && detail[0]) {
    const d = detail[0];
    return new ApiError(d.msg || "参数校验失败", "validation_error", status);
  }
  const fallback = status === 404 ? "接口不存在或页面已过期（HTTP 404），请刷新页面后重试" : `请求失败（HTTP ${status}）`;
  return new ApiError(payload?.message || fallback, "error", status);
}

export async function api<T = any>(path: string, options: ApiOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (options.formData) {
    body = options.formData;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  let res: Response;
  try {
    res = await fetch(API_BASE + path, { method: options.method || "GET", headers, body, signal: options.signal, cache: "no-store" });
  } catch (err: any) {
    if (err?.name === "AbortError") throw err;
    throw new ApiError("无法连接本地服务，请确认桌面应用或后端服务已启动。", "network_error", 0);
  }
  if (res.status === 401 && !options.skipAuthEvent) {
    window.dispatchEvent(new CustomEvent("atp:unauthorized"));
  }
  const contentType = res.headers.get("content-type") || "";
  let payload: any = null;
  if (contentType.includes("application/json")) {
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
  } else if (!res.ok) {
    try {
      payload = { detail: await res.text() };
    } catch {
      payload = null;
    }
  }
  if (!res.ok) throw parseError(payload, res.status);
  return payload as T;
}

export const get = <T = any>(path: string) => api<T>(path);
export const post = <T = any>(path: string, body: any = {}) => api<T>(path, { method: "POST", body });
export const put = <T = any>(path: string, body: any = {}) => api<T>(path, { method: "PUT", body });
export const del = <T = any>(path: string) => api<T>(path, { method: "DELETE" });

function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const star = header.match(/filename\*=UTF-8''([^;]+)/i);
  if (star) {
    try {
      return decodeURIComponent(star[1]);
    } catch {
      return fallback;
    }
  }
  const plain = header.match(/filename="?([^";]+)"?/i);
  return plain ? plain[1] : fallback;
}

export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(API_BASE + path, { headers });
  } catch {
    throw new ApiError("下载失败：无法连接本地服务。", "network_error", 0);
  }
  if (!res.ok) {
    let payload: any = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
    throw parseError(payload, res.status);
  }
  const blob = await res.blob();
  const filename = filenameFromDisposition(res.headers.get("content-disposition"), fallbackName);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.rel = "noopener";
  link.href = url;
  link.setAttribute("download", filename);
  document.body.appendChild(link);
  link.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, view: window }));
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 4000);
}
