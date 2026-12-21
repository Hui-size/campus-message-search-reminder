<script setup lang="ts">
import { reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { api, notify, type Model } from "../api";
import { useSession } from "../stores/session";
const form = reactive({ username: "", password: "" }),
  busy = ref(false);
const session = useSession(),
  router = useRouter();
async function enter(register = false) {
  if (busy.value) return;
  busy.value = true;
  try {
    if (register) await api("/auth/register", "POST", form);
    const data = await api<Model["Token"]>("/auth/login", "POST", form);
    session.setToken(data.access_token);
    await router.replace("/");
  } catch (e) {
    notify(e);
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <main class="login">
    <small>KNOWLEDGE WORKSPACE</small>
    <h1>进入知识库</h1>
    <p>
      首次使用请注册测试账号。后端重启后数据清空，请勿填写真实密码或上传私人资料。
    </p>
    <form @submit.prevent="enter()">
      <label>用户名</label
      ><el-input v-model="form.username" placeholder="至少 3 个字符" />
      <label>密码</label
      ><el-input
        v-model="form.password"
        type="password"
        show-password
        placeholder="至少 8 个字符"
      />
      <div class="row">
        <el-button native-type="submit" type="primary" :loading="busy"
          >登录</el-button
        >
        <el-button @click="enter(true)" :disabled="busy">注册并进入</el-button>
      </div>
    </form>
  </main>
</template>
