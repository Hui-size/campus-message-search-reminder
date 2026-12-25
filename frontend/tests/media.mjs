// Run on an isolated SQLite test server. Set SMOKE_URL and MEDIA_FIXTURES.
// test.png: Chinese text 请在周五提交课程报告.
// test.wav: test_wavs/0.wav from the pinned Paraformer archive.
// test.mp4: the same recording as AAC. mute.mp4: a video without an audio track.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { join } from "node:path";
const dir = process.env.MEDIA_FIXTURES;
assert.ok(dir && process.env.SMOKE_URL, "Set MEDIA_FIXTURES and SMOKE_URL");
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "chrome",
  args: ["--disable-gpu"],
});
const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const click = (name) =>
  page.getByRole("button", { name, exact: true }).first().click();
try {
  await page.goto(process.env.SMOKE_URL);
  await page.getByPlaceholder("至少 3 个字符").fill("media_" + Date.now());
  await page.getByPlaceholder("至少 8 个字符").fill("test-media-123");
  await click("注册并进入");
  await click("＋ 新建知识库");
  await page.locator(".el-message-box input").fill("课程测试");
  await click("创建");
  await page.getByPlaceholder("会话名称，如软件工程课程群").fill("测试群");
  await click("创建会话");
  const file = page.getByLabel("选择图片、语音或视频");
  const body = page.getByPlaceholder("校对识别文字");
  for (const [index, ext] of ["png", "wav", "mp4"].entries()) {
    if (index) await click("导入记录");
    await click("图片 / 语音 / 视频");
    if (!index) {
      await file.setInputFiles(join(dir, "mute.mp4"));
      await page.getByText(/未找到音轨/).waitFor();
    }
    await file.setInputFiles(join(dir, "test." + ext));
    await body.waitFor();
    const result = await body.inputValue();
    assert.match(result, index ? /研究感兴趣/ : /周五提交课程报告/);
    assert.ok(
      await page.getByRole("button", { name: "导入消息" }).isDisabled(),
    );
    await page.getByPlaceholder("填写原发送人").fill("张老师");
    await page
      .getByLabel("发送时间（北京时间）")
      .fill("2026-12-21T10:0" + index);
    if (!index && process.env.LAYOUT_SHOTS) {
      await body.focus();
      await page.screenshot({
        path: join(process.env.LAYOUT_SHOTS, "media.png"),
        animations: "disabled",
      });
    }
    if (index === 1) {
      await click("加入文本一起编辑");
      assert.match(
        await page.locator(".mail-import textarea").inputValue(),
        /张老师 \| \[语音\]/,
      );
      await click("导入文本");
    } else await click("导入消息");
    await page.locator(".mail-item").nth(index).waitFor();
    console.log(ext, result);
  }
  await page.getByPlaceholder("搜索消息正文").fill("周五提交");
  await page.locator(".mail-item mark").waitFor();
  assert.equal(await page.locator(".mail-item").count(), 1);
  assert.deepEqual(errors, []);
  console.log("media import and search passed");
} catch (e) {
  console.error((await page.locator("body").innerText()).slice(-500));
  throw e;
} finally {
  await browser.close();
}
