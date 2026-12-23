import { chromium } from "playwright-core";
import assert from "node:assert/strict";
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "chrome",
  headless: true,
  args: ["--disable-gpu", "--disable-background-networking"],
});
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const click = (text) => page.getByText(text, { exact: true }).first().click();
  await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:5173");
  await page.getByPlaceholder("至少 3 个字符").fill("qa_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("mock-smoke");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("测试课程");
  await click("创建");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("课程群");
  await click("创建会话");
  await page
    .locator("textarea")
    .fill(
      "2026-12-21 10:00 | 张老师 | 提交报告。\n2026-12-22 09:00 | 张老师 | 报告截止日期已调整。",
    );
  await click("导入文本");
  await click("上下文");
  await page.getByText("原消息与前后文").waitFor();
  await page.keyboard.press("Escape");
  await page.getByText("原消息与前后文").waitFor({ state: "hidden" });
  await page.getByPlaceholder("搜索消息正文").fill("截止");
  await page.getByText("1 条消息").waitFor();
  await page.locator("article input[type=checkbox]").check();
  await click("提取待办（1）");
  await click("核对并处理");
  await click("忽略此建议");
  await click("提取待办（1）");
  await click("核对并处理");
  await page
    .locator("input[type=datetime-local]")
    .first()
    .fill("2099-12-28T18:00");
  await page
    .locator("input[type=datetime-local]")
    .last()
    .fill("2020-12-28T17:00");
  await click("确认创建");
  await click("标为已读");
  await page.getByText(/（已读）/).waitFor();
  await click("完成");
  await page.getByText("已完成", { exact: true }).waitFor();
  await click("资料");
  await page.locator("input[type=file]").setInputFiles({
    name: "demo.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("文档样例"),
  });
  await page
    .locator("article")
    .filter({ hasText: "demo.md" })
    .getByText("分析")
    .click();
  await page
    .locator("article")
    .filter({ hasText: "demo.md" })
    .locator(".analysis-result")
    .filter({ hasText: /摘要：\s*文档样例/ })
    .waitFor();
  await click("问答");
  const scope = page.getByLabel("检索来源");
  await scope.selectOption({ index: 1 });
  await page.getByPlaceholder("全部发送人").fill("张老师");
  await page
    .locator(".scope input[type=datetime-local]")
    .last()
    .fill("2026-12-22T00:00");
  await page.getByPlaceholder("输入问题").fill("报告");
  await click("提问");
  await page
    .getByText(/查看原消息/)
    .first()
    .waitFor();
  assert.equal(await page.locator(".citation").count(), 1);
  await page.locator(".citation").click();
  await page.getByText("引用原文与上下文").waitFor();
  await page.locator(".focus").getByText("提交报告。").waitFor();
  await page.keyboard.press("Escape");
  await page.getByText("引用原文与上下文").waitFor({ state: "hidden" });
  await scope.selectOption({ index: 0 });
  await page.getByPlaceholder("输入问题").fill("文档");
  await click("提问");
  await page.getByText(/本地 · demo.md/).waitFor();
  await click("报告");
  await page.getByPlaceholder("输入报告主题").fill("课程总结");
  await click("生成报告");
  const pending = page.waitForEvent("download");
  await click("下载 Markdown");
  const result = await pending;
  assert.match(result.suggestedFilename(), /\.md$/);
  assert.equal(await result.failure(), null);
  assert.deepEqual(errors, []);
  console.log("Browser smoke OK");
} finally {
  await browser.close();
}
