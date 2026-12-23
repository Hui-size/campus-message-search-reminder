import axios from "axios";
import { ref } from "vue";
import { ElMessage } from "element-plus";
import { useSession } from "../stores/session";
import { readStream } from "./sse";
import type { components } from "./schema";
export type Model = components["schemas"];
const http = axios.create({ baseURL: "/api" });
export const cloudRag = ref(false);
const headers = () => ({ Authorization: "Bearer " + useSession().token });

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
  return (
    await http.request({ url, method, data, signal: options.signal })
  ).data.data;
}
export async function ask(
  input: Model["ChatInput"],
  receive: Parameters<typeof readStream>[1],
  signal?: AbortSignal,
) {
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
  a.download = "report-" + id + ".md";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
export function notify(e: unknown) {
  if (e instanceof Error && e.name !== "AbortError") ElMessage.error(e.message);
}
