import { chromium } from "playwright-core";
import assert from "node:assert/strict";

const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "msedge",
  headless: true,
  args: ["--disable-gpu", "--disable-background-networking"],
});
const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
page.setDefaultTimeout(15_000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

const now = new Date();
const formatDay = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});
function partsOf(date) {
  return Object.fromEntries(
    formatDay
      .formatToParts(date)
      .filter((part) => part.type !== "literal")
      .map((part) => [part.type, part.value]),
  );
}
function dateAfter(days) {
  const today = partsOf(now);
  const date = new Date(
    Date.UTC(
      Number(today.year),
      Number(today.month) - 1,
      Number(today.day) + days,
    ),
  );
  return {
    iso: `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}-${String(date.getUTCDate()).padStart(2, "0")}`,
    chinese: `${date.getUTCFullYear()} 年 ${date.getUTCMonth() + 1} 月 ${date.getUTCDate()} 日`,
  };
}
async function click(text) {
  await page.getByRole("button", { name: text, exact: true }).first().click();
}
async function api(path) {
  return page.evaluate(async (path) => {
    const response = await fetch("/api" + path, {
      headers: { Authorization: "Bearer " + sessionStorage.getItem("token") },
    });
    return response.json();
  }, path);
}

try {
  const sentHeaders = [];
  await page.route("**/api/kbs", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      headers: { ...response.headers(), "x-rag-mode": "real" },
    });
  });
  page.on("request", (request) => {
    if (/\/api\/(chat-imports|chat\/stream|analyze)$/.test(request.url()))
      sentHeaders.push(request.headers()["x-cloud-consent"]);
  });
  await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:5173");
  await page.getByPlaceholder("至少 3 个字符").fill("assist_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("mock-real-tasks");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("软件工程课程");
  await click("创建");
  await page
    .getByPlaceholder("会话名称，如软件工程课程群")
    .fill("软件工程课程群");
  await click("创建会话");

  const first = dateAfter(1),
    second = dateAfter(2),
    sent = dateAfter(-1).iso;
  await page
    .locator("textarea")
    .fill(
      `${sent} 10:00 | 张老师 | 蓝组请在 ${first.chinese} 17:00 前提交项目报告到学习通。\n${sent} 10:10 | 李老师 | 红组请在 ${second.chinese} 12:00 前报名答辩。`,
    );
  const notice = page.locator(".consent-row");
  await notice.getByText("授权智能处理", { exact: true }).waitFor();
  assert.match(await notice.innerText(), /智能处理\s*·\s*尚未授权/);
  await click("导入文本");
  const consent = page.getByRole("dialog", { name: "智能处理授权" });
  await consent.waitFor();
  assert.match(await consent.innerText(), /云端向量服务/);
  assert.match(await consent.innerText(), /云端大模型服务/);
  await click("暂不授权");
  assert.deepEqual(sentHeaders, []);
  await click("导入文本");
  await click("同意并继续");
  await page.getByText("2 条消息", { exact: true }).waitFor();
  const kb = (await api("/kbs")).data[0];
  const reminders = async () =>
    (await api("/reminders?kb_id=" + kb.kb_id)).data;
  const nav = async (text) =>
    page.locator(".nav-link").filter({ hasText: text }).click();
  await nav("智能问答");
  assert.match(await notice.innerText(), /智能处理\s*·\s*已授权/);
  await click("撤销授权");
  assert.match(await notice.innerText(), /智能处理\s*·\s*尚未授权/);
  const input = page.getByPlaceholder("输入问题");
  const question =
    "软件工程课程群最近有哪些任务，哪些快到截止日期了？帮我整理成待办";
  await input.fill(question);
  await click("提问");
  await click("暂不授权");
  assert.equal(await input.inputValue(), question);
  assert.deepEqual(sentHeaders, ["allow"]);
  await click("提问");
  await click("同意并继续");
  const cards = page.locator(".tool-review");
  await cards.nth(1).waitFor();
  assert.equal(await cards.count(), 2);
  assert.deepEqual(await reminders(), []);
  if (process.env.STAGE7_SHOTS)
    await page.locator(".el-message").first().waitFor({ state: "hidden" });
  if (process.env.STAGE7_SHOTS)
    await page.screenshot({ path: process.env.STAGE7_SHOTS + "/tasks.png" });
  await click("核对待办");
  await page.getByLabel("提醒时间", { exact: true }).fill(first.iso + "T16:00");
  await click("确认创建");
  await cards.nth(1).waitFor({ state: "detached" });
  await click("忽略");
  assert.equal((await reminders()).length, 1);
  await input.fill("总结群聊，列出任务并整理成待办");
  await click("提问");
  await page
    .getByText(/已确认(?: · 24 小时内截止)?｜提交项目报告/)
    .first()
    .waitFor();
  await cards.first().waitFor();
  assert.equal(await cards.count(), 1);
  assert.match(await cards.first().innerText(), /报名答辩/);
  await nav("报告生成");
  await click("新建报告");
  await page.getByLabel("报告来源").selectOption({ index: 1 });
  await click("生成会话摘要");
  const downloading = page.waitForEvent("download");
  await click("下载摘要");
  const download = await downloading;
  assert.match(download.suggestedFilename(), /聊天摘要-.*\.md$/);
  const { readFile } = await import("node:fs/promises");
  assert.match(
    await readFile(await download.path(), "utf8"),
    /软件工程课程群[\s\S]*提交项目报告/,
  );
  assert.deepEqual(sentHeaders, ["allow", "allow", "allow", "allow"]);
  // Keep refresh() pending after /kbs, exactly when the consent button first appears.
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  const documents = /\/api\/documents\?kb_id=/;
  await page.route(
    documents,
    async (route) => {
      await gate;
      await route.continue();
    },
    { times: 1 },
  );
  const loading = page.waitForRequest(documents);
  const loaded = page.waitForResponse(documents);
  try {
    await page.reload({ waitUntil: "domcontentloaded" });
    await loading;
    await click("授权智能处理");
    await page
      .getByRole("button", { name: "暂不授权" })
      .waitFor({ timeout: 3000 });
    await click("暂不授权");
    await click("授权智能处理");
    await click("同意并继续");
    await click("撤销授权");
    await page.getByRole("button", { name: "授权智能处理" }).waitFor();
    assert.equal(sentHeaders.length, 4);
  } finally {
    release();
    await loaded;
  }
  await page.getByText("2 条消息", { exact: true }).waitFor();
  await click("授权智能处理");
  await click("同意并继续");
  await click("撤销授权");
  assert.equal(sentHeaders.length, 4);
  console.log("Consent OK during and after delayed workspace initialization");
  assert.deepEqual(errors, []);
  console.log(
    "Assistant OK: consent, scope, two suggestions, single write, summary export",
  );
} catch (error) {
  console.error((await page.locator("body").innerText()).slice(-650));
  throw error;
} finally {
  await browser.close();
}
