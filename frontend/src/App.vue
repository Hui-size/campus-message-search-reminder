<script setup lang="ts">
import { useSession } from "./stores/session";
const session = useSession();
</script>
<template>
  <header>
    <b>聊天记录检索与待办提醒</b><span>本地联调 · 重启清空</span>
    <el-button
      v-if="session.token"
      text
      @click="
        session.setToken('');
        $router.replace('/login');
      "
      >退出</el-button
    >
  </header>
  <router-view />
</template>
