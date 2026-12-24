<script setup lang="ts">
import Glyph from "../components/Glyph.vue";
import { reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { api, notify, type Model } from "../api";
import { useSession } from "../stores/session";
const form = reactive({ username: "", password: "" }),
  busy = ref<"login" | "register" | null>(null);
const session = useSession(),
  router = useRouter();
async function enter(register = false) {
  if (busy.value) return;
  busy.value = register ? "register" : "login";
  try {
    if (register) await api("/auth/register", "POST", form);
    const data = await api<Model["Token"]>("/auth/login", "POST", form);
    session.setToken(data.access_token);
    await router.replace("/");
  } catch (e) {
    notify(e);
  } finally {
    busy.value = null;
  }
}
</script>
<template>
  <main class="entry">
    <section>
      <form
        @submit.prevent="
          enter(($event as SubmitEvent).submitter?.id === 'register')
        "
      >
        <div class="wordmark">
          <span class="logo"><Glyph name="logo" :size="25" /></span>Campus
        </div>
        <h1>进入校园工作空间</h1>
        <p>首次使用时，填写用户名和密码即可注册。</p>
        <label for="username">用户名</label>
        <el-input
          id="username"
          v-model="form.username"
          autocomplete="username"
          required
          minlength="3"
          placeholder="至少 3 个字符"
          ><template #prefix><Glyph name="person" :size="17" /></template
        ></el-input>
        <label for="password">密码</label>
        <el-input
          id="password"
          v-model="form.password"
          autocomplete="current-password"
          required
          minlength="8"
          type="password"
          show-password
          placeholder="至少 8 个字符"
          ><template #prefix><Glyph name="lock" :size="17" /></template
        ></el-input>
        <el-button
          native-type="submit"
          type="primary"
          :loading="busy === 'login'"
          :disabled="busy !== null"
          >登录</el-button
        >
        <el-button
          native-type="submit"
          :loading="busy === 'register'"
          :disabled="busy !== null"
          id="register"
          >注册并进入</el-button
        >
        <small
          ><Glyph name="shield" :size="16" /><span
            >请使用测试密码，演示环境重启后数据会清空。<br />仅导入已获授权的脱敏资料。</span
          ></small
        >
      </form>
    </section>
    <aside aria-label="使用示例">
      <div class="flow">
        <div class="caption">
          <Glyph name="chat" />软件工程课程群 <span>消息示例</span>
        </div>
        <div class="message">
          <b>张老师</b> <time>09:12</time>
          <p>
            蓝组同学，请在<mark>周五 18:00 前</mark
            >将课程报告提交到学习通。每组提交一份 PDF。
          </p>
        </div>
        <div class="step"><Glyph name="tasks" />提取待办</div>
        <div class="sample">
          <strong>提交课程报告</strong>
          <div>
            <Glyph name="bell" :size="15" />周五 18:00 <span>学习通</span
            ><Glyph name="people" :size="15" />蓝组
          </div>
        </div>
      </div>
    </aside>
  </main>
</template>
<style scoped>
.entry {
  min-height: 100dvh;
  display: grid;
  grid-template-columns: 1fr 1fr;
  color: var(--dark);
}
section,
aside {
  display: grid;
  place-items: center;
  padding: 40px 32px;
}
form {
  width: min(360px, 100%);
}
.wordmark,
.caption,
.sample div,
.step,
small {
  display: flex;
  align-items: center;
  gap: 10px;
}
.wordmark {
  font-size: 21px;
  font-weight: 700;
  letter-spacing: -0.6px;
}
h1 {
  font-size: 25px;
  margin: 34px 0 6px;
  letter-spacing: -0.6px;
}
form p {
  font-size: 13px;
  margin: 0 0 26px;
}
label {
  font-weight: 500;
  font-size: 14px;
  margin: 18px 0 6px;
}
.el-input {
  --el-input-height: 40px;
}
.el-button {
  width: 100%;
  height: 40px;
  margin: 10px 0 0;
}
.el-button--primary {
  margin-top: 26px;
}
small {
  align-items: start;
  line-height: 1.7;
  font-size: 12px;
  margin: 22px 0 0;
}
small svg {
  margin-top: 2px;
}
aside {
  background: var(--soft);
  border-left: 1px solid var(--line);
}
.flow {
  width: min(400px, 100%);
}
.caption {
  font-size: 14px;
  color: var(--ink);
  font-weight: 600;
  border-bottom: 1px solid var(--line);
  padding-bottom: 16px;
}
.caption span {
  margin-left: auto;
  font-size: 12px;
  color: var(--muted);
  font-weight: 400;
}
.message {
  margin: 24px 0 0 45px;
  position: relative;
  font-size: 14px;
}
.message::before {
  content: "张";
  position: absolute;
  left: -45px;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: #e5e5f3;
  color: #55568a;
  display: grid;
  place-items: center;
}
time {
  font-size: 12px;
  color: var(--muted);
  margin-left: 6px;
}
.message p {
  font-size: 16px;
  color: var(--ink);
  margin: 6px 0 0;
}
mark {
  color: #494e92;
  background: #e5e6f7;
  padding: 2px 3px;
}
.step {
  margin: 15px 0 15px 58px;
  font-size: 13px;
  color: var(--muted);
  padding: 22px 0;
  position: relative;
}
.step:before,
.step:after {
  content: "";
  position: absolute;
  left: 8px;
  height: 16px;
  border-left: 1px solid #c6c6cf;
  top: 0;
}
.step:after {
  top: auto;
  bottom: 0;
}
.step svg {
  color: var(--accent);
}
.sample {
  background: white;
  border: 1px solid var(--line);
  padding: 17px 20px;
  margin-left: 45px;
  border-radius: var(--radius);
}
.sample div {
  margin-top: 10px;
  color: var(--muted);
  gap: 6px;
  font-size: 13px;
}
.sample span {
  margin: 0 10px;
  border-inline: 1px solid var(--line);
  padding: 0 16px;
}
@media (max-width: 850px) {
  aside {
    display: none;
  }
  .entry {
    grid-template-columns: 1fr;
  }
}
</style>
