<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount, nextTick } from "vue";
import { ElMessage } from "element-plus";
import { api, notify, type Model } from "../api";
import { isAbortError, waitForDocument } from "../api/polling";
import {
  displayTime,
  type Source,
  type ChatRow,
  type Suggestion,
} from "../api/inbox";
const props = defineProps<{ kb: string }>();
const emit = defineEmits<{
  review: [Suggestion[], ChatRow[], string];
  changed: [];
}>();
const source = defineModel<string>("source", { default: "" });
const sources = ref<Source[]>([]),
  name = ref(""),
  kind = ref<Source["kind"]>("group");
const text = ref(""),
  busy = ref(false),
  reviewing = ref(false),
  showImport = ref(false),
  creating = ref(false);
const rows = ref<ChatRow[]>([]),
  selected = ref<string[]>([]),
  keyword = ref(""),
  sender = ref(""),
  day = ref("");
const focus = ref(""),
  context = ref<ChatRow[]>([]);
interface ImportJob {
  docId: string;
  filename: string;
  status: string;
  error: string;
  pollingStopped: boolean;
}
const importJob = ref<ImportJob>();
let alive = true,
  importSerial = 0,
  importAbort: AbortController | undefined,
  reviewSerial = 0,
  reviewAbort: AbortController | undefined;
