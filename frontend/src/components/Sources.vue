<script setup lang="ts">
import { ref, watch, onBeforeUnmount, nextTick } from "vue";
import { api, notify, type Model } from "../api";
import { isAbortError } from "../api/polling";
import { useSession } from "../stores/session";
import Glyph from "./Glyph.vue";
import { displayTime } from "../api/inbox";
const session = useSession();
const loading = ref<number>();
const highlighted = ref<number>();
const rows = ref<HTMLElement[]>([]);
async function show(item: Model["Source"]) {
  highlighted.value = item.ref;
  if (item.type === "chat") return locate(item);
  await nextTick();
  rows.value
    .find((row) => row.dataset.ref === String(item.ref))
    ?.scrollIntoView({ block: "center" });
}
defineExpose({ show });
const context = ref<Model["ChatContext"]>();
const props = defineProps<{ items: Model["Source"][] }>();
let alive = true,
  serial = 0,
  request: AbortController | undefined;
function cancelRequest() {
  loading.value = undefined;
  serial++;
  request?.abort();
  request = undefined;
}
async function locate(source: Model["ChatSource"]) {
  const kb = session.kb;
  const items = props.items;
  cancelRequest();
  loading.value = source.ref;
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
    if (alive && id === serial && kb === session.kb && items === props.items) {
      if (
        result.focus_id !== source.msg_id ||
        !result.messages.some((m) => m.msg_id === source.msg_id) ||
        result.messages.some(
          (m) => m.source_id !== source.source_id || m.kb_id !== kb,
        )
      )
        throw Error("原消息与引用不匹配，请刷新报告后重试");
      context.value = result;
    }
  } catch (error) {
    if (!isAbortError(error) && alive && id === serial) notify(error);
  } finally {
    if (request === controller) {
      request = undefined;
      loading.value = undefined;
    }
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
  <div
    ref="rows"
    class="report-source"
    v-for="s in items"
    :key="s.ref"
    :data-ref="s.ref"
    :class="{ highlighted: s.ref === highlighted }"
  >
    <span class="source-no">{{ s.ref }}</span>
    <div>
      <template v-if="s.type === 'chat'"
        ><button class="plain citation" @click="show(s)">
          <b>{{ s.sender }}</b><time>{{ displayTime(s.sent_at) }}</time
          ><span>{{ loading === s.ref ? "加载中…" : "查看原消息" }}</span
          ><Glyph name="arrow" :size="14" />
        </button>
        <pre>{{ s.excerpt }}</pre>
      </template>
      <template v-else-if="s.type === 'local'"
        ><b>{{ s.source }}{{ s.page ? " · 第 " + s.page + " 页" : "" }}</b>
        <pre>{{ s.excerpt }}</pre>
      </template>
      <template v-else
        ><a
          v-if="/^https?:\/\//.test(s.url)"
          :href="s.url"
          target="_blank"
          rel="noopener noreferrer"
          >{{ s.title }} ↗</a
        ><b v-else>{{ s.title }}</b>
        <pre>{{ s.summary }}</pre>
      </template>
    </div>
  </div>
  <el-dialog
    v-if="context"
    :model-value="true"
    title="引用原文与上下文"
    width="560px"
    @closed="context = undefined"
  >
    <p>高亮的是引用原文，前后消息仅供核对，可能在筛选范围之外。</p>
    <div
      v-for="m in context.messages"
      :key="m.msg_id"
      class="context-line"
      :class="{ focus: m.msg_id === context.focus_id }"
    >
      <strong>{{ m.sender }}</strong> <time>{{ displayTime(m.sent_at) }}</time>
      <pre>{{ m.body }}</pre>
    </div>
  </el-dialog>
</template>
<style scoped>
.report-source {
  display: flex;
  align-items: start;
  gap: 12px;
  padding: 13px 6px;
  border-bottom: 1px solid var(--line);
  font-size: 14px;
}
.report-source > div {
  flex: 1;
  min-width: 0;
}
.citation {
  width: 100%;
  justify-content: start;
  gap: 10px;
  white-space: normal;
  text-align: left;
}
.citation span {
  margin-left: auto;
  color: var(--muted);
  font-size: 13px;
  white-space: nowrap;
}
time {
  color: var(--muted);
  font-size: 13px;
}
pre {
  margin: 4px 0 0;
  color: var(--muted);
  line-height: 1.65;
}
.context-line {
  padding: 12px 16px;
  border-left: 2px solid var(--line);
}
.context-line time {
  margin-left: 8px;
}
.highlighted,
.context-line.focus {
  background: #f1f1fa;
  border-color: var(--accent);
}
.focus pre {
  color: var(--ink);
}
</style>
