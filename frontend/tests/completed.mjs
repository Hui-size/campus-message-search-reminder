// Use a disposable environment with mock RAG.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "chrome",
  args: ["--disable-gpu"],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 820 } });
page.setDefaultTimeout(10000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const click = (name) =>
  page.getByRole("button", { name, exact: true }).first().click();
async function create(name) {
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill(name);
  await click("创建");
  await page.locator(".chosen").filter({ hasText: name }).waitFor();
}
const confirm = (name) =>
  page
    .locator(".el-message-box")
    .getByRole("button", { name, exact: true })
    .click();
try {
  assert(process.env.SMOKE_URL, "请指定独立测试服务");
  await page.goto(process.env.SMOKE_URL);
  await page.getByPlaceholder("至少 3 个字符").fill("tasks_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("demo-groups-123");
  await click("注册并进入");
  await create("甲库");
  await create("乙库");
  await click("删除知识库「甲库」");
  await confirm("取消");
  await click("删除知识库「甲库」");
  await confirm("删除");
  await page.locator(".delete-library").nth(1).waitFor({ state: "detached" });
  assert.equal(await page.locator(".chosen").innerText(), "乙库");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("通知群");
  await click("创建会话");
  await page
    .locator("textarea")
    .fill("2026-12-21 10:00 | 张老师 | 提交项目报告");
  await click("导入文本");
  await page.locator(".mail-item").first().waitFor();
  assert.deepEqual(
    await page.locator(".source-picker option").allTextContents(),
    ["通知群 · 群聊"],
  );
  await page.evaluate(async () => {
    async function call(path, body, method = body ? "POST" : "GET") {
      const r = await fetch("/api/" + path, {
        method,
        headers: {
          Authorization: "Bearer " + sessionStorage.token,
          "Content-Type": "application/json",
        },
        body: JSON.stringify(body),
      });
      if (!r.ok) throw Error(await r.text());
      return (await r.json()).data;
    }
    const [{ kb_id }] = await call("kbs");
    const [{ source_id }] = await call("message-sources?kb_id=" + kb_id);
    const [{ msg_id }] = await call(
      "chat-messages?kb_id=" + kb_id + "&source_id=" + source_id,
    );
    for (const title of ["保留", "单删", "报告一", "报告二", "其他"]) {
      const { reminder_id } = await call("reminders", {
        kb_id,
        title,
        request_id: crypto.randomUUID(),
        evidence_ids: [msg_id],
        due_at: "2099-12-28T18:00:00+08:00",
        remind_at: "2099-12-28T17:00:00+08:00",
      });
      if (title !== "保留")
        await call(
          "reminders/" + reminder_id,
          { version: 1, status: "completed" },
          "PATCH",
        );
    }
  });
  await page.locator(".nav-link").filter({ hasText: "待办事项" }).click();
  const done = page.locator('[data-state="已完成"]');
  await done.locator(".task-row").nth(3).waitFor();
  await done.locator(".group-title").click();
  assert.equal(await done.locator(".task-row").count(), 0);
  await done.locator(".group-title").click();
  await done
    .locator(".task-row")
    .filter({ hasText: "单删" })
    .locator(".more")
    .click();
  await page.getByRole("menuitem", { name: "删除待办" }).click();
  await confirm("取消");
  assert.equal(await done.locator(".task-row").count(), 4);
  await done
    .locator(".task-row")
    .filter({ hasText: "单删" })
    .locator(".select-completed")
    .check();
  async function remove() {
    await done.locator(".completed-actions button").click();
    await confirm("删除");
  }
  await remove();
  await done.locator(".task-row").nth(3).waitFor({ state: "detached" });
  await click("筛选");
  await page.getByPlaceholder("按标题、负责人或地点筛选").fill("报告");
  await done.locator(".completed-actions input").check();
  await remove();
  await done.waitFor({ state: "detached" });
  await page.locator(".query-tag").click();
  await done.getByText("其他", { exact: true }).waitFor();
  await done.locator(".completed-actions input").check();
  await remove();
  await done.waitFor({ state: "detached" });
  await page.getByText("保留", { exact: true }).waitFor();
  await create("丙库");
  await click("删除知识库「丙库」");
  await confirm("删除");
  await page.locator(".chosen").filter({ hasText: "乙库" }).waitFor();
  await click("删除知识库「乙库」");
  await confirm("删除");
  await page.getByText("创建第一个知识库").waitFor();
  assert.deepEqual(errors, []);
  console.log("Completed tasks and library deletion OK");
} finally {
  await browser.close();
}