const visible = computed(() =>
  rows.value.filter(
    (m) =>
      (!sender.value || m.sender === sender.value) &&
      (!day.value || displayTime(m.sent_at).startsWith(day.value)) &&
      m.body.includes(keyword.value.trim()),
  ),
);
const chosen = computed(() =>
  visible.value.filter((m) => selected.value.includes(m.msg_id)),
);
const base = () => "?kb_id=" + props.kb + "&source_id=" + source.value;
const scopeId = () => props.kb + ":" + source.value;
function cancelReview() {
  reviewSerial++;
  reviewAbort?.abort();
  reviewAbort = undefined;
  reviewing.value = false;
}
async function run(fn: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  try {
    await fn();
  } catch (e) {
    notify(e);
  } finally {
    busy.value = false;
  }
}
async function refresh() {
  rows.value = [];
  selected.value = [];
  focus.value = "";
  keyword.value = sender.value = day.value = "";
  if (source.value) rows.value = await api("/chat-messages" + base());
}
async function init() {
  sources.value = await api("/message-sources?kb_id=" + props.kb);
  const selected = sources.value.some((item) => item.source_id === source.value);
  source.value = selected ? source.value : sources.value[0]?.source_id || "";
  creating.value = !source.value;
  await refresh();
}
onMounted(() => run(init));
onBeforeUnmount(() => {
  alive = false;
  importSerial++;
  importAbort?.abort();
  cancelReview();
});
function toggleCreating() {
  if (!creating.value) cancelReview();
  creating.value = !creating.value;
}
async function create() {
  cancelReview();
  const saved = await api<Source>("/message-sources", "POST", {
    kb_id: props.kb,
    name: name.value,
    kind: kind.value,
    timezone: "Asia/Shanghai",
  } satisfies Model["MessageSourceInput"]);
  sources.value.unshift(saved);
  source.value = saved.source_id;
  text.value = "";
  name.value = "";
  creating.value = false;
  showImport.value = true;
  await nextTick();
  await refresh();
}
async function followDocument(
  job: ImportJob,
  serial: number,
  kb: string,
  sourceId: string,
  controller: AbortController,
) {
  try {
    const state = await waitForDocument(
      job.docId,
      (id, signal) =>
        api<Model["Document"]>("/documents/" + id, "GET", undefined, {
          signal,
        }),
      {
        signal: controller.signal,
        isCurrent: () =>
          alive &&
          serial === importSerial &&
          props.kb === kb &&
          source.value === sourceId,
      },
    );
    if (serial !== importSerial || !alive) return;
    const current = importJob.value;
    if (!current || current.docId !== job.docId) return;
    current.status = state.status;
    current.error = state.error_message || "";
    current.pollingStopped = false;
    if (state.status === "ready") {
      ElMessage.success("聊天记录已处理完成");
      emit("changed");
      await refresh();
    } else if (state.status === "failed") {
      emit("changed");
      ElMessage.error(state.error_message || "聊天记录处理失败，可在此重试。");
    }
  } catch (e) {
    if (isAbortError(e) || serial !== importSerial || !alive) return;
    const current = importJob.value;
    if (!current || current.docId !== job.docId) return;
    current.pollingStopped = true;
    current.error = e instanceof Error ? e.message : "状态查询中断";
  }
}
async function upload(file?: File) {
  // FormData 的文本字段会把换行扩为 CRLF。以 UTF-8 文件发送，保留粘贴的字节数。
  const payload =
    file ?? new File([text.value], "chat.txt", { type: "text/plain;charset=utf-8" });
  if (payload.size > 2 * 1024 * 1024)
    throw new Error("聊天文本最多 2 MiB，请分批导入。");
  const kb = props.kb,
    sourceId = source.value;
  importAbort?.abort();
  const controller = new AbortController();
  const serial = ++importSerial;
  importAbort = controller;
  const form = new FormData();
  form.append("kb_id", kb);
  form.append("source_id", sourceId);
  form.append("file", payload);
  const doc = await api<Model["Document"]>(
    "/chat-imports",
    "POST",
    form,
    { signal: controller.signal },
  );
  if (serial !== importSerial || !alive) return;
  const job: ImportJob = {
    docId: doc.doc_id,
    filename: doc.filename,
    status: doc.status,
    error: "",
    pollingStopped: false,
  };
  importJob.value = job;
  emit("changed");
  text.value = "";
  showImport.value = false;
  void followDocument(job, serial, kb, sourceId, controller);
}
function pick(e: Event) {
  const input = e.target as HTMLInputElement,
    file = input.files?.[0];
  input.value = "";
  if (file) run(() => upload(file));
}
async function locate(id: string) {
  const result = await api<Model["ChatContext"]>(
    "/chat-messages/" + id + "/context" + base(),
  );
  context.value = result.messages;
  focus.value = result.focus_id;
}
async function review() {
  if (reviewing.value || busy.value) return;
  const kb = props.kb,
    sourceId = source.value,
    scope = scopeId();
  const evidence = [...chosen.value];
  reviewSerial++;
  reviewAbort?.abort();
  const serial = reviewSerial;
  const controller = new AbortController();
  reviewAbort = controller;
  reviewing.value = true;
  try {
    const suggestions = await api<Suggestion[]>(
      "/task-suggestions",
      "POST",
      {
        kb_id: kb,
        source_id: sourceId,
        msg_ids: evidence.map((m) => m.msg_id),
      } satisfies Model["SuggestionInput"],
      { signal: controller.signal },
    );
    if (
      !alive ||
      serial !== reviewSerial ||
      props.kb !== kb ||
      source.value !== sourceId
    )
      return;
    if (!suggestions.length) {
      ElMessage.info("未发现明确任务，请选择包含行动要求的消息。");
      return;
    }
    emit("review", suggestions, evidence, scope);
  } catch (error) {
    if (!isAbortError(error)) notify(error);
  } finally {
    if (reviewAbort === controller) reviewAbort = undefined;
    if (serial === reviewSerial) reviewing.value = false;
  }
}
async function changeSource() {
  await nextTick();
  cancelReview();
  importSerial++;
  importAbort?.abort();
  importAbort = undefined;
  importJob.value = undefined;
  text.value = "";
  await refresh();
}
async function retryImport() {
  const job = importJob.value;
  if (!job) return;
  const controller = new AbortController();
  importAbort?.abort();
  importAbort = controller;
  const serial = ++importSerial;
  if (job.status === "failed") {
    const retried = await api<Model["Document"]>(
      "/documents/" + job.docId + "/retry",
      "POST",
      undefined,
      { signal: controller.signal },
    );
    job.status = retried.status;
  } else {
    job.status = "pending";
  }
  job.error = "";
  job.pollingStopped = false;
  void followDocument(job, serial, props.kb, source.value, controller);
}
</script>
<template>
  <div class="inbox">
    <div class="row">
      <h3>消息中心</h3>
      <el-button
        v-if="sources.length"
        :disabled="busy"
        @click="toggleCreating"
        >{{ creating ? "返回会话" : "新建会话" }}</el-button
      >
    </div>
    <template v-if="creating">
      <p>
        按群聊或私聊建立来源，再导入脱敏聊天记录。原消息与问答历史分开保存。
      </p>
      <form class="row" @submit.prevent="run(create)">
        <el-input
          v-model="name"
          placeholder="会话名称，如软件工程课程群"
          maxlength="80"
        />
        <select v-model="kind" aria-label="会话类型">
          <option value="group">群聊</option>
          <option value="direct">私聊</option>
        </select>
        <el-button
          type="primary"
          native-type="submit"
          :disabled="busy || !name.trim()"
          >创建会话</el-button
        >
      </form>
    </template>
    <template v-else-if="source">
      <div class="row">
        <select
          v-model="source"
          aria-label="当前会话"
          :disabled="busy"
          @change="run(changeSource)"
        >
          <option v-for="s in sources" :key="s.source_id" :value="s.source_id">
            {{ s.name }} · {{ s.kind === "group" ? "群聊" : "私聊" }} ·
            {{ s.source_id.slice(0, 6) }}
          </option>
        </select>
        <el-button :disabled="busy" @click="showImport = !showImport">{{
          showImport ? "收起导入" : "导入记录"
        }}</el-button>
        <el-button text :disabled="busy" @click="run(refresh)">刷新</el-button>
      </div>
      <div class="panel" v-if="showImport">
        <p>只导入有权使用的脱敏文本。按北京时间，每条一行，最多 2 MiB。</p>
        <el-input
          type="textarea"
          v-model="text"
          :rows="4"
          placeholder="2026-12-21 10:00 | 张老师 | 请提交项目报告。"
        />
        <div class="row">
          <el-button
            type="primary"
            :disabled="busy || !text.trim()"
            @click="run(() => upload())"
            >导入文本</el-button
          >
          或上传 UTF-8 TXT
          <input
            aria-label="上传聊天记录"
            type="file"
            accept=".txt"
            :disabled="busy || !!text"
            @change="pick"
          />
        </div>
      </div>
      <div v-if="importJob" class="panel import-status" role="status">
        <b>{{ importJob.filename }}</b>
        <span>
          {{
            importJob.status === "ready"
              ? "已可用"
              : importJob.status === "failed"
                ? "处理失败"
                : importJob.pollingStopped
                  ? "状态查询中断"
                  : "处理中（可离开本页，系统会保存批次状态）"
          }}
        </span>
        <span v-if="importJob.error" class="error-text">{{
          importJob.error
        }}</span>
        <el-button
          v-if="importJob.status === 'failed' || importJob.pollingStopped"
          :disabled="busy"
          @click="run(retryImport)"
          >{{ importJob.status === "failed" ? "重试处理" : "重新查询" }}</el-button
        >
      </div>
      <template v-if="rows.length">
        <div class="row">
          <el-input v-model="keyword" clearable placeholder="搜索消息正文" />
          <select v-model="sender" aria-label="发送人">
            <option value="">全部发送人</option>
            <option v-for="s in new Set(rows.map((m) => m.sender))" :key="s">
              {{ s }}
            </option>
          </select>
          <input type="date" v-model="day" aria-label="发送日期" />
        </div>
        <div class="row">
          <strong>{{ visible.length }} 条消息</strong>
          <el-button
            type="primary"
            :loading="reviewing"
            :disabled="busy || reviewing || !chosen.length || chosen.length > 100"
            @click="review"
            >提取待办（{{ chosen.length }}）</el-button
          >
        </div>
        <p>
          勾选同一事项的相关消息，最多 100 条。仅对当前可见的选中项生成建议。
        </p>
        <article v-for="m in visible" :key="m.msg_id">
          <div class="row">
            <input
              type="checkbox"
              :value="m.msg_id"
              v-model="selected"
              :aria-label="'选择消息 ' + m.sender"
            /><b>{{ m.sender }}</b
            >{{ displayTime(m.sent_at)
            }}<el-button
              text
              :disabled="busy"
              @click="run(() => locate(m.msg_id))"
              >上下文</el-button
            >
          </div>
          <pre>{{ m.body }}</pre>
        </article>
      </template>
      <p v-else-if="!showImport">会话暂无消息，请导入聊天记录。</p>
    </template>
    <el-dialog
      :model-value="!!focus"
      title="原消息与前后文"
      width="min(560px, 94vw)"
      @close="focus = ''"
    >
      <div
        v-for="m in context"
        :key="m.msg_id"
        :class="{ panel: m.msg_id === focus }"
      >
        <b>{{ m.sender }} · {{ displayTime(m.sent_at) }}</b>
        <pre>{{ m.body }}</pre>
      </div>
    </el-dialog>
  </div>
</template>
