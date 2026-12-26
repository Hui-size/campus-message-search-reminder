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
  const capture = async (name) => {
    if (process.env.LAYOUT_SHOTS)
      await page.screenshot({
        path: process.env.LAYOUT_SHOTS + "/" + name + ".png",
      });
  };
  await page.locator("#username").waitFor();
  assert.equal(await page.getByLabel("使用示例").count(), 0);
  const loginBox = await page.locator(".entry form").boundingBox();
  assert.ok(
    Math.abs(loginBox.x + loginBox.width / 2 - page.viewportSize().width / 2) <
      2,
  );
  await capture("login");
  const username = "qa_" + Date.now();
  await page.getByPlaceholder("至少 3 个字符").fill(username);
  await page.getByPlaceholder("至少 8 个字符").fill("mock-smoke");
  await page.route(
    "**/api/kbs",
    (route) =>
      route.fulfill({ status: 503, json: { message: "测试加载失败" } }),
    { times: 1 },
  );
  await click("注册并进入");
  await page.getByText("知识库加载失败", { exact: true }).waitFor();
  assert.equal(await page.getByText("创建第一个知识库").count(), 0);
  await click("重新加载");
  await page.getByText("创建第一个知识库").waitFor();
  await click("＋ 新建知识库");
  const prompt = page.locator(".el-message-box");
  assert.ok((await prompt.boundingBox()).width <= 421);
  await prompt.locator("input").fill("   ");
  await click("创建");
  await prompt.locator(".el-message-box__errormsg").waitFor();
  await prompt.locator("input").fill("测试课程");
  await click("创建");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("课程群");
  await click("创建会话");
  await page
    .locator("textarea")
    .fill(
      "2026-12-21 10:00 | 张老师 | 提交报告。\n2026-12-22 09:00 | 张老师 | 报告截止日期已调整。",
    );
  await click("导入文本");
  const messages = page.locator(".message-link");
  await messages.last().click();
  const body = page.locator(".original pre");
  assert.equal(await body.innerText(), "报告截止日期已调整。");
  await page.locator(".neighbor").getByText("提交报告。").waitFor();
  await page.getByRole("button", { name: "选中此消息" }).click();
  assert.equal(await page.locator(".mail-item input:checked").count(), 1);
  const toggle = page.locator(".reader-toggle");
  const list = page.locator(".mail-list");
  const width = (await list.boundingBox()).width;
  await page.locator(".el-message").first().waitFor({ state: "hidden" });
  await capture("open");
  await page.getByRole("button", { name: "收起消息详情" }).click();
  assert.equal(await body.isVisible(), false);
  assert.equal(await toggle.getAttribute("aria-expanded"), "false");
  assert.ok((await list.boundingBox()).width > width + 200);
  await messages.first().click();
  assert.equal(await body.isVisible(), false);
  assert.equal(await page.locator(".mail-item input:checked").count(), 1);
  await page.mouse.move(5, 5);
  const senderBox = await messages.first().locator("b").boundingBox();
  const previewBox = await messages
    .first()
    .locator(".mail-lines > .cut")
    .boundingBox();
  assert.ok(Math.abs(senderBox.y - previewBox.y) < 4);
  await capture("closed");
  await toggle.press("Enter");
  await body.waitFor();
  assert.equal(await body.innerText(), "提交报告。");
  assert.equal((await list.boundingBox()).width, width);
  await messages.last().click();
  await click("取消选中");
  await click("最早在前");
  assert.match(await messages.first().innerText(), /截止/);
  await click("筛选");
  const senderFilter = page.getByPlaceholder("选择或输入发送人");
  await senderFilter.fill("老师");
  await page
    .locator(".mail-filters")
    .getByText("张老师", { exact: true })
    .click();
  assert.equal(await senderFilter.inputValue(), "张老师");
  await page.getByLabel("截止日期").fill("2026-12-21");
  await page.getByText("匹配 1 条消息", { exact: true }).waitFor();
  await page.getByLabel("开始日期").fill("2026-12-21");
  await page.getByText("1 条消息", { exact: true }).waitFor();
  assert.equal(await body.innerText(), "提交报告。");
  await page.getByLabel("截止日期").fill("2026-12-22");
  await page.getByText("匹配 2 条消息", { exact: true }).waitFor();
  await page.getByLabel("开始日期").fill("2026-12-22");
  await page.getByText("匹配 1 条消息", { exact: true }).waitFor();
  const navigate = (name) =>
    page.locator(".nav-link").filter({ hasText: name }).click();
  await navigate("待办事项");
  await navigate("消息中心");
  await page.getByText("1 条消息", { exact: true }).waitFor();
  assert.equal(await body.innerText(), "报告截止日期已调整。");
  await page.getByRole("button", { name: "刷新消息" }).click();
  await page.locator(".tool.active").filter({ hasText: "筛选" }).click();
  assert.equal(await page.getByLabel("开始日期").inputValue(), "2026-12-22");
  assert.equal(await page.getByLabel("截止日期").inputValue(), "2026-12-22");
  await page.getByLabel("开始日期").fill("2026-12-23");
  await page.getByText("截止日期不能早于开始日期").waitFor();
  await click("重置筛选");
  assert.equal(await senderFilter.inputValue(), "");
  await page.getByText("2 条消息", { exact: true }).waitFor();
  assert.equal(await body.innerText(), "提交报告。");
  await page.locator(".reader-title strong").click();
  await messages.first().click();
  await click("上下文");
  await page.getByText("原消息与前后文").waitFor();
  await page.keyboard.press("Escape");
  await page.getByText("原消息与前后文").waitFor({ state: "hidden" });
  await page.getByPlaceholder("搜索消息正文").fill("截止");
  await page.getByText("1 条消息", { exact: true }).waitFor();
  assert.equal(await page.locator(".mail-lines mark").innerText(), "截止");
  await page.setViewportSize({ width: 390, height: 844 });
  // A narrow window keeps the desktop navigation and both reading panes.
  for (const selector of [".campus-nav", ".mail-list", ".mail-reader"])
    assert.ok(await page.locator(selector).isVisible());
  assert.equal(await page.locator(".mobile-menu, .return-list").count(), 0);
  assert.equal(await body.innerText(), "报告截止日期已调整。");
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.locator("article input[type=checkbox]").check();
  await toggle.click();
  await click("提取待办（1）");
  await page.getByRole("button", { name: "收起待办建议" }).waitFor();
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
  const alert = page.locator(".reminder-alert");
  await alert.getByText(/提醒时间.*2020-12-28 17:00/).waitFor();
  await page.keyboard.press("Escape");
  await alert.getByText("暂时关闭").click();
  await alert.waitFor({ state: "hidden" });
  await page.locator(".task-row .more").first().click();
  await click("标为已读");
  await page.locator(".task-info svg").waitFor({ state: "hidden" });
  await page.locator(".task-info").click();
  await page.getByText(/（已读）/).waitFor();
  await page.keyboard.press("Escape");
  await page.getByText(/（已读）/).waitFor({ state: "hidden" });
  await page.locator(".task-row .ring").click();
  await page.getByText("已完成", { exact: true }).waitFor();
  // Manually created tasks must be linked to a real message in the current library.
  await click("新建待办");
  await page
    .locator(".search-results button")
    .filter({ hasText: "截止日期" })
    .click();
  await click("下一步");
  const editor = page.locator(".el-dialog").filter({ hasText: "任务标题" });
  await editor.getByLabel("任务标题").fill("整理答辩清单");
  await editor.getByLabel("截止时间").fill("2099-05-06T15:30");
  await editor.getByLabel("提醒时间").fill("2099-05-06T15:00");
  await editor.getByRole("button", { name: "确认创建" }).click();
  await page
    .locator(".task-name")
    .filter({ hasText: "整理答辩清单" })
    .waitFor();
  await click("筛选");
  const search = page.getByPlaceholder("按标题、负责人或地点筛选");
  await search.fill("答辩清单");
  await page.locator(".task-row").nth(1).waitFor({ state: "hidden" });
  assert.equal(await page.locator(".task-row").count(), 1);
  await search.fill("");
  await page.locator(".task-row").nth(1).waitFor();
  await click("显示设置");
  await page.getByLabel("编号", { exact: true }).uncheck();
  await page.locator(".task-id").first().waitFor({ state: "hidden" });
  await click("排序");
  await page.getByRole("menuitem", { name: "最晚截止" }).click();
  await page.keyboard.press("Control+k");
  const command = page.getByPlaceholder(
    "搜索页面、知识库、当前库待办、会话和报告",
  );
  await command.fill("答辩清单");
  await command.press("Enter");
  await page.getByText("待办详情").waitFor();
  await page.keyboard.press("Escape");
  await page.getByText("待办详情").waitFor({ state: "hidden" });
  await page.locator(".nav-link").filter({ hasText: "资料管理" }).click();
  await page.locator("input[type=file]").setInputFiles({
    name: "demo.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("文档样例"),
  });
  const doc = page.locator(".doc-row").filter({ hasText: "demo.md" });
  await doc.getByRole("button", { name: "分析", exact: true }).click();
  await page
    .locator(".doc-detail .analysis-result")
    .filter({ hasText: /摘要\s*文档样例/ })
    .waitFor();
  await page.getByLabel("关闭资料详情").click();
  await page.getByPlaceholder("搜索文件或会话").fill("demo");
  assert.equal(await page.locator(".doc-row").count(), 1);
  await page.getByPlaceholder("搜索文件或会话").fill("不存在的资料");
  await page.getByText("没有匹配的资料").waitFor();
  await page.getByRole("button", { name: "清空筛选" }).click();
  await doc.waitFor();
  await page.locator(".doc-tabs").getByText("聊天记录 1").click();
  assert.equal(await doc.count(), 0);
  await page.locator(".doc-row").getByText("聊天摘要").click();
  await page.locator(".doc-detail .analysis-result").waitFor();
  await page.getByLabel("关闭资料详情").click();
  await page.locator(".doc-tabs").getByText("全部 2").click();
  await page.locator(".doc-tools").getByText("筛选").click();
  await page.locator(".doc-filter select").first().selectOption("Markdown");
  await doc.waitFor();
  assert.equal(await page.locator(".doc-row").count(), 1);
  await page.locator(".doc-filter").getByText("重置筛选").click();
  await page.locator(".doc-tools").getByText("筛选").click();
  await page.locator(".doc-filter").waitFor({ state: "hidden" });
  await page.setViewportSize({ width: 1024, height: 768 });
  await doc.locator(".doc-name").click();
  await page.locator(".doc-detail h3").filter({ hasText: "demo.md" }).waitFor();
  await page.getByLabel("关闭资料详情").click();
  await page.setViewportSize({ width: 1280, height: 720 });
  await doc.locator(".more").click();
  await page.getByRole("menuitem", { name: "删除" }).click();
  const confirmBox = page.locator(".el-message-box:visible");
  await confirmBox.getByText(/确认删除「demo.md」/).waitFor();
  await confirmBox.getByRole("button", { name: "取消" }).click();
  await doc.waitFor();
  await page.locator(".nav-link").filter({ hasText: "智能问答" }).click();
  const scope = page.getByLabel("检索来源");
  async function onlySource(index) {
    await scope.click();
    const choices = page.locator(".qa-choices:visible");
    await choices.getByText("仅选").nth(index).click();
    await choices.getByText("确定").click();
    await choices.waitFor({ state: "hidden" });
  }
  await onlySource(1);
  assert.equal(await page.locator(".qa-filter, .qa-scope").count(), 0);
  await page.getByPlaceholder("输入问题").fill("2026年12月21日的报告");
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
  await page.getByRole("button", { name: "新建对话" }).click();
  await onlySource(0);
  await page.getByPlaceholder("输入问题").fill("文档");
  await click("提问");
  await page.getByText(/本地 · demo.md/).click();
  await page.locator(".qa-context").getByText("文档样例").waitFor();
  await page.getByLabel("关闭引用").click();
  const searchHistory = page.getByPlaceholder("搜索会话标题");
  await searchHistory.fill("报告");
  assert.equal(await page.locator(".qa-entry").count(), 1);
  await page.locator(".qa-entry").click();
  await page.locator(".citation").waitFor();
  assert.equal(await page.locator(".qa-filter, .qa-scope").count(), 0);
  await page.locator(".qa-body .ref-num").first().click();
  await page.locator(".qa-context .focus").getByText("提交报告。").waitFor();
  await page.keyboard.press("Escape");
  await searchHistory.fill("");
  const question = page.getByPlaceholder("输入问题");
  await question.fill("报告");
  await question.press("Shift+Enter");
  assert.equal(await question.inputValue(), "报告\n");
  await question.press("Enter");
  await page.locator(".qa-message.assistant .qa-byline").nth(1).waitFor();
  assert.equal(await page.locator(".qa-entry").count(), 2);
  await page.getByRole("button", { name: "新建对话" }).click();
  await page.locator(".qa-empty").waitFor();
  assert.equal(await page.locator(".citation").count(), 0);
  await page.reload();
  await page.locator(".nav-link").filter({ hasText: "智能问答" }).click();
  await page.locator(".qa-entry").filter({ hasText: "报告" }).click();
  await page.getByText(/请核对上方检索范围/).waitFor();
  assert.match(await scope.innerText(), /普通附件/);
  const entry = page.locator(".qa-entry").filter({ hasText: "报告" });
  const answers = page.locator(".qa-message.assistant");
  await answers.nth(1).waitFor();
  await question.fill("报告提交");
  await onlySource(1);
  assert.equal(await page.locator(".qa-filter, .qa-scope").count(), 0);
  assert.equal(await question.inputValue(), "报告提交");
  assert.equal(await entry.getAttribute("aria-current"), "true");
  assert.equal(await answers.count(), 2);
  await page.locator(".qa-entry").filter({ hasText: "文档" }).click();
  await page.getByText(/本地 · demo.md/).first().waitFor();
  await entry.click();
  await answers.nth(1).waitFor();
  assert.match(await scope.innerText(), /课程群/);
  await scope.click();
  await page.locator(".qa-choices:visible").getByText("全选").click();
  await page.locator(".qa-choices:visible").getByText("确定").click();
  const sent = page.waitForRequest((r) => r.url().endsWith("/api/chat/stream"));
  await question.fill("文档报告");
  await question.press("Enter");
  const payload = (await sent).postDataJSON();
  assert.ok(payload.filters.include_attachments);
  await answers.nth(2).locator(".citation").first().waitFor();
  assert.equal(await page.locator(".qa-entry").count(), 2);
  assert.equal(await entry.getAttribute("aria-current"), "true");
  assert.equal(await answers.count(), 3);
  async function deleteHistory(confirm) {
    await entry.click({ button: "right" });
    await page.getByRole("menuitem", { name: "删除会话" }).click();
    await page.locator(".el-message-box:visible").getByText(confirm, { exact: true }).click();
  }
  await deleteHistory("取消");
  await entry.waitFor();
  await deleteHistory("删除");
  await entry.waitFor({ state: "detached" });
  await page.locator(".qa-empty").waitFor();
  assert.equal(await page.locator(".qa-entry").count(), 1);
  await scope.click();
  const choices = page.locator(".qa-choices:visible");
  await choices.getByText("全选").click();
  await choices.getByText("确定").click();
  await scope.getByText("已选 2 个来源").waitFor();
  await question.fill("报告");
  await question.press("Enter");
  await page.getByText(/本地 · demo.md/).first().waitFor();
  await page.getByText(/查看原消息/).first().waitFor();
  await page.reload();
  await navigate("智能问答");
  await page.locator(".qa-entry").nth(1).waitFor();
  assert.equal(await page.locator(".qa-entry").count(), 2);
  await page.locator(".nav-link").filter({ hasText: "报告生成" }).click();
  await click("新建报告");
  await page.getByPlaceholder("输入报告主题").fill("课程总结");
  await click("生成报告");
  const pending = page.waitForEvent("download");
  await click("下载 Markdown");
  const result = await pending;
  assert.match(result.suggestedFilename(), /\.md$/);
  assert.equal(await result.failure(), null);
  const account = page.getByRole("button", { name: "个人账户", exact: true });
  const options = page.locator("#account-options");
  const dots = await account.locator("svg").boundingBox();
  const clickDots = (offset = 0) =>
    page.mouse.click(
      dots.x + dots.width / 2 + offset,
      dots.y + dots.height / 2,
    );
  await clickDots();
  await options.waitFor();
  assert.equal(await options.locator("strong").innerText(), username);
  await clickDots();
  await options.waitFor({ state: "hidden" });
  await clickDots(16);
  await options.waitFor();
  await page.locator(".topline").click();
  await options.waitFor({ state: "hidden" });
  await account.press("Enter");
  await options.waitFor();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Escape");
  await options.waitFor({ state: "hidden" });
  assert.ok(await account.evaluate((el) => el === document.activeElement));
  await account.click();
  await click("退出登录");
  await page.getByLabel("用户名", { exact: true }).fill(username);
  const password = page.getByLabel("密码", { exact: true });
  await password.fill("incorrect");
  await click("登录");
  await page.locator(".el-message--error").first().waitFor();
  await password.fill("mock-smoke");
  await password.press("Enter");
  await page
    .locator(".campus-nav")
    .getByText("测试课程", { exact: true })
    .waitFor();
  await click("新建会话");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("阅读位置测试");
  await click("创建会话");
  await page.locator("textarea").fill(
    Array.from({ length: 130 }, (_, i) =>
      `2017-01-02 10:00 | 唐宁 | 项目记录第${i + 1}条`,
    ).join("\n"),
  );
  await click("导入文本");
  await page.getByText("130 条消息", { exact: true }).waitFor();
  await click("筛选");
  await page.getByLabel("开始日期").fill("2017-01-01");
  await page.getByLabel("截止日期").fill("2017-12-31");
  await page.locator(".reader-title strong").click();
  const scroll = page.locator(".mail-scroll");
  await scroll.evaluate((el) => (el.scrollTop = el.scrollHeight));
  await messages.nth(103).click();
  const selectedText = await body.innerText();
  const offset = await scroll.evaluate((el) => el.scrollTop);
  assert.ok(offset > 0);
  await navigate("智能问答");
  await navigate("消息中心");
  await messages.nth(103).locator("..").and(page.locator(".current")).waitFor();
  assert.equal(await body.innerText(), selectedText);
  assert.equal(await scroll.evaluate((el) => el.scrollTop), offset);
  await navigate("智能问答");
  await scope.click();
  const scopeBoxes = choices.locator('input[type="checkbox"]');
  await scopeBoxes.first().uncheck();
  assert.ok(await choices.getByText("确定").isDisabled());
  await scopeBoxes.nth(1).check();
  await scopeBoxes.nth(2).check();
  await choices.getByText("确定").click();
  await question.fill("我想知道2017年的发送的信息");
  await question.press("Enter");
  await page.getByText(/共有 130 条消息/).waitFor();
  await page.locator(".citation").nth(9).waitFor();
  assert.equal(await page.locator(".citation").count(), 10);
  await question.fill("2017年唐宁说了什么内容");
  await question.press("Enter");
  await page.getByText(/唐宁共发了 130 条/).waitFor();
  await page.locator(".citation").nth(19).waitFor();
  assert.equal(await page.locator(".citation").count(), 20);
  await deleteHistory("删除");
  await entry.waitFor({ state: "detached" });
  await page.getByText(/唐宁共发了 130 条/).waitFor();
  async function workspaceSearch(term) {
    await page
      .locator(".el-overlay:visible")
      .first()
      .waitFor({ state: "hidden" });
    await page.locator(".search-trigger").click();
    await command.fill(term);
    return page.locator(".el-dialog:visible .search-results button");
  }
  const current = page.getByLabel("当前会话", { exact: true });
  await (await workspaceSearch("课程群")).filter({ hasText: "群聊" }).click();
  await page.getByText("2 条消息", { exact: true }).waitFor();
  assert.match(await current.locator("option:checked").innerText(), /课程群/);
  await (await workspaceSearch("位置测试")).first().click();
  await page.getByText("130 条消息", { exact: true }).waitFor();
  assert.match(
    await current.locator("option:checked").innerText(),
    /阅读位置测试/,
  );
  await workspaceSearch("课程总结");
  await command.press("Enter");
  const heading = page.locator(".report-reader h1");
  await heading.filter({ hasText: "课程总结" }).waitFor();
  await command.waitFor({ state: "hidden" });
  await click("新建报告");
  await page.getByPlaceholder("输入报告主题").fill("文档报告");
  await click("生成报告");
  await heading.filter({ hasText: "文档报告" }).waitFor();
  await page.getByPlaceholder("搜索报告或会话").fill("没有这份报告");
  await heading.waitFor({ state: "hidden" });
  await (await workspaceSearch("课程总结")).filter({ hasText: "报告" }).click();
  await heading.waitFor();
  assert.equal(await heading.innerText(), "课程总结");
  await click("＋ 新建知识库");
  await prompt.locator("input").fill("独立知识库");
  await click("创建");
  await page.getByText("创建第一个会话", { exact: true }).waitFor();
  const other = await workspaceSearch("课程总结");
  await page.getByText("没有匹配的结果", { exact: true }).waitFor();
  assert.equal(await other.count(), 0);
  await command.fill("阅读位置测试");
  assert.equal(await other.count(), 0);
  await command.fill("测试课程");
  await other.filter({ hasText: "知识库" }).click();
  await page.getByLabel("当前会话", { exact: true }).waitFor();
  await (await workspaceSearch("课程总结")).first().click();
  await heading.filter({ hasText: "课程总结" }).waitFor();
  assert.deepEqual(errors, []);
  console.log("Browser smoke OK");
} finally {
  await browser.close();
}
