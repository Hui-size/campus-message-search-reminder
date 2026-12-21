import axios from "axios";
import { ElMessage } from "element-plus";
import { useSession } from "../stores/session";
import { readStream } from "./sse";
import type { components } from "./schema";
export type Model = components["schemas"];
const http = axios.create({ baseURL: "/api" });
const headers = () => ({ Authorization: "Bearer " + useSession().token });
function fail(status: number, message: string) {
  if (status === 401 && useSession().token) {
    useSession().setToken("");
    location.hash = "/login";
  }
  throw Error(message);
}
http.interceptors.request.use((c) => {
  c.headers.set(headers());
  return c;
});
http.interceptors.response.use(
  (r) => r,
  (e) => fail(e.response?.status, e.response?.data?.message || "无法连接服务"),
);
export async function api<T>(
  url: string,
  method = "GET",
  data?: unknown,
): Promise<T> {
  return (await http.request({ url, method, data })).data.data;
}
export async function ask(
  input: Model["ChatInput"],
  receive: Parameters<typeof readStream>[1],
) {
  const r = await fetch("/api/chat/stream", {
    method: "POST",
    headers: { ...headers(), "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!r.ok) fail(r.status, (await r.json()).message);
  await readStream(r.body!, receive);
}
export async function download(id: string) {
  const result = await http.get("/reports/" + id + "/download", {
    responseType: "blob",
  });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(result.data);
  a.download = "report-" + id + ".md";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
export function notify(e: unknown) {
  if (e instanceof Error) ElMessage.error(e.message);
}
