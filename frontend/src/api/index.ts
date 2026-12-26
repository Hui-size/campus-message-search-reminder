import axios from "axios";
import { ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { useSession } from "../stores/session";
import { readStream } from "./sse";
import type { components } from "./schema";
export type Model = components["schemas"];
const http = axios.create({ baseURL: "/api" });
export const cloudRag = ref(false);
function headers(): Record<string, string> {
  const session = useSession();
  const values: Record<string, string> = {
    Authorization: "Bearer " + session.token,
  };
  if (cloudRag.value && session.cloudAllowed)
    values["X-Cloud-Consent"] = "allow";
  return values;
}
export async function authorizeCloud() {
  const session = useSession(),
    token = session.token;
  if (!cloudRag.value || session.cloudAllowed) return;
  try {
    await ElMessageBox.confirm(
      "导入会将正文发送至云端向量服务。问答、待办、摘要及报告可能将问题、近期对话、所选消息、资料摘录与主题发送至云端大模型服务。请仅使用获授权的脱敏资料。同意后适用于本标签页内所有知识库，刷新或退出后失效。撤销仅阻止后续请求，无法收回已发送的数据。",
      "智能处理授权",
      {
        confirmButtonText: "同意并继续",
        cancelButtonText: "暂不授权",
        closeOnClickModal: false,
      },
    );
  } catch {
    throw new DOMException("未授权，本次操作已取消", "AbortError");
  }
  if (session.token !== token) throw Error("登录状态已变化，请重试");
  session.cloudAllowed = true;
}

export class ApiError extends Error {
  status: number;
  code: string;
  requestId: string;
  constructor(
    status: number,
    message: string,
    code = "HTTP_ERROR",
    requestId = "",
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export interface ApiOptions {
  signal?: AbortSignal;
}

function fail(status: number, data: any) {
  if (status === 401 && useSession().token) {
    useSession().setToken("");
    location.hash = "/login";
  }
  throw new ApiError(
    status,
    data?.message || "无法连接服务",
    data?.code || "HTTP_ERROR",
    data?.request_id || "",
  );
}
http.interceptors.request.use((c) => {
  c.headers.set(headers());
  return c;
});
http.interceptors.response.use(
  (r) => {
    if (r.config.url === "/kbs" && r.config.method === "get")
      cloudRag.value = r.headers["x-rag-mode"] === "real";
    if (r.headers["x-agent-fallback"] === "rules" && !r.data.data?.length)
      ElMessage.warning("本次已使用本地规则提取，请同时核对原消息。");
    return r;
  },
  (e) => {
    if (axios.isCancel(e) || e.code === "ERR_CANCELED")
      return Promise.reject(new DOMException("请求已取消", "AbortError"));
    return fail(e.response?.status || 0, e.response?.data);
  },
);
export async function api<T>(
  url: string,
  method = "GET",
  data?: unknown,
  options: ApiOptions = {},
): Promise<T> {
  if (
    method.toUpperCase() === "POST" &&
    /^\/(documents(?:\/[^/]+\/retry)?|chat-imports|analyze|reports|task-suggestions)$/.test(
      url,
    )
  )
    await authorizeCloud();
  return (await http.request({ url, method, data, signal: options.signal }))
    .data.data;
}
export async function ask(
  input: Model["ChatInput"],
  receive: Parameters<typeof readStream>[1],
  signal?: AbortSignal,
) {
  await authorizeCloud();
  const r = await fetch("/api/chat/stream", {
    method: "POST",
    headers: { ...headers(), "Content-Type": "application/json" },
    body: JSON.stringify(input),
    signal,
  });
  if (!r.ok) {
    let data;
    try {
      data = await r.json();
    } catch {
      data = undefined;
    }
    fail(r.status, data);
  }
  if (!r.body) throw Error("浏览器未收到回答流");
  await readStream(r.body, receive, signal);
}
export async function download(id: string, signal?: AbortSignal) {
  const result = await http.get("/reports/" + id + "/download", {
    responseType: "blob",
    signal,
  });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(result.data);
  const name = /filename\*=UTF-8''([^;]+)/i.exec(
    result.headers["content-disposition"] ?? "",
  );
  a.download = name ? decodeURIComponent(name[1]) : "报告.md";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
export function notify(e: unknown) {
  if (e instanceof Error && e.name !== "AbortError") ElMessage.error(e.message);
}
