// Use an isolated server and synthetic messages only.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
assert.ok(process.env.SMOKE_URL);
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "msedge",
  args: ["--disable-gpu"],
});
try {
  const page = await browser.newPage({
    viewport: { width: 1200, height: 850 },
  });
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  let imports = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/api/chat-imports")) imports++;
  });
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).first().click();
  const field = (name) => page.getByLabel(name, { exact: true }).first();
  await page.goto(process.env.SMOKE_URL);
  await page.getByPlaceholder("至少 3 个字符").fill("flex_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("mock-preview");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("格式测试");
  await click("创建");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("课程群");
  await click("创建会话");
  const area = page.locator(".mail-import textarea").first();
  const text =
    "张老师 2026年12月21日 下午2:30\n本周交报告\n提交方式：学习通\n小李：收到";
  await area.fill(text);
  await click("导入文本");
  await page.getByText("预览校对 · 共 2 条").waitFor();
  assert.equal(await field("时间").inputValue(), "14:30");
  assert.equal(
    await field("消息正文").inputValue(),
    "本周交报告\n提交方式：学习通",
  );
  await click("确认导入");
  await page.getByText(/请补齐发送人/).waitFor();
  assert.equal(imports, 0);
  await click("返回");
  assert.equal(await area.inputValue(), text);
  await area.fill("甲：开会\n乙：收到\n丙：明白\n丁：OK\n戊：好的");
  await click("导入文本");
  await page.getByText("预览校对 · 共 5 条").waitFor();
  await field("统一日期").fill("2026-12-22");
  await field("统一时间").fill("11:22");
  await click("补齐空项");
  await click("下一页");
  assert.equal(await field("发送人").inputValue(), "戊");
  assert.equal(await field("日期").inputValue(), "2026-12-22");
  await click("并入上一条");
  await page.getByText("预览校对 · 共 4 条").waitFor();
  assert.equal(await page.getByLabel("消息正文", { exact: true }).last().inputValue(), "OK\n戊：好的");
  await click("返回");
  await area.fill("");
  await field("上传聊天记录").setInputFiles(
    fileURLToPath(
      new URL(
        "../../backend/tests/fixtures/chat-preview.xlsx",
        import.meta.url,
      ),
    ),
  );
  await page.getByText("预览校对 · 共 1 条").waitFor();
  assert.equal(await field("发送人").inputValue(), "甲");
  await click("返回");
  await area.fill(text + "\n2026/12/21 14:35:40 小王(12345)\n好");
  await click("预览校对");
  await page.getByText("预览校对 · 共 3 条").waitFor();
  await field("统一时间").fill("14:32");
  await click("补齐空项");
  assert.equal(await field("时间").inputValue(), "14:30");
  await page.getByLabel("消息正文", { exact: true }).last().fill("收到通知");
  await click("确认导入");
  await page.getByText("3 条消息", { exact: true }).waitFor();
  await page
    .locator(".mail-item")
    .filter({ hasText: "收到通知" })
    .first()
    .waitFor();
  assert.equal(imports, 1);
  assert.deepEqual(errors, []);
  console.log("Chat preview OK");
} finally {
  await browser.close();
}
