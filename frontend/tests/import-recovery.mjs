import { chromium } from "playwright-core";
import assert from "node:assert/strict";

const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "msedge",
  headless: true,
  args: ["--disable-gpu", "--disable-background-networking"],
});
const context = await browser.newContext({
  viewport: { width: 1100, height: 800 },
});
const page = await context.newPage();
page.setDefaultTimeout(10_000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
let firstImport;
let firstDetailReads = 0;
let retried = false;
let secondImport;
let secondDetailReads = 0;
let markFirstSecondPollComplete;
let firstSecondPollComplete;
const firstSecondPollDone = new Promise((resolve) => {
  firstSecondPollComplete = resolve;
});

async function click(text) {
  await page.getByRole("button", { name: text, exact: true }).first().click();
}

try {
  await page.route("**/api/chat-imports", async (route) => {
    const response = await route.fetch();
    const envelope = await response.json();
    if (!firstImport) firstImport = envelope.data;
    else secondImport = envelope.data;
    await route.fulfill({ response, json: envelope });
  });
  await page.route("**/api/documents/**", async (route) => {
    const request = route.request();
    const parts = new URL(request.url()).pathname.split("/");
    if (request.method() === "POST" && parts.at(-1) === "retry") {
      retried = true;
      const accepted = {
        ...firstImport,
        status: "pending",
        error_code: null,
        error_message: null,
      };
      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({
          code: "OK",
          message: "成功",
          request_id: crypto.randomUUID(),
          data: accepted,
        }),
      });
      return;
    }
    if (request.method() !== "GET" || parts.length !== 4) {
      await route.continue();
      return;
    }
    const id = parts.at(-1);
    const isSecondPoll = id === secondImport?.doc_id;
    if (isSecondPoll) secondDetailReads++;
    const response = await route.fetch();
    const envelope = await response.json();
    if (id === firstImport?.doc_id) {
      firstDetailReads++;
      if (!retried) {
        if (firstDetailReads <= 2) {
          envelope.data = {
            ...envelope.data,
            status: "indexing",
            index_progress: { completed: 8, total: 780 },
          };
        } else {
          envelope.data = {
            ...envelope.data,
            status: "failed",
            error_code: "INDEX_UNAVAILABLE",
            error_message: "索引暂不可用（测试模拟）",
          };
        }
      } else {
        envelope.data = {
          ...envelope.data,
          status: "ready",
          error_code: null,
          error_message: null,
        };
      }
    } else if (isSecondPoll) {
      envelope.data = {
        ...envelope.data,
        status: secondDetailReads === 1 ? "indexing" : "pending",
      };
    }
    await route.fulfill({ response, json: envelope });
    if (isSecondPoll && !markFirstSecondPollComplete) {
      markFirstSecondPollComplete = true;
      firstSecondPollComplete();
    }
  });

  await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:5173");
  await page.getByPlaceholder("至少 3 个字符").fill("import_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("mock-import");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("导入恢复库");
  await click("创建");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("恢复测试群");
  await click("创建会话");
  const area = page.locator("textarea");
  await area.fill(
    "2026-12-21 10:00 | 张老师 | 第一次导入：请在周五前提交报告。",
  );
  await click("导入文本");
  const status = page.locator(".import-status");
  await status.getByText("处理中", { exact: false }).waitFor();
  await status.getByText("已索引 8 / 780", { exact: false }).waitFor();
  await status.getByText("处理失败", { exact: true }).waitFor();
  await status.getByText("索引暂不可用（测试模拟）").waitFor();
  assert.ok(firstDetailReads >= 3, "应先经历处理中再轮询到失败终态");

  // Reload with a failed batch in the document list. Do not retry without a click.
  await page.route("**/api/documents?kb_id=*", async (route) => {
    const response = await route.fetch();
    const envelope = await response.json();
    for (const d of envelope.data) {
      if (!retried && d.doc_id === firstImport.doc_id) {
        d.status = "failed";
        d.error_code = "MODEL_UNAVAILABLE";
        d.error_message = "云端向量服务限流，请稍后重试";
      }
    }
    await route.fulfill({ response, json: envelope });
  });
  await page.reload();
  await status.getByText("云端向量服务限流，请稍后重试").waitFor();
  assert.equal(retried, false);
  await status.getByRole("button", { name: "重试处理" }).click();
  await status.getByText("已可用", { exact: true }).waitFor();
  assert.equal(retried, true);
  assert.ok(firstDetailReads >= 4);
  assert.equal(await page.locator(".import-status .el-button").count(), 0);

  await page.getByRole("button", { name: "导入记录", exact: true }).click();
  await area.fill(
    "2026-12-21 10:00 | 张老师 | 第一次导入：请在周五前提交报告。\n2026-12-21 10:05 | 张老师 | 补充：请准时参加答辩。",
  );
  await click("导入文本");
  await status.getByText("处理中", { exact: false }).waitFor();
  await page.waitForFunction(() =>
    document.querySelector(".import-status")?.textContent?.includes("处理中"),
  );
  assert.ok(secondImport, "第二次导入应已受理");
  await firstSecondPollDone;
  await page.waitForTimeout(50);
  const beforeLeave = secondDetailReads;
  await page.locator(".nav-link").filter({ hasText: "资料管理" }).click();
  await page.waitForTimeout(1800);
  assert.equal(
    secondDetailReads,
    beforeLeave,
    "离开消息中心后不应继续请求该批次的处理状态",
  );
  assert.deepEqual(errors, []);
  console.log(
    "Import recovery OK: pending polling, failed retry, stop on leave",
  );
} finally {
  await context.close();
  await browser.close();
}
