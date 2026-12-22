import { chromium } from "playwright-core";
import assert from "node:assert/strict";

const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "msedge",
  headless: true,
  args: ["--disable-gpu", "--disable-background-networking"],
});
const context = await browser.newContext({ viewport: { width: 1100, height: 850 } });
const page = await context.newPage();
page.setDefaultTimeout(10_000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

async function click(text) {
  await page.getByRole("button", { name: text, exact: true }).first().click();
}
async function checkAllMessages() {
  for (const box of await page.locator("article input[type=checkbox]").all())
    await box.check();
}
async function api(path) {
  return page.evaluate(async (path) => {
    const response = await fetch("/api" + path, {
      headers: { Authorization: "Bearer " + sessionStorage.getItem("token") },
    });
    return response.json();
  }, path);
}
async function workspaceText() {
  return page.locator("main.workspace > section").first().textContent();
}

let suggestionCalls = 0;
let releaseFirstReview;
let firstReviewSeen;
const firstReviewStarted = new Promise((resolve) => {
  firstReviewSeen = resolve;
});
const firstReviewGate = new Promise((resolve) => {
  releaseFirstReview = resolve;
});

try {
  await page.route("**/api/task-suggestions", async (route) => {
    const request = route.request().postDataJSON();
    suggestionCalls++;
    const call = suggestionCalls;
    if (call === 1) {
      firstReviewSeen(request);
      await firstReviewGate;
    }
    const suggestions = [
      {
        title: "A群提交项目报告",
        assignee: "蓝组",
        location: "学习通",
        evidence_ids: [request.msg_ids[0]],
        due_at: "2026-12-25T17:00:00+08:00",
        remind_at: null,
        needs_review: true,
        reason: "A 群第一条建议",
      },
      {
        title: "A群报名答辩",
        assignee: "红组",
        location: "",
        evidence_ids: [request.msg_ids[1]],
        due_at: "2026-12-26T12:00:00+08:00",
        remind_at: null,
        needs_review: true,
        reason: "A 群第二条建议",
      },
    ];
    try {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          code: "OK",
          message: "成功",
          request_id: crypto.randomUUID(),
          data: suggestions,
        }),
      });
    } catch {
      // 用户已切换会话时浏览器会取消旧请求，旧响应不得再进入页面。
    }
  });

  await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:5173");
  await page.getByPlaceholder("至少 3 个字符").fill("isolation_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("mock-isolation");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("会话隔离库");
  await click("创建");

  const area = page.locator("textarea");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("A群");
  await click("创建会话");
  await area.fill(
    "2026-12-21 10:00 | 张老师 | A群蓝组提交项目报告。\n2026-12-21 10:10 | 李老师 | A群红组报名答辩。",
  );
  await click("导入文本");
  await page.getByText("2 条消息", { exact: true }).waitFor();

  await click("新建会话");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("B群");
  await click("创建会话");
  await area.fill("2026-12-21 11:00 | 王老师 | B群提交实验报告。");
  await click("导入文本");
  await page.getByText("1 条消息", { exact: true }).waitFor();

  const kb = (await api("/kbs")).data[0];
  const sources = (await api("/message-sources?kb_id=" + kb.kb_id)).data;
  const groupA = sources.find((source) => source.name === "A群");
  const groupB = sources.find((source) => source.name === "B群");
  assert.ok(groupA && groupB);
  const sourceSelect = page.getByLabel("当前会话");
  await sourceSelect.selectOption(groupA.source_id);
  await page.getByText("2 条消息", { exact: true }).waitFor();
  await checkAllMessages();

  await click("提取待办（2）");
  await firstReviewStarted;
  await sourceSelect.selectOption(groupB.source_id);
  await page.getByText("1 条消息", { exact: true }).waitFor();
  assert.equal(await page.locator(".suggestion-card").count(), 0);
  assert.equal(await sourceSelect.inputValue(), groupB.source_id);
  assert.doesNotMatch(await workspaceText(), /A群蓝组提交项目报告/);
  assert.match(await workspaceText(), /B群提交实验报告/);

  releaseFirstReview();
  await page.waitForTimeout(300);
  assert.equal(await page.locator(".suggestion-card").count(), 0);
  assert.match(await workspaceText(), /B群提交实验报告/);
  assert.doesNotMatch(await workspaceText(), /A群蓝组提交项目报告/);

  await sourceSelect.selectOption(groupA.source_id);
  await page.getByText("2 条消息", { exact: true }).waitFor();
  await checkAllMessages();
  await click("提取待办（2）");
  await page.locator(".suggestion-card").first().waitFor();
  assert.equal(await page.locator(".suggestion-card").count(), 2);
  assert.match(await page.locator(".suggestion-queue").textContent(), /A群提交项目报告/);

  await click("新建会话");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("C群");
  await click("创建会话");
  await page.waitForFunction(
    (sourceId) => {
      const select = document.querySelector('select[aria-label="当前会话"]');
      return !!select && select.value !== sourceId;
    },
    groupA.source_id,
  );
  assert.equal(await page.locator(".suggestion-card").count(), 0);
  assert.notEqual(await sourceSelect.inputValue(), groupA.source_id);
  assert.doesNotMatch(await workspaceText(), /A群蓝组提交项目报告/);
  assert.deepEqual(errors, []);
  console.log(
    "Conversation isolation OK: stale response blocked and queued suggestions cleared on session change",
  );
} finally {
  releaseFirstReview?.();
  await context.close();
  await browser.close();
}
