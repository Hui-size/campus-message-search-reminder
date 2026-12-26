import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const evidenceDir = fileURLToPath(
  new URL("../../docs/qa/evidence/", import.meta.url),
);
mkdirSync(evidenceDir, { recursive: true });
const updateEvidence = process.env.UPDATE_EVIDENCE === "1";
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "msedge",
  headless: true,
  args: ["--disable-gpu", "--disable-background-networking"],
});
const context = await browser.newContext({
  viewport: { width: 1366, height: 920 },
  acceptDownloads: true,
});
const page = await context.newPage();
// Freeze Date.now() at the real server clock while leaving timers running.
// Every deadline is derived in Asia/Shanghai from that instant, so the test
// remains valid on any calendar day without depending on 2026 fixtures.
const now = new Date();
await page.clock.setFixedTime(now);
const clockParts = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
function partsOf(date) {
  return Object.fromEntries(
    clockParts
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
  return [
    date.getUTCFullYear(),
    String(date.getUTCMonth() + 1).padStart(2, "0"),
    String(date.getUTCDate()).padStart(2, "0"),
  ].join("-");
}
const localStamp = (days, hour, minute = "00") =>
  `${dateAfter(days)}T${hour}:${minute}`;
const chineseDay = (days) => {
  const date = dateAfter(days);
  return `${Number(date.slice(5, 7))} 月 ${Number(date.slice(8, 10))} 日`;
};
const nearDue = new Date(now.getTime() + 2 * 60 * 60 * 1000);
const nearRemind = new Date(now.getTime() + 90 * 60 * 1000);
const nearParts = partsOf(nearDue);
const nearDueText = `${nearParts.year}-${nearParts.month}-${nearParts.day} ${nearParts.hour}:${nearParts.minute}`;
const nearDate = `${nearParts.year}-${nearParts.month}-${nearParts.day}`;
const todayCount = nearDate === dateAfter(0) ? 1 : 0;
page.setDefaultTimeout(10_000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
let suggestionCalls = 0;
const reminderPostIds = [];

async function click(text, scope = page) {
  await scope.getByRole("button", { name: text, exact: true }).first().click();
}
async function capture(target, options) {
  if (updateEvidence) await target.screenshot(options);
}
async function api(path, method = "GET", body) {
  return page.evaluate(
    async ({ path, method, body }) => {
      const response = await fetch("/api" + path, {
        method,
        headers: {
          Authorization: "Bearer " + sessionStorage.getItem("token"),
          ...(body ? { "Content-Type": "application/json" } : {}),
        },
        ...(body ? { body: JSON.stringify(body) } : {}),
      });
      return { status: response.status, json: await response.json() };
    },
    { path, method, body },
  );
}

try {
  await page.route("**/api/task-suggestions", async (route) => {
    const request = route.request().postDataJSON();
    suggestionCalls++;
    const suggestions =
      suggestionCalls === 1
        ? [
            {
              title: "提交项目报告",
              assignee: "蓝组",
              location: "学习通",
              evidence_ids: [request.msg_ids[0]],
              due_at: `${localStamp(1, "17")}:00+08:00`,
              remind_at: null,
              needs_review: true,
              reason: "请核对任务归属并选择提醒时间",
            },
            {
              title: "报名答辩",
              assignee: "红组",
              location: "",
              evidence_ids: [request.msg_ids[1]],
              due_at: `${localStamp(2, "12")}:00+08:00`,
              remind_at: null,
              needs_review: true,
              reason: "请核对任务归属并选择提醒时间",
            },
          ]
        : [
            {
              title: "报名答辩",
              assignee: "红组",
              location: "",
              evidence_ids: [request.msg_ids[1]],
              due_at: `${localStamp(4, "12")}:00+08:00`,
              remind_at: null,
              needs_review: true,
              reason: "检测到改期通知，请选择要更新的旧待办并核对",
            },
            {
              title: "提交项目报告",
              assignee: "蓝组",
              location: "学习通",
              evidence_ids: [request.msg_ids[0]],
              due_at: `${localStamp(1, "17")}:00+08:00`,
              remind_at: null,
              needs_review: true,
              reason: "请核对任务归属并选择提醒时间",
            },
          ];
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
  });
  await page.route("**/api/reminders", async (route) => {
    if (route.request().method() === "POST") {
      reminderPostIds.push(route.request().postDataJSON().request_id);
      if (reminderPostIds.length === 1) {
        const accepted = await route.fetch();
        assert.equal(accepted.status(), 201);
        await route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({
            code: "INTERNAL_ERROR",
            message: "响应丢失模拟",
            request_id: crypto.randomUUID(),
          }),
        });
        return;
      }
    }
    await route.continue();
  });
  const reminderWrites = [];
  page.on("request", (request) => {
    if (
      ["POST", "PATCH"].includes(request.method()) &&
      request.url().includes("/api/reminders")
    )
      reminderWrites.push({
        method: request.method(),
        url: request.url(),
        body: request.postDataJSON(),
      });
  });

  await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:5173");
  await page.getByPlaceholder("至少 3 个字符").fill("frontend_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("mock-browser");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("前端验收库");
  await click("创建");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("课程群");
  await click("创建会话");
  await page
    .locator("textarea")
    .fill(
      `${dateAfter(-2)} 10:00 | 张老师 | 蓝组请在 ${chineseDay(1)} 17:00 前提交项目报告到学习通。\n${dateAfter(-2)} 10:10 | 李老师 | 红组请在 ${chineseDay(2)} 12:00 前报名答辩。`,
    );
  await click("导入文本");
  await page.getByText("已可用", { exact: true }).waitFor();
  await page.getByText("2 条消息", { exact: true }).waitFor();

  for (const box of await page.locator("article input[type=checkbox]").all())
    await box.check();
  await click("提取待办（2）");
  await page.locator(".suggestion-card").first().waitFor();
  assert.equal(await page.locator(".suggestion-card").count(), 2);
  const firstCard = page.locator(".suggestion-card").nth(0);
  const secondCard = page.locator(".suggestion-card").nth(1);
  await firstCard.getByText(`${dateAfter(1)} 17:00`).waitFor();
  await secondCard.getByText(`${dateAfter(2)} 12:00`).waitFor();
  assert.match(
    await firstCard.textContent(),
    new RegExp(`蓝组请在 ${chineseDay(1)}`),
  );
  assert.doesNotMatch(await firstCard.textContent(), /红组请在/);
  assert.match(
    await secondCard.textContent(),
    new RegExp(`红组请在 ${chineseDay(2)}`),
  );
  await capture(page, {
    path: evidenceDir + "multi-suggestions-desktop.png",
    fullPage: true,
  });

  await firstCard.getByRole("button", { name: "忽略此条" }).click();
  assert.equal(await page.locator(".suggestion-card").count(), 1);
  assert.match(
    await page.locator(".suggestion-card").textContent(),
    /报名答辩/,
  );
  await page
    .locator(".suggestion-card")
    .getByRole("button", { name: "核对并处理" })
    .click();
  const dialog = page.locator(".el-dialog").filter({ hasText: "核对待办建议" });
  await dialog.waitFor();
  const dueInput = dialog.getByLabel("截止时间");
  const remindInput = dialog.getByLabel("提醒时间");
  assert.equal(await dueInput.inputValue(), localStamp(2, "12"));
  assert.equal(await remindInput.inputValue(), "");
  const createButton = dialog.getByRole("button", { name: "确认创建" });
  assert.equal(await createButton.isDisabled(), true);
  await remindInput.fill(localStamp(2, "11"));
  assert.equal(await createButton.isDisabled(), false);
  await createButton.click();
  await page.getByText("响应丢失模拟", { exact: true }).waitFor();
  await dialog.waitFor();
  assert.equal(await page.locator(".suggestion-card").count(), 1);
  assert.equal(
    (await api("/reminders?kb_id=" + (await api("/kbs")).json.data[0].kb_id))
      .json.data.length,
    1,
  );
  await createButton.click();
  await dialog.waitFor({ state: "hidden" });
  await page.locator(".nav-link").filter({ hasText: "待办事项" }).click();
  await page.getByText("报名答辩", { exact: true }).waitFor();
  assert.equal(await page.locator(".inbox article").count(), 1);
  assert.doesNotMatch(
    await page.locator(".inbox").textContent(),
    /提交项目报告/,
  );
  assert.equal(reminderPostIds.length, 2);
  assert.equal(reminderPostIds[0], reminderPostIds[1]);
  assert.equal(
    reminderWrites.filter((item) => item.method === "POST").length,
    2,
  );

  await page.getByLabel("逾期（0）", { exact: true }).click();
  await page.getByText("当前筛选下没有待办").waitFor();
  await page.getByLabel("已完成（0）", { exact: true }).click();
  await page.getByText("当前筛选下没有待办").waitFor();
  await page.getByLabel("全部（1）", { exact: true }).click();
  await page.getByText("报名答辩", { exact: true }).waitFor();

  const kb = (await api("/kbs")).json.data[0];
  let target = (await api("/reminders?kb_id=" + kb.kb_id)).json.data[0];
  const reminderId = target.reminder_id;
  await page.locator(".task-row .more").first().click();
  await page.getByRole("menuitem", { name: "改期 / 编辑" }).click();
  const editDialog = page
    .locator(".el-dialog")
    .filter({ hasText: "核对新旧差异" });
  await editDialog.waitFor();
  await editDialog.getByLabel("截止时间").fill(localStamp(3, "18"));
  await editDialog.getByLabel("提醒时间").fill(localStamp(3, "17"));
  await editDialog
    .getByRole("heading", { name: "新旧差异", exact: true })
    .waitFor();
  assert.match(
    await editDialog.textContent(),
    new RegExp(`${dateAfter(2)} 12:00`),
  );
  assert.match(
    await editDialog.textContent(),
    new RegExp(`${dateAfter(3)} 18:00`),
  );
  const concurrent = await api("/reminders/" + reminderId, "PATCH", {
    version: target.version,
    title: "报名答辩（另一页面更新）",
  });
  assert.equal(concurrent.status, 200);
  await click("确认更新同一待办");
  await page.getByText("版本冲突（409）").waitFor();
  await page.getByText(/最新记录：报名答辩（另一页面更新）/).waitFor();
  assert.match(await editDialog.textContent(), /另一页面更新/);
  await capture(editDialog, {
    path: evidenceDir + "version-conflict-desktop.png",
  });
  await editDialog
    .getByRole("button", { name: "采用最新版本，继续核对" })
    .click();
  assert.equal(
    await editDialog
      .getByRole("button", { name: "确认更新同一待办" })
      .isDisabled(),
    false,
  );
  await click("确认更新同一待办", editDialog);
  await editDialog.waitFor({ state: "hidden" });
  const afterConflict = (await api("/reminders?kb_id=" + kb.kb_id)).json.data;
  assert.equal(afterConflict.length, 1);
  assert.equal(afterConflict[0].reminder_id, reminderId);
  assert.equal(afterConflict[0].title, "报名答辩");
  assert.equal(afterConflict[0].version, 3);
  assert.equal(
    Date.parse(afterConflict[0].due_at),
    Date.parse(`${localStamp(3, "18")}:00+08:00`),
  );

  await page.locator(".nav-link").filter({ hasText: "消息中心" }).click();
  await page.getByText("2 条消息", { exact: true }).waitFor();
  for (const box of await page.locator("article input[type=checkbox]").all())
    await box.check();
  await click("提取待办（2）");
  await page.locator(".suggestion-card").first().waitFor();
  assert.equal(await page.locator(".suggestion-card").count(), 2);
  await page
    .locator(".suggestion-card")
    .filter({ hasText: "报名答辩" })
    .getByRole("button", { name: "核对并处理" })
    .click();
  const rescheduleDialog = page.locator(".el-dialog").filter({
    has: page.getByLabel("选择新建或更新已有待办"),
  });
  const targetSelect = rescheduleDialog.getByLabel("选择新建或更新已有待办");
  await targetSelect.selectOption({ index: 1 });
  await rescheduleDialog
    .getByRole("heading", { name: "新旧差异", exact: true })
    .waitFor();
  const rescheduleText = await rescheduleDialog.textContent();
  assert.match(rescheduleText, new RegExp(`${dateAfter(3)} 18:00`));
  assert.match(rescheduleText, new RegExp(`${dateAfter(4)} 12:00`));
  assert.match(rescheduleText, /确认后 PATCH 同一条待办/);
  await capture(rescheduleDialog, {
    path: evidenceDir + "reschedule-diff-desktop.png",
  });
  await click("确认更新同一待办", rescheduleDialog);
  await rescheduleDialog.waitFor({ state: "hidden" });
  target = (await api("/reminders?kb_id=" + kb.kb_id)).json.data[0];
  assert.equal(target.reminder_id, reminderId);
  assert.equal(target.version, 4);
  assert.equal(
    Date.parse(target.due_at),
    Date.parse(`${localStamp(4, "12")}:00+08:00`),
  );
  assert.equal(
    reminderWrites.filter((item) => item.method === "POST").length,
    2,
  );
  await page.locator(".nav-link").filter({ hasText: "消息中心" }).click();
  await page.getByText("2 条消息", { exact: true }).waitFor();
  assert.equal(await page.locator(".suggestion-card").count(), 1);
  assert.match(
    await page.locator(".suggestion-card").textContent(),
    /提交项目报告/,
  );
  assert.doesNotMatch(
    await page.locator(".suggestion-card").textContent(),
    /报名答辩/,
  );
  await page.locator(".nav-link").filter({ hasText: "待办事项" }).click();

  const sources = (await api("/message-sources?kb_id=" + kb.kb_id)).json.data;
  const chatRows = (
    await api(
      "/chat-messages?kb_id=" + kb.kb_id + "&source_id=" + sources[0].source_id,
    )
  ).json.data;
  const near = await api("/reminders", "POST", {
    kb_id: kb.kb_id,
    title: "今晚提交材料",
    assignee: "红组",
    location: "学习通",
    evidence_ids: [chatRows[1].msg_id],
    request_id: crypto.randomUUID(),
    due_at: nearDue.toISOString(),
    remind_at: nearRemind.toISOString(),
  });
  assert.equal(near.status, 201);
  await page.getByLabel("刷新", { exact: true }).click();
  await page.getByText("今晚提交材料", { exact: true }).waitFor();
  await page.getByLabel("全部（2）", { exact: true }).click();
  await page.getByLabel(`今日（${todayCount}）`, { exact: true }).click();
  assert.equal(await page.locator(".task-row").count(), todayCount);
  await page.getByLabel("临近（24 小时）（1）", { exact: true }).click();
  assert.equal(await page.locator(".inbox article").count(), 1);
  const nearTime = page.locator(".task-row time");
  assert.match(
    await nearTime.getAttribute("title"),
    new RegExp("截止 " + nearDueText),
  );
  assert.equal(
    await nearTime.innerText(),
    `${Number(nearParts.month)}月${Number(nearParts.day)}日 ${nearParts.hour}:${nearParts.minute}`,
  );
  await page.getByLabel("逾期（0）", { exact: true }).click();
  await page.getByText("当前筛选下没有待办").waitFor();
  await page.getByLabel("已完成（0）", { exact: true }).click();
  await page.getByText("当前筛选下没有待办").waitFor();
  await page.getByLabel("全部（2）", { exact: true }).click();
  await capture(page, {
    path: evidenceDir + "reminder-filters-desktop.png",
    fullPage: true,
  });
  await page.reload();
  await page.getByRole("heading", { name: "前端验收库" }).waitFor();
  await page.locator(".nav-link").filter({ hasText: "待办事项" }).click();
  await page.getByText("今晚提交材料", { exact: true }).waitFor();
  await page.getByText("报名答辩", { exact: true }).waitFor();

  await page.locator(".nav-link").filter({ hasText: "智能问答" }).click();
  const questionScope = page.getByLabel("检索来源");
  async function onlySource(index) {
    await questionScope.click();
    const choices = page.locator(".qa-choices:visible");
    await choices.getByText("仅选").nth(index).click();
    await choices.getByText("确定").click();
    await choices.waitFor({ state: "hidden" });
  }
  await onlySource(1);
  await page.getByPlaceholder("输入问题").fill("报名答辩");
  await click("提问");
  await page.locator(".citation").first().waitFor();
  await onlySource(0);
  assert.ok(await page.locator(".citation").first().isVisible());
  assert.ok(await page.locator(".qa-entry[aria-current=true]").isVisible());

  await page.locator(".nav-link").filter({ hasText: "报告生成" }).click();
  await click("新建报告");
  const reportSource = page.getByLabel("报告来源");
  await reportSource.selectOption({ index: 1 });
  await page.getByLabel("报告开始时间").fill(localStamp(-2, "10", "05"));
  await page.getByLabel("报告结束时间").fill(localStamp(-2, "10"));
  assert.equal(
    await page.getByRole("button", { name: "生成会话摘要" }).isDisabled(),
    true,
  );
  await page.getByText("结束时间必须晚于开始时间。").waitFor();
  await page.getByLabel("报告结束时间").fill(localStamp(-1, "00"));
  await click("生成会话摘要");
  const chatAnalysis = page.locator(".analysis-result").filter({
    hasText: "聊天摘要",
  });
  await chatAnalysis.waitFor();
  assert.match(
    await chatAnalysis.textContent(),
    new RegExp(`红组请在 ${chineseDay(2)}`),
  );
  assert.doesNotMatch(await chatAnalysis.textContent(), /蓝组请在/);
  await page.getByPlaceholder("输入报告主题").fill("报名答辩");
  await click("生成报告");
  await page
    .locator("article.report-reader")
    .filter({ hasText: "报名答辩" })
    .waitFor();
  const report = page
    .locator("article.report-reader")
    .filter({ hasText: "报名答辩" });
  assert.match(
    await report.textContent(),
    new RegExp(
      `聊天会话：课程群 · ${dateAfter(-2)} 10:05 至 ${dateAfter(-1)} 00:00`,
    ),
  );
  await page.getByRole("button", { name: "专注阅读" }).click();
  assert.equal(await page.locator(".report-list").count(), 0);
  await page.getByRole("button", { name: "显示报告列表" }).click();
  await page.getByPlaceholder("搜索报告或会话").fill("课程群");
  await report.waitFor();
  await page.getByPlaceholder("搜索报告或会话").fill("不存在的会话");
  await page.getByText("没有匹配的报告").waitFor();
  await click("清空筛选");
  await click("附件");
  await page.getByText("没有匹配的报告").waitFor();
  await click("聊天");
  await report.getByRole("button", { name: "Markdown", exact: true }).click();
  const rawReport = await report.locator(".report-raw").textContent();
  assert.match(rawReport, /^# 报名答辩/);
  await click("阅读");
  await click("目录");
  await page.getByRole("menuitem", { name: "参考来源" }).click();
  await report.locator(".citation").first().click();
  await page
    .locator(".focus")
    .getByText(new RegExp(`红组请在 ${chineseDay(2)}`))
    .waitFor();
  await page.keyboard.press("Escape");
  const downloadPromise = page.waitForEvent("download");
  await report.getByRole("button", { name: "下载 Markdown" }).click();
  const download = await downloadPromise;
  assert.equal(download.suggestedFilename(), "报名答辩.md");
  assert.equal(await download.failure(), null);
  assert.equal(readFileSync(await download.path(), "utf8"), rawReport);
  await capture(page, {
    path: evidenceDir + "chat-report-desktop.png",
    fullPage: true,
  });

  await page.setViewportSize({ width: 1024, height: 768 });
  const overflow = await page.evaluate(() => ({
    width: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }));
  assert.ok(
    overflow.scroll <= overflow.width + 1,
    `桌面布局出现横向溢出：${overflow.scroll} > ${overflow.width}`,
  );
  assert.deepEqual(errors, []);
  console.log(
    "Browser feature regression OK: multi-suggestions, conflict, reschedule, filters, scoped summary/report",
  );
} finally {
  await context.close();
  await browser.close();
}
