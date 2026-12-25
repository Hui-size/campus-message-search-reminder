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
    <form
      @submit.prevent="
        enter(($event as SubmitEvent).submitter?.id === 'register')
      "
    >
      <div class="wordmark">
        <span class="logo"><Glyph name="logo" :size="25" /></span>Campus
      </div>
      <h1>登录校园工作空间</h1>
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
        ><Glyph
          name="shield"
          :size="15"
        />请使用测试密码，仅导入已获授权的脱敏资料。</small
      >
    </form>
  </main>
</template>
<style scoped>
.entry {
  min-height: 100dvh;
  display: grid;
  place-items: center;
  padding: 40px 24px;
  color: var(--dark);
}
form {
  width: min(352px, 100%);
}
.wordmark,
small {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
}
.wordmark {
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.6px;
}
h1 {
  text-align: center;
  font-size: 23px;
  font-weight: 600;
  margin: 20px 0 28px;
  letter-spacing: -0.5px;
}
label {
  font-weight: 500;
  font-size: 14px;
  margin: 18px 0 6px;
}
.el-input {
  --el-input-height: 40px;
}
form .el-button {
  width: 100%;
  height: 40px;
  margin: 10px 0 0;
}
form .el-button--primary {
  margin-top: 24px;
}
small {
  gap: 6px;
  font-size: 12px;
  margin: 22px 0 0;
}
</style>
