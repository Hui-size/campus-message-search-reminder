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
  await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:5173");
  await page.getByPlaceholder("至少 3 个字符").fill("real_tasks_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("mock-real-tasks");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("真实建议接口库");
  await click("创建");
  await page
    .getByPlaceholder("会话名称，如软件工程课程群")
    .fill("两件事样例群");
  await click("创建会话");

  const first = dateAfter(1),
    second = dateAfter(2),
    sent = dateAfter(-1).iso;
  await page
    .locator("textarea")
    .fill(
      `${sent} 10:00 | 张老师 | 蓝组请在 ${first.chinese} 17:00 前提交项目报告到学习通。\n${sent} 10:10 | 李老师 | 红组请在 ${second.chinese} 12:00 前报名答辩。`,
    );
  await click("导入文本");
  await page.getByText("2 条消息", { exact: true }).waitFor();

  for (const box of await page.locator("article input[type=checkbox]").all())
    await box.check();
  await click("提取待办（2）");
  await page.locator(".suggestion-card").first().waitFor();
  assert.equal(await page.locator(".suggestion-card").count(), 2);
  const cards = page.locator(".suggestion-card");
  const report = cards.filter({ hasText: "提交项目报告" });
  const defense = cards.filter({ hasText: "报名答辩" });
  assert.equal(await report.count(), 1);
  assert.equal(await defense.count(), 1);
  assert.match(await report.textContent(), new RegExp(`${first.iso} 17:00`));
  assert.match(await report.textContent(), /到学习通/);
  assert.match(await defense.textContent(), new RegExp(`${second.iso} 12:00`));
  assert.doesNotMatch(await defense.textContent(), /到学习通/);

  const kb = (await api("/kbs")).data[0];
  assert.deepEqual((await api("/reminders?kb_id=" + kb.kb_id)).data, []);
  assert.deepEqual(errors, []);
  console.log(
    "Real suggestion API OK: two tasks displayed with independent evidence and no automatic writes",
  );
} finally {
  await browser.close();
}
