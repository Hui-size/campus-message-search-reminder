<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from "vue";
import { api, notify, type Model } from "../api";
import { isAbortError } from "../api/polling";
import { useSession } from "../stores/session";
import { displayTime } from "../api/inbox";
const session = useSession();
const context = ref<Model["ChatContext"]>();
const props = defineProps<{ items: Model["Source"][] }>();
let alive = true,
  serial = 0,
  request: AbortController | undefined;
function cancelRequest() {
  serial++;
  request?.abort();
  request = undefined;
}
async function locate(source: Model["ChatSource"]) {
  const kb = session.kb;
  const items = props.items;
  cancelRequest();
  const id = ++serial;
  const controller = new AbortController();
  request = controller;
  try {
    const query = new URLSearchParams({
      kb_id: kb,
      source_id: source.source_id,
      radius: "2",
    });
    const result = await api<Model["ChatContext"]>(
      "/chat-messages/" + source.msg_id + "/context?" + query,
      "GET",
      undefined,
      { signal: controller.signal },
    );
    if (
      alive &&
      id === serial &&
      kb === session.kb &&
      items === props.items
    )
      context.value = result;
  } catch (error) {
    if (!isAbortError(error) && alive && id === serial) notify(error);
  } finally {
    if (request === controller) request = undefined;
  }
}
watch(
  () => props.items,
  () => {
    cancelRequest();
    context.value = undefined;
  },
);
onBeforeUnmount(() => {
  alive = false;
  cancelRequest();
});
</script>
<template>
  <div class="source" v-for="s in items" :key="s.ref">
    [{{ s.ref }}]
    <template v-if="s.type === 'local'"
      >本地 · {{ s.source }}
      {{ s.page ? "第 " + s.page + " 页" : "" }}</template
    >
    <template v-else-if="s.type === 'chat'">
      <button class="citation" @click="locate(s)">
        {{ s.source }} · {{ s.sender }} · {{ displayTime(s.sent_at) }} ·
        查看原消息
      </button>
      <pre>{{ s.excerpt }}</pre>
    </template>
    <a
      v-else-if="/^https?:\/\//.test(s.url)"
      :href="s.url"
      target="_blank"
      rel="noopener noreferrer"
      >网络 · {{ s.title }}</a
    >
  </div>
  <el-dialog
    v-if="context"
    :model-value="true"
    title="引用原文与上下文"
    width="min(560px,94vw)"
    @closed="context = undefined"
  >
    <p>高亮的是引用原文，前后消息仅供核对，可能在筛选范围之外。</p>
    <div
      v-for="m in context.messages"
      :key="m.msg_id"
      :class="{ focus: m.msg_id === context.focus_id }"
    >
      <strong>{{ m.sender }} · {{ displayTime(m.sent_at) }}</strong>
      <pre>{{ m.body }}</pre>
    </div>
  </el-dialog>
</template>
<style scoped>
.citation {
  border: 0;
  background: none;
  color: #11685e;
  font: inherit;
  cursor: pointer;
  text-decoration: underline;
  text-underline-offset: 3px;
  text-align: left;
  padding: 6px 0;
}
.focus {
  padding: 12px;
  background: #e2f2ec;
  border-left: 3px solid #11685e;
}
</style>
