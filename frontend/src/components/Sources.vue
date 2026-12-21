<script setup lang="ts">
import type { Model } from "../api";
defineProps<{ items: Model["Source"][] }>();
</script>
<template>
  <div class="source" v-for="s in items" :key="s.ref">
    [{{ s.ref }}]
    <template v-if="s.type === 'local'"
      >本地 · {{ s.source }}
      {{ s.page ? "第 " + s.page + " 页" : "" }}</template
    >
    <a
      v-else-if="/^https?:\/\//.test(s.url)"
      :href="s.url"
      target="_blank"
      rel="noopener noreferrer"
      >网络 · {{ s.title }}</a
    >
  </div>
</template>
