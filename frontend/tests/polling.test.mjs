import test from "node:test";
import assert from "node:assert/strict";
import {
  abortError,
  isAbortError,
  waitForDocument,
} from "../src/api/polling.ts";

test("文档轮询跨过 pending/parsing/indexing 后返回终态", async () => {
  const states = [
    { doc_id: "d", status: "pending" },
    { doc_id: "d", status: "parsing" },
    { doc_id: "d", status: "indexing" },
    { doc_id: "d", status: "ready" },
  ];
  const seen = [];
  const result = await waitForDocument(
    "d",
    async (id) => {
      seen.push(id);
      return states.shift();
    },
    { intervalMs: 0 },
  );
  assert.equal(result.status, "ready");
  assert.deepEqual(seen, ["d", "d", "d", "d"]);
});

test("失败是终态，不会无限轮询", async () => {
  let calls = 0;
  const result = await waitForDocument(
    "d",
    async () => {
      calls++;
      return { status: "failed", error_message: "坏行" };
    },
    { intervalMs: 0 },
  );
  assert.equal(calls, 1);
  assert.equal(result.error_message, "坏行");
});

test("切换范围后过期响应不得覆盖新结果", async () => {
  let current = true;
  await assert.rejects(
    waitForDocument(
      "d",
      async () => {
        current = false;
        return { status: "ready" };
      },
      { isCurrent: () => current, intervalMs: 0 },
    ),
    (error) => isAbortError(error),
  );
});

test("离开页面时中止等待并释放定时器", async () => {
  const controller = new AbortController();
  const pending = waitForDocument(
    "d",
    async () => ({ status: "pending" }),
    { signal: controller.signal, intervalMs: 10_000 },
  );
  setTimeout(() => controller.abort(), 10);
  await assert.rejects(pending, (error) => isAbortError(error));
});

test("超时会停止轮询并给出可操作提示", async () => {
  let clock = 0;
  await assert.rejects(
    waitForDocument(
      "d",
      async () => ({ status: "pending" }),
      {
        intervalMs: 0,
        timeoutMs: 5,
        now: () => {
          const value = clock;
          clock += 3;
          return value;
        },
      },
    ),
    /稍后刷新状态/,
  );
});

test("中止错误可被统一识别为静默取消", () => {
  assert.equal(isAbortError(abortError()), true);
  assert.equal(isAbortError(new Error("普通错误")), false);
});
