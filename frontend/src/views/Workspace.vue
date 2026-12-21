<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useSession } from "../stores/session";
import { api, ask, download, notify, type Model } from "../api";
import { shanghai, type Source } from "../api/inbox";
import Inbox from "./Inbox.vue";
import Sources from "../components/Sources.vue";
const session = useSession(),
  busy = ref(false),
  tab = ref("消息中心");
const groups = ref<Source[]>([]),
  group = ref(""),
  sender = ref(""),
  start = ref(""),
  end = ref("");
function resetScope() {
  sender.value = start.value = end.value = "";
  hybrid.value = false;
  cid.value = "";
  messages.value = [];
}
const batches = ref(new Set<string>());
const libraries = ref<Model["KB"][]>([]),
  docs = ref<Model["Document"][]>([]);
const chats = ref<Model["Conversation"][]>([]),
  messages = ref<Model["Message"][]>([]);
const reports = ref<Model["Report"][]>([]),
  analysis = ref<Model["Analysis"]>();
const cid = ref(""),
  input = ref(""),
  draft = ref(""),
  hybrid = ref(false);
async function run(job: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  try {
    await job();
  } catch (e) {
    notify(e);
  } finally {
    busy.value = false;
  }
}
async function load() {
  const query = "?kb_id=" + session.kb;
  const [sources, documents, conversations, summaries] = await Promise.all([
    api<Source[]>("/message-sources" + query),
    api<Model["Document"][]>("/documents" + query),
    api<Model["Conversation"][]>("/chat/conversations" + query),
    api<Model["Report"][]>("/reports" + query),
  ]);
  groups.value = sources;
  batches.value = new Set(sources.flatMap((s) => s.doc_ids ?? []));
  docs.value = documents;
  chats.value = conversations;
  reports.value = summaries;
}
async function select(k: string) {
  session.kb = k;
  groups.value = [];
  group.value = "";
  resetScope();
  cid.value = input.value = draft.value = "";
  messages.value = [];
  analysis.value = undefined;
  docs.value = [];
  reports.value = [];
  chats.value = [];
  tab.value = "消息中心";
  if (k) await load();
}
async function refresh(k = "") {
  libraries.value = await api("/kbs");
  await select(k || libraries.value[0]?.kb_id || "");
}
async function create() {
  const { value } = await ElMessageBox.prompt(
    "请输入知识库名称",
    "新建知识库",
    { confirmButtonText: "创建", cancelButtonText: "取消" },
  );
  const kb = await api<Model["KB"]>("/kbs", "POST", { name: value });
  await refresh(kb.kb_id);
}
async function remove(path: string) {
  await ElMessageBox.confirm("确认删除这项内容及关联数据？", "删除确认", {
    confirmButtonText: "删除",
    cancelButtonText: "取消",
  });
  await api(path, "DELETE");
  analysis.value = undefined;
  if (path.startsWith("/kbs")) await refresh();
  else {
    await load();
    await history();
  }
}
async function upload(e: Event) {
  const target = e.target as HTMLInputElement;
  const files = Array.from(target.files || []);
  target.value = "";
  await run(async () => {
    for (const file of files) {
      const data = new FormData();
      data.append("kb_id", session.kb);
      data.append("file", file);
      try {
        await api("/documents", "POST", data);
      } catch (e) {
        notify(e);
      }
    }
    await load();
  });
}
async function history() {
  messages.value = cid.value
    ? await api("/chat/conversations/" + cid.value + "/messages")
    : [];
}
async function submit() {
  const question = input.value.trim();
  if (!question) return;
  const filters: Model["ChatFilters"] | undefined =
    group.value && tab.value === "问答"
      ? {
          source_id: group.value,
          ...(sender.value.trim() ? { sender: sender.value.trim() } : {}),
          ...(start.value ? { start_at: shanghai(start.value) } : {}),
          ...(end.value ? { end_at: shanghai(end.value) } : {}),
        }
      : undefined;
  if (filters && start.value && end.value && start.value >= end.value)
    throw Error("结束时间必须晚于开始时间");
  const kb_id = session.kb,
    mode = hybrid.value && !filters ? "hybrid" : "local";
  if (tab.value === "报告") {
    await api("/reports", "POST", { kb_id, topic: question, mode });
    input.value = "";
    return load();
  }
  if (!cid.value)
    cid.value = (
      await api<Model["Conversation"]>("/chat/conversations", "POST", {
        kb_id,
        title: question.slice(0, 50),
      })
    ).conversation_id;
  try {
    await ask(
      { kb_id, mode, question, conversation_id: cid.value, filters },
      (event, value) => {
        if (event === "delta") draft.value += value.text;
      },
    );
    input.value = "";
  } finally {
    draft.value = "";
    await history();
    await load();
  }
}
onMounted(() => run(() => refresh()));
</script>
<template>
  <main class="workspace">
    <aside>
      <small>我的知识库</small>
      <el-button type="primary" :disabled="busy" @click="run(create)"
        >＋ 新建知识库</el-button
      >
      <button
        v-for="k in libraries"
        :key="k.kb_id"
        :disabled="busy"
        :class="{ chosen: k.kb_id === session.kb }"
        @click="run(() => select(k.kb_id))"
      >
        {{ k.name }}
      </button>
    </aside>
    <section v-if="session.kb">
      <div class="row">
        <h2>{{ libraries.find((k) => k.kb_id === session.kb)?.name }}</h2>
        <el-button
          text
          type="danger"
          :disabled="busy"
          @click="run(() => remove('/kbs/' + session.kb))"
          >删除知识库</el-button
        >
      </div>
      <el-radio-group v-model="tab" :disabled="busy" @change="input = ''">
        <el-radio-button
          v-for="name in ['消息中心', '待办', '资料', '问答', '报告']"
          :key="name"
          :value="name"
          >{{ name }}</el-radio-button
        >
      </el-radio-group>
      <Inbox
        :key="session.kb"
        :kb="session.kb"
        :tab="tab"
        @changed="run(load)"
        @tasks="
          tab = '待办';
          input = '';
        "
      />
      <template v-if="tab === '资料'">
        <h3>上传资料</h3>
        <p>支持 TXT、Markdown 和 PDF，单份至多 20 MiB。PDF 使用模拟片段。</p>
        <input
          type="file"
          accept=".txt,.md,.pdf"
          multiple
          :disabled="busy"
          @change="upload"
        />
        <el-button text :disabled="busy" @click="run(load)">刷新状态</el-button>
        <article v-for="d in docs" :key="d.doc_id">
          <strong>{{ d.filename }}</strong> · {{ d.status }}
          {{ d.error_message }}
          <div class="row">
            <el-button
              v-if="!batches.has(d.doc_id)"
              :disabled="busy || d.status !== 'ready'"
              @click="
                run(async () => {
                  analysis = await api<Model['Analysis']>('/analyze', 'POST', {
                    kb_id: session.kb,
                    doc_id: d.doc_id,
                  });
                })
              "
              >分析</el-button
            >
            <el-button
              v-if="d.status === 'failed'"
              @click="
                run(async () => {
                  await api('/documents/' + d.doc_id + '/retry', 'POST');
                  await load();
                })
              "
              >重试</el-button
            >
            <el-button
              text
              type="danger"
              @click="run(() => remove('/documents/' + d.doc_id))"
              >删除</el-button
            >
          </div>
          <p v-if="analysis?.doc_id === d.doc_id">
            {{ analysis.summary }} · {{ analysis.keywords.join("、") }}
          </p>
        </article>
      </template>
      <template v-else-if="tab === '问答' || tab === '报告'">
        <fieldset v-if="tab === '问答'" class="scope" :disabled="busy">
          <legend>检索范围</legend>
          <label
            >资料来源
            <select v-model="group" @change="resetScope" aria-label="检索来源">
              <option value="">普通附件</option>
              <option
                v-for="s in groups"
                :key="s.source_id"
                :value="s.source_id"
              >
                {{ s.name }} · {{ s.source_id.slice(0, 6) }}
              </option>
            </select>
          </label>
          <template v-if="group">
            <label
              >发送人<input
                v-model="sender"
                placeholder="全部发送人"
                maxlength="255"
            /></label>
            <label
              >从（含）<input type="datetime-local" v-model="start"
            /></label>
            <label
              >到（不含）<input type="datetime-local" v-model="end"
            /></label>
            <p>按北京时间筛选。聊天记录仅在当前会话内检索，不联网搜索。</p>
          </template>
        </fieldset>
        <p v-else>报告页使用普通附件生成示例报告。</p>
        <div v-if="tab === '问答'" class="row">
          <el-select
            v-model="cid"
            placeholder="新会话"
            :disabled="busy"
            @change="run(history)"
          >
            <el-option label="新会话" value="" /><el-option
              v-for="c in chats"
              :key="c.conversation_id"
              :label="c.title"
              :value="c.conversation_id"
            />
          </el-select>
        </div>
        <div class="row">
          <el-input
            v-model="input"
            :maxlength="tab === '报告' ? 200 : 4000"
            :placeholder="tab === '报告' ? '输入报告主题' : '输入问题'"
            @keyup.enter="run(submit)"
          />
          <el-button type="primary" :loading="busy" @click="run(submit)">{{
            tab === "报告" ? "生成报告" : "提问"
          }}</el-button>
        </div>
        <el-checkbox v-if="tab !== '问答' || !group" v-model="hybrid"
          >联合网络检索（示例来源）</el-checkbox
        >
        <template v-if="tab === '问答'">
          <article v-for="m in messages" :key="m.message_id">
            <small>{{ m.role === "user" ? "你" : "知识助手" }}</small>
            <pre>{{ m.content }}</pre>
            <Sources :items="m.sources" />{{ m.warnings.join(" ") }}
          </article>
          <pre v-if="draft">{{ draft }}</pre>
        </template>
        <article v-else v-for="r in reports" :key="r.report_id">
          <pre>{{ r.markdown }}</pre>
          <Sources :items="r.sources" />
          <el-button @click="run(() => download(r.report_id))"
            >下载 Markdown</el-button
          >
        </article>
      </template>
    </section>
    <section v-else>
      <h2>创建第一个知识库</h2>
      <p>
        点击「新建知识库」，建立会话并导入脱敏聊天记录，试试检索和待办提醒。
      </p>
    </section>
  </main>
</template>
<style scoped>
.scope {
  margin: 22px 0 8px;
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  border: 1px solid #d8e7e0;
  border-radius: 10px;
  padding: 12px;
  min-width: 0;
}
.scope label {
  font-size: 13px;
  color: #47635d;
  margin: 0;
  max-width: 100%;
}
.scope select,
.scope input {
  display: block;
  margin-top: 6px;
  border: 1px solid #cdded9;
  border-radius: 6px;
  background: #fff;
  color: #173431;
  padding: 7px;
  max-width: 100%;
  box-sizing: border-box;
}
.scope p {
  margin: 0;
  width: 100%;
}
</style>
