import { chromium } from "playwright-core";
import assert from "node:assert/strict";

const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "msedge",
  headless: true,
  args: ["--disable-gpu", "--disable-background-networking"],
});
const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
page.setDefaultTimeout(60_000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const imports = [];
page.on("request", (request) => {
  if (
    request.method() === "POST" &&
    request.url().includes("/api/chat-imports")
  )
    imports.push(request);
});

const prefix = "2026-12-21 10:00 | 张老师 | ";
function chatOfSize(bytes) {
  const prefixBytes = Buffer.byteLength(prefix, "utf8");
  return prefix + "a".repeat(bytes - prefixBytes);
}
async function click(text) {
  await page.getByRole("button", { name: text, exact: true }).first().click();
}
async function createGroup(name) {
  await click("新建会话");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill(name);
  await click("创建会话");
}
async function pasteAndImport(size, name) {
  await page.locator("textarea").fill(chatOfSize(size));
  const accepted = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().includes("/api/chat-imports"),
  );
  await click("导入文本");
  const response = await accepted;
  assert.equal(response.status(), 202);
  await page.getByText("1 条消息", { exact: true }).waitFor();
  assert.match(
    await page.locator(".import-status").textContent(),
    /已可用/,
    `${name} 应在限内完成导入`,
  );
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
  await page.getByPlaceholder("至少 3 个字符").fill("upload_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("mock-upload-limit");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("粘贴边界库");
  await click("创建");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("1MiB课程群");
  await click("创建会话");

  await pasteAndImport(1024 * 1024, "1 MiB");
  await createGroup("2MiB课程群");
  await pasteAndImport(2 * 1024 * 1024, "2 MiB");

  await createGroup("超限课程群");
  await page.locator("textarea").fill(chatOfSize(2 * 1024 * 1024 + 1));
  await click("导入文本");
  await page
    .getByText("聊天文本最多 2 MiB，请分批导入。", { exact: true })
    .waitFor();
  await page.waitForTimeout(300);
  assert.equal(imports.length, 2, "超限粘贴应在前端拦截，不再发送请求");
  assert.match(await page.locator(".import-status").textContent(), /已可用/);
  assert.equal(await page.getByText("1 条消息", { exact: true }).count(), 0);

  const kb = (await api("/kbs")).data[0];
  const sources = (await api("/message-sources?kb_id=" + kb.kb_id)).data;
  assert.equal(sources.length, 3);
  for (const name of ["1MiB课程群", "2MiB课程群"]) {
    const source = sources.find((item) => item.name === name);
    assert.ok(source, `${name} 应存在`);
    const rows = (
      await api(
        "/chat-messages?kb_id=" + kb.kb_id + "&source_id=" + source.source_id,
      )
    ).data;
    assert.equal(rows.length, 1);
  }
  const oversized = sources.find((source) => source.name === "超限课程群");
  assert.equal(
    (
      await api(
        "/chat-messages?kb_id=" +
          kb.kb_id +
          "&source_id=" +
          oversized.source_id,
      )
    ).data.length,
    0,
    "超限批次不得留下半批消息",
  );
  assert.deepEqual(errors, []);
  console.log(
    "Paste size boundary OK: 1 MiB and 2 MiB accepted, 2 MiB + 1 byte blocked",
  );
} finally {
  await browser.close();
}
