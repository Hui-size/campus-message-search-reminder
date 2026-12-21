<script setup lang="ts">
import { computed, ref, onMounted } from "vue";
import { ElMessage } from "element-plus";
import { api, notify, type Model } from "../api";
import {
  displayTime,
  type Source,
  type ChatRow,
  type Suggestion,
} from "../api/inbox";
const props = defineProps<{ kb: string }>();
const emit = defineEmits<{ review: [Suggestion, ChatRow[]]; changed: [] }>();
const sources = ref<Source[]>([]),
  source = ref(""),
  name = ref(""),
  kind = ref<Source["kind"]>("group");
const text = ref(""),
  busy = ref(false),
  showImport = ref(false),
  creating = ref(false);
const rows = ref<ChatRow[]>([]),
  selected = ref<string[]>([]),
  keyword = ref(""),
  sender = ref(""),
  day = ref("");
const focus = ref(""),
  context = ref<ChatRow[]>([]);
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
  source.value = sources.value[0]?.source_id || "";
  creating.value = !source.value;
  await refresh();
}
onMounted(() => run(init));
async function create() {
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
  await refresh();
}
async function upload(file?: File) {
  const form = new FormData();
  form.append("kb_id", props.kb);
  form.append("source_id", source.value);
  if (file) form.append("file", file);
  else form.append("text", text.value);
  const doc = await api<Model["Document"]>("/chat-imports", "POST", form);
  const state = await api<Model["Document"]>("/documents/" + doc.doc_id);
  emit("changed");
  text.value = "";
  showImport.value = false;
  await refresh();
  if (state.status === "failed") {
    ElMessage.error(
      (state.error_message || "聊天记录处理失败") + "，请到资料页重试。",
    );
  } else if (state.status === "ready") {
    ElMessage.success("已导入聊天记录");
  } else {
    ElMessage.info("处理中，请在资料页查看状态");
  }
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
  const evidence = chosen.value;
  const [suggestion] = await api<Suggestion[]>("/task-suggestions", "POST", {
    kb_id: props.kb,
    source_id: source.value,
    msg_ids: evidence.map((m) => m.msg_id),
  } satisfies Model["SuggestionInput"]);
  if (!suggestion) {
    ElMessage.info("未发现明确任务，请选择包含行动要求的消息。");
    return;
  }
  emit("review", suggestion, evidence);
}
</script>
<template>
  <div class="inbox">
    <div class="row">
      <h3>消息中心</h3>
      <el-button
        v-if="sources.length"
        :disabled="busy"
        @click="creating = !creating"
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
          @change="
            text = '';
            run(refresh);
          "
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
            :disabled="busy || !chosen.length || chosen.length > 100"
            @click="run(review)"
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
