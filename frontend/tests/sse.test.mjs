import test from "node:test";
import assert from "node:assert/strict";
import { readStream } from "../src/api/sse.ts";
import { readFileSync } from "node:fs";
const { streams } = JSON.parse(
  readFileSync(
    new URL("../../docs/contracts/examples.json", import.meta.url),
    "utf8",
  ),
);
function split(text) {
  return new ReadableStream({
    start(c) {
      for (const b of new TextEncoder().encode(text))
        c.enqueue(Uint8Array.of(b));
      c.close();
    },
  });
}
test("多字节拆包及 CRLF", async () => {
  const names = [];
  await readStream(split(streams.success.replaceAll("\n", "\r\n")), (n, d) =>
    names.push(n),
  );
  assert.deepEqual(names, ["delta", "sources", "done"]);
});
test("错误与断流", async () => {
  await assert.rejects(
    readStream(split(streams.failure), () => {}),
    /模型/,
  );
  await assert.rejects(
    readStream(split(""), () => {}),
    /中断/,
  );
});
