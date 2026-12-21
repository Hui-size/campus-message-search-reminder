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
  page.on("pageerror", (e) => console.error(e));
  const click = (text) => page.getByText(text, { exact: true }).first().click();
  await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:5173");
  await page.getByPlaceholder("至少 3 个字符").fill("qa_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("mock-smoke");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("测试课程");
  await click("创建");
  await page
    .locator("input[type=file]")
    .setInputFiles({
      name: "demo.md",
      mimeType: "text/markdown",
      buffer: Buffer.from("文档样例"),
    });
  await click("分析");
  await page.getByText(/模拟摘要/).waitFor();
  await click("问答");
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
  console.log("Browser smoke OK");
} finally {
  await browser.close();
}
