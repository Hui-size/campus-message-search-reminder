import { chromium } from "playwright-core";
import assert from "node:assert/strict";
assert(process.env.SMOKE_URL, "请指定独立测试环境");
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "chrome",
  args: ["--disable-gpu"],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 820 } });
page.setDefaultTimeout(6000);
const errors = [],
  writes = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("request", (r) => {
  if (r.method() === "POST" && r.url().endsWith("/reminders"))
    writes.push(r.postDataJSON());
});
const click = (name) =>
  page.getByRole("button", { name, exact: true }).first().click();
try {
  await page.goto(process.env.SMOKE_URL);
  await page.getByPlaceholder("至少 3 个字符").fill("picker_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("temp-test-1200");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("测试库");
  await click("创建");
  await page
    .getByPlaceholder("会话名称，如软件工程课程群")
    .fill("课程项目跟进群");
  await click("创建会话");
  const messages = [
    "2023-02-25 09:00 | 许老师 | 请核对课程项目第 0421 号记录的日期和负责人。",
    "2023-02-26 09:00 | 乔同学 | 第 0422 号记录我已核对，原始照片已归档。",
    "2023-02-27 09:00 | 许老师 | 第 0423 号的备注请保留，后续汇总时需要引用。",
    ...Array.from(
      { length: 100 },
      (_, i) => "2023-02-28 09:00 | 乔同学 | 普通消息" + i,
    ),
  ];
  await page.locator("textarea").fill(messages.join("\n"));
  await click("导入文本");
  await page.getByText("103 条消息", { exact: true }).waitFor();
  const check = page.locator(".mail-item input[type=checkbox]");
  await check.nth(0).check();
  await check.nth(2).check();
  await click("提取待办（2）");
  await page.locator(".suggestion-card").nth(1).waitFor();
  assert.deepEqual(
    await page.locator(".suggestion-heading strong").allTextContents(),
    ["核对课程项目第 0421 号记录的日期和负责人", "保留第 0423 号的备注"],
  );
  await click("核对并处理");
  const editor = page
    .locator(".el-dialog:visible")
    .filter({ hasText: "任务标题" });
  assert.equal(await editor.getByLabel("截止时间").inputValue(), "");
  await page.keyboard.press("Escape");
  await editor.waitFor({ state: "hidden" });
  await click("清空选择");
  await check.nth(1).check();
  await click("提取待办（1）");
  await page
    .locator(".el-message-box")
    .getByRole("button", { name: "手动创建" })
    .click();
  await editor.waitFor();
  assert.equal(await editor.locator(".evidence pre").count(), 1);
  await page.keyboard.press("Escape");
  await editor.waitFor({ state: "hidden" });
  await click("清空选择");
  await check.nth(0).check();
  await check.nth(2).check();
  await page.locator(".manual-task").click();
  await editor.waitFor();
  assert.equal(await editor.locator(".evidence pre").count(), 2);
  await page.keyboard.press("Escape");
  await editor.waitFor({ state: "hidden" });
  await page.locator(".nav-link").filter({ hasText: "待办事项" }).click();
  await click("新建待办");
  const picker = page.getByRole("dialog", { name: "新建待办 · 选择原消息" });
  const filter = picker.getByPlaceholder("搜索发送人或消息内容");
  const more = picker.getByRole("button", { name: "加载更多" });
  await more.click();
  const choices = picker.locator(".message-picker button[aria-pressed]");
  await choices.nth(102).waitFor({ state: "attached" });
  await choices.evaluateAll((buttons) =>
    buttons.slice(0, 100).forEach((b) => b.click()),
  );
  assert.ok(await choices.nth(100).isDisabled());
  await picker.getByText("清空选择").click();
  assert.ok(await picker.getByRole("button", { name: "下一步" }).isDisabled());
  await filter.fill("0421");
  await picker.locator(".message-picker button").first().click();
  await filter.fill("0423");
  await picker.locator(".message-picker button").first().click();
  await picker.getByText("仅看已选").click();
  assert.equal(await picker.locator(".message-picker button").count(), 2);
  if (process.env.LAYOUT_SHOTS)
    await picker.screenshot({ path: process.env.LAYOUT_SHOTS + "/picker.png" });
  await click("下一步");
  await editor.waitFor();
  assert.equal(await editor.locator(".evidence pre").count(), 2);
  assert.equal(writes.length, 0);
  await editor.getByLabel("任务标题").fill("核对并保留记录");
  await editor.getByLabel("截止时间").fill("2099-05-06T15:30");
  await editor.getByLabel("提醒时间").fill("2099-05-06T15:00");
  await editor.getByRole("button", { name: "确认创建" }).click();
  await page
    .locator(".task-name")
    .filter({ hasText: "核对并保留记录" })
    .waitFor();
  assert.equal(writes.length, 1);
  assert.equal(new Set(writes[0].evidence_ids).size, 2);
  assert.deepEqual(errors, []);
  console.log("Task suggestions, manual fallback and multi-selection OK");
} catch (e) {
  console.error((await page.locator("body").innerText()).slice(-400), errors);
  throw e;
} finally {
  await browser.close();
}
