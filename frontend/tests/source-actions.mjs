// Use a disposable environment with mock RAG.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "chrome",
  args: ["--disable-gpu"],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 820 } });
page.setDefaultTimeout(10000);
const errors = [],
  deletes = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("request", (r) => {
  if (r.method() === "DELETE") deletes.push(r.url());
});
const click = (name) =>
  page.getByRole("button", { name, exact: true }).first().click();
const message = (text) =>
  page.locator(".mail-item").filter({ hasText: text }).first().waitFor();
async function menu(action) {
  await click("会话管理");
  await page.getByRole("menuitem", { name: action }).click();
  await page.getByRole("dialog", { name: action }).waitFor();
}
try {
  await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:5173");
  await page.getByPlaceholder("至少 3 个字符").fill("group_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("demo-groups-123");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("群聊管理验证");
  await click("创建");
  for (const item of ["甲", "乙"]) {
    if (item === "乙") await click("新建会话");
    await page.getByPlaceholder("会话名称，如软件工程课程群").fill("同名群");
    await click("创建会话");
    await page
      .locator("textarea")
      .fill("2026-12-21 10:00 | 张老师 | " + item + "组提交项目报告");
    await click("导入文本");
    await message(item + "组");
  }
  assert.deepEqual(await page.locator(".source-picker option").allTextContents(), [
    "同名群（1） · 群聊", "同名群（2） · 群聊",
  ]);
  await menu("重命名会话");
  await page.getByPlaceholder("输入新的会话名称").fill("   ");
  assert.ok(await page.getByRole("button", { name: "保存名称" }).isDisabled());
  await page.getByPlaceholder("输入新的会话名称").fill("乙组新名称");
  await click("保存名称");
  await page
    .locator(".source-picker b")
    .getByText("乙组新名称", { exact: true })
    .waitFor();
  await message("乙组");
  await menu("清空聊天记录");
  await click("取消");
  await message("乙组");
  assert.equal(deletes.length, 0);
  await menu("清空聊天记录");
  await click("确认清空记录");
  await page.getByText(/会话暂无消息/).waitFor();
  assert.equal(
    await page.locator(".source-picker b").innerText(),
    "乙组新名称",
  );
  await click("导入记录");
  await page
    .locator("textarea")
    .fill("2026-12-21 10:00 | 张老师 | 乙组提交项目报告");
  await click("导入文本");
  await message("乙组");
  await menu("删除会话");
  if (process.env.LAYOUT_SHOTS)
    await page.screenshot({
      path: process.env.LAYOUT_SHOTS + "/confirm.png",
      animations: "disabled",
    });
  await click("取消");
  await message("乙组");
  assert.equal(deletes.length, 1);
  await menu("删除会话");
  await click("确认删除会话");
  await message("甲组");
  assert.equal(await page.locator(".source-picker option").count(), 1);
  await page.reload();
  await message("甲组");
  await menu("删除会话");
  await click("确认删除会话");
  await page.getByText("创建第一个会话").waitFor();
  assert.equal(deletes.length, 3);
  assert.deepEqual(errors, []);
  console.log("Source management OK");
} catch (e) {
  console.error((await page.locator("body").innerText()).slice(-500), errors);
  throw e;
} finally {
  await browser.close();
}
