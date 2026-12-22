export async function readStream(
  body: ReadableStream<Uint8Array>,
  receive: (name: string, value: any) => void,
  signal?: AbortSignal,
) {
  const reader = body.getReader(),
    decoder = new TextDecoder();
  let buffer = "";
  const stopped = () => signal?.aborted;
  const abort = () => {
    void reader.cancel();
  };
  signal?.addEventListener("abort", abort, { once: true });
  try {
    while (true) {
      if (stopped()) throw new DOMException("请求已取消", "AbortError");
      const { value, done } = await reader.read();
      if (stopped()) throw new DOMException("请求已取消", "AbortError");
      buffer += decoder.decode(value, { stream: !done });
      buffer = buffer.replace(/\r\n/g, "\n");
      let end;
      while ((end = buffer.indexOf("\n\n")) >= 0) {
        const lines = buffer.slice(0, end).split("\n");
        buffer = buffer.slice(end + 2);
        const name = lines
          .find((l) => l.startsWith("event:"))
          ?.slice(6)
          .trim();
        if (!name) continue;
        const data = JSON.parse(
          lines
            .filter((l) => l.startsWith("data:"))
            .map((l) => l.slice(5))
            .join("\n"),
        );
        if (name === "error") throw Error(data.message);
        receive(name, data);
        if (name === "done") return;
      }
      if (done) {
        if (stopped()) throw new DOMException("请求已取消", "AbortError");
        throw Error("连接中断，请查看会话历史");
      }
    }
  } finally {
    signal?.removeEventListener("abort", abort);
    reader.releaseLock();
  }
}
