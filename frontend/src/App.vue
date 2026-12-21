<script setup lang="ts">
import { useSession } from "./stores/session";
const session = useSession();
</script>
<template>
  <header>
    <b>多源智能知识库与信息处理系统</b><span>本地联调 · 模拟数据</span>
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
