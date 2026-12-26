export const TERMINAL_DOCUMENT_STATUSES = new Set([
  "ready",
  "failed",
  "delete_failed",
]);

export function isAbortError(error: unknown) {
  return (
    error instanceof Error &&
    (error.name === "AbortError" || error.name === "CanceledError")
  );
}

export function abortError(message = "请求已取消") {
  return new DOMException(message, "AbortError");
}

function sleep(milliseconds: number, signal?: AbortSignal) {
  if (signal?.aborted) return Promise.reject(abortError());
  return new Promise<void>((resolve, reject) => {
    const timer = setTimeout(finish, milliseconds);
    function finish() {
      signal?.removeEventListener("abort", cancel);
      resolve();
    }
    function cancel() {
      clearTimeout(timer);
      signal?.removeEventListener("abort", cancel);
      reject(abortError());
    }
    signal?.addEventListener("abort", cancel, { once: true });
  });
}

export interface PollDocumentOptions {
  signal?: AbortSignal;
  intervalMs?: number;
  timeoutMs?: number;
  isCurrent?: () => boolean;
  now?: () => number;
}

/**
 * Follow an asynchronous document until it leaves the processing states.
 * Cancellation and scope checks happen both before and after every response.
 */
export async function waitForDocument<T extends { status: string }>(
  documentId: string,
  fetchOne: (documentId: string, signal?: AbortSignal) => Promise<T>,
  options: PollDocumentOptions = {},
): Promise<T> {
  const {
    signal,
    intervalMs = 800,
    timeoutMs = 30 * 60_000,
    isCurrent = () => true,
    now = () => Date.now(),
  } = options;
  const stopped = () => signal?.aborted || !isCurrent();
  const started = now();
  let latest: T | undefined;
  while (true) {
    if (stopped()) throw abortError();
    latest = await fetchOne(documentId, signal);
    if (stopped()) throw abortError();
    if (TERMINAL_DOCUMENT_STATUSES.has(latest.status)) return latest;
    if (!["pending", "parsing", "indexing", "deleting"].includes(latest.status))
      return latest;
    if (now() - started >= timeoutMs)
      throw Error("处理时间较长，请稍后刷新状态；本次轮询已停止。");
    // Poll less often while long imports wait for cloud rate limits.
    await sleep(
      now() - started > 30_000 ? Math.max(intervalMs, 3000) : intervalMs,
      signal,
    );
  }
}
