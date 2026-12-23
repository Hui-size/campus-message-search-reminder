<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { useSession } from "../stores/session";
import { api, ask, cloudRag, download, notify, type Model } from "../api";
import { isAbortError, waitForDocument } from "../api/polling";
import {
  displayTime,
  shanghai,
  type Source,
} from "../api/inbox";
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
const reportSource = ref(""),
  reportStart = ref(""),
  reportEnd = ref("");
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
  hybrid = ref(false),
  streamNotice = ref(""),
  uploadingIds = ref<string[]>([]);

let alive = true,
  loadSerial = 0,
  loadAbort: AbortController | undefined,
  historySerial = 0,
  historyAbort: AbortController | undefined,
  askSerial = 0,
  askAbort: AbortController | undefined,
  reportSerial = 0,
  reportAbort: AbortController | undefined;
const documentPolls = new Map<string, AbortController>();

async function run(job: () => Promise<unknown>) {
  if (busy.value) return;
  busy.value = true;
  try {
    await job();
  } catch (error) {
    notify(error);
  } finally {
    busy.value = false;
  }
}

function stopConversation() {
  askSerial++;
  askAbort?.abort();
  askAbort = undefined;
  historySerial++;
  historyAbort?.abort();
  historyAbort = undefined;
  draft.value = "";
  streamNotice.value = "";
}
function stopReports() {
  reportSerial++;
  reportAbort?.abort();
  reportAbort = undefined;
}
function stopDocumentPolls() {
  for (const controller of documentPolls.values()) controller.abort();
  documentPolls.clear();
  uploadingIds.value = [];
}
function clearConversation() {
  stopConversation();
  cid.value = "";
  messages.value = [];
}
function resetScope() {
  sender.value = start.value = end.value = "";
  hybrid.value = false;
  clearConversation();
}
function scopeChanged() {
  clearConversation();
}

async function load() {
  const serial = ++loadSerial;
  const kb = session.kb;
  loadAbort?.abort();
  const controller = new AbortController();
  loadAbort = controller;
  if (!kb) return false;
  try {
    const query = "?kb_id=" + kb;
    const [sources, documents, conversations, summaries] = await Promise.all([
      api<Source[]>("/message-sources" + query, "GET", undefined, {
        signal: controller.signal,
      }),
      api<Model["Document"][]>("/documents" + query, "GET", undefined, {
        signal: controller.signal,
      }),
      api<Model["Conversation"][]>(
        "/chat/conversations" + query,
        "GET",
        undefined,
        { signal: controller.signal },
      ),
      api<Model["Report"][]>("/reports" + query, "GET", undefined, {
        signal: controller.signal,
      }),
    ]);
    if (!alive || serial !== loadSerial || kb !== session.kb) return false;
    groups.value = sources;
    batches.value = new Set(sources.flatMap((source) => source.doc_ids ?? []));
    docs.value = documents;
    chats.value = conversations;
    reports.value = summaries;
    if (
      reportSource.value &&
      !sources.some((source) => source.source_id === reportSource.value)
    ) {
      reportSource.value = "";
      reportStart.value = reportEnd.value = "";
      analysis.value = undefined;
    }
    for (const document of documents)
      if (
        !batches.value.has(document.doc_id) &&
        ["pending", "parsing", "indexing", "deleting"].includes(document.status)
      )
        trackDocument(document, kb);
    return true;
  } catch (error) {
    if (!isAbortError(error) && alive && serial === loadSerial) notify(error);
    return false;
  }
}

async function select(k: string) {
  loadSerial++;
  loadAbort?.abort();
  loadAbort = undefined;
  stopConversation();
  stopReports();
  stopDocumentPolls();
  session.kb = k;
  group.value = sender.value = start.value = end.value = "";
  reportSource.value = reportStart.value = reportEnd.value = "";
  hybrid.value = false;
  cid.value = input.value = draft.value = streamNotice.value = "";
  groups.value = [];
  messages.value = [];
  docs.value = [];
  reports.value = [];
  chats.value = [];
  batches.value = new Set();
  analysis.value = undefined;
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
  const kb = session.kb;
  await api(path, "DELETE");
  if (kb !== session.kb || !alive) return;
  if (path.startsWith("/documents/")) {
    const docId = path.slice("/documents/".length);
    documentPolls.get(docId)?.abort();
    documentPolls.delete(docId);
    uploadingIds.value = uploadingIds.value.filter((id) => id !== docId);
  }
  analysis.value = undefined;
  if (path.startsWith("/kbs")) await refresh();
  else {
    await load();
    await history();
  }
}

function updateDocument(next: Model["Document"]) {
  const exists = docs.value.some((doc) => doc.doc_id === next.doc_id);
  docs.value = exists
    ? docs.value.map((doc) =>
        doc.doc_id === next.doc_id ? next : doc,
      )
    : [next, ...docs.value];
}
async function trackDocument(document: Model["Document"], kb: string) {
  const docId = document.doc_id;
  documentPolls.get(docId)?.abort();
  const controller = new AbortController();
  documentPolls.set(docId, controller);
  if (!uploadingIds.value.includes(docId))
    uploadingIds.value = [...uploadingIds.value, docId];
  try {
    const state = await waitForDocument(
      docId,
      (id, signal) =>
        api<Model["Document"]>("/documents/" + id, "GET", undefined, {
          signal,
        }),
      {
        signal: controller.signal,
        isCurrent: () =>
          alive &&
          session.kb === kb &&
          documentPolls.get(docId) === controller,
      },
    );
    if (
      !alive ||
      session.kb !== kb ||
      documentPolls.get(docId) !== controller
    )
      return;
    updateDocument(state);
    if (state.status === "failed")
      ElMessage.error(state.error_message || "资料处理失败，可点击重试。");
    else if (!batches.value.has(docId)) ElMessage.success("资料已处理完成");
  } catch (error) {
    if (!isAbortError(error) && alive && session.kb === kb) notify(error);
  } finally {
    if (documentPolls.get(docId) === controller) {
      documentPolls.delete(docId);
      uploadingIds.value = uploadingIds.value.filter((id) => id !== docId);
    }
  }
}
async function upload(event: Event) {
  const target = event.target as HTMLInputElement;
  const files = Array.from(target.files || []);
  target.value = "";
  const kb = session.kb;
  await run(async () => {
    for (const file of files) {
      const data = new FormData();
      data.append("kb_id", kb);
      data.append("file", file);
      try {
        const accepted = await api<Model["Document"]>("/documents", "POST", data);
        if (!alive || session.kb !== kb) continue;
        updateDocument(accepted);
        void trackDocument(accepted, kb);
      } catch (error) {
        notify(error);
      }
    }
    if (alive && session.kb === kb) await load();
  });
}
async function retryDocument(document: Model["Document"]) {
  await run(async () => {
    const kb = session.kb;
    const accepted = await api<Model["Document"]>(
      "/documents/" + document.doc_id + "/retry",
      "POST",
    );
    if (!alive || session.kb !== kb) return;
    updateDocument(accepted);
    void trackDocument(accepted, kb);
    await load();
  });
}
function sourceForDocument(docId: string) {
  return groups.value.find((source) => source.doc_ids?.includes(docId));
}
async function analyzeDocument(document: Model["Document"]) {
  const kb = session.kb;
  const source = sourceForDocument(document.doc_id);
  const input: Model["AnalyzeInput"] = source
    ? { kb_id: kb, source_id: source.source_id }
    : { kb_id: kb, doc_id: document.doc_id };
  const result = await api<Model["Analysis"]>("/analyze", "POST", input);
  if (alive && session.kb === kb) analysis.value = result;
}

async function history() {
  const serial = ++historySerial;
  const conversation = cid.value,
    kb = session.kb;
  historyAbort?.abort();
  const controller = new AbortController();
  historyAbort = controller;
  if (!conversation) {
    messages.value = [];
    return true;
  }
  try {
    const result = await api<Model["Message"][]>(
      "/chat/conversations/" + conversation + "/messages",
      "GET",
      undefined,
      { signal: controller.signal },
    );
    if (
      !alive ||
      serial !== historySerial ||
      conversation !== cid.value ||
      kb !== session.kb
    )
      return false;
    messages.value = result;
    return true;
  } catch (error) {
    if (!isAbortError(error) && alive && serial === historySerial) notify(error);
    return false;
  }
}
function conversationChanged() {
  stopConversation();
  messages.value = [];
  run(history);
}

function localRange(
  startValue: string,
  endValue: string,
): Pick<Model["ChatFilters"], "start_at" | "end_at"> {
  const range: Pick<Model["ChatFilters"], "start_at" | "end_at"> = {};
  if (startValue) range.start_at = shanghai(startValue);
  if (endValue) range.end_at = shanghai(endValue);
  if (
    range.start_at &&
    range.end_at &&
    Date.parse(range.start_at) >= Date.parse(range.end_at)
  )
    throw Error("结束时间必须晚于开始时间");
  return range;
}
function chatFilters(): Model["ChatFilters"] | undefined {
  if (!group.value || tab.value !== "问答") return undefined;
  return {
    source_id: group.value,
    ...(sender.value.trim() ? { sender: sender.value.trim() } : {}),
    ...localRange(start.value, end.value),
  };
}
async function submit() {
  const question = input.value.trim();
  if (!question) return;
  if (tab.value === "报告") {
    await submitReport(question);
    return;
  }
  const kb = session.kb;
  const filters = chatFilters();
  const mode = hybrid.value && !filters ? "hybrid" : "local";
  const serial = ++askSerial;
  askAbort?.abort();
  const controller = new AbortController();
  askAbort = controller;
  let conversation = cid.value;
  draft.value = "";
  streamNotice.value = "";
  if (!conversation) {
    const created = await api<Model["Conversation"]>(
      "/chat/conversations",
      "POST",
      { kb_id: kb, title: question.slice(0, 50) },
      { signal: controller.signal },
    );
    if (!alive || serial !== askSerial || kb !== session.kb) return;
    conversation = created.conversation_id;
    cid.value = conversation;
    chats.value = [created, ...chats.value];
  }
  let completed = false;
  try {
    await ask(
      { kb_id: kb, mode, question, conversation_id: conversation, filters },
      (event, value) => {
        if (alive && serial === askSerial && event === "delta")
          draft.value += value.text;
      },
      controller.signal,
    );
    completed = true;
    input.value = "";
  } catch (error) {
    if (isAbortError(error) || !alive || serial !== askSerial) return;
    streamNotice.value =
      "回答流中断或生成失败。已重新读取会话历史，没有自动重发问题；原始输入仍保留，请核对后再决定是否重试。";
    notify(error);
  } finally {
    if (alive && serial === askSerial && kb === session.kb) {
      const refreshed = await history();
      if (alive && serial === askSerial && (completed || refreshed))
        draft.value = "";
      if (alive && serial === askSerial) await load();
    }
  }
}

function reportRange() {
  return reportSource.value
    ? localRange(reportStart.value, reportEnd.value)
    : {};
}
async function submitReport(question: string) {
  if (tab.value !== "报告") return;
  const kb = session.kb;
  const range = reportRange();
  const serial = ++reportSerial;
  reportAbort?.abort();
  const controller = new AbortController();
  reportAbort = controller;
  const mode = reportSource.value ? "local" : hybrid.value ? "hybrid" : "local";
  const payload: Model["ReportInput"] = {
    kb_id: kb,
    topic: question,
    mode,
    ...(reportSource.value
      ? { source_id: reportSource.value, ...range }
      : {}),
  };
  await api<Model["Report"]>("/reports", "POST", payload, {
    signal: controller.signal,
  });
  if (!alive || serial !== reportSerial || kb !== session.kb) return;
  input.value = "";
  await load();
}
function reportContextChanged() {
  analysis.value = undefined;
}
async function analyzeChat() {
  if (!reportSource.value) throw Error("请先选择一个聊天会话");
  const kb = session.kb;
  const range = reportRange();
  const result = await api<Model["Analysis"]>("/analyze", "POST", {
    kb_id: kb,
    source_id: reportSource.value,
    ...range,
  } satisfies Model["AnalyzeInput"]);
  if (alive && kb === session.kb) analysis.value = result;
}
function sourceName(id?: string) {
  return groups.value.find((source) => source.source_id === id)?.name || "会话";
}
function reportScopelabel(report: Model["Report"]) {
  if (!report.source_id) return "普通附件";
  const from = report.start_at ? displayTime(report.start_at) : "最早";
  const to = report.end_at ? displayTime(report.end_at) : "最新";
  return `聊天会话：${sourceName(report.source_id)} · ${from} 至 ${to}`;
}
function warningText(report: Model["Report"]) {
  return report.warnings
    .map((warning) =>
      warning === "SOURCE_DELETED"
        ? "引用的聊天来源已删除，请重新检索复核"
        : warning,
    )
    .join("；");
}

onMounted(() => run(() => refresh()));
onBeforeUnmount(() => {
  alive = false;
  loadSerial++;
  loadAbort?.abort();
  stopConversation();
  stopReports();
  stopDocumentPolls();
});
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
      <p v-if="cloudRag" class="panel notice" role="status">
        云端问答已开启。导入会发送正文，问答会发送问题、相关摘录和近期对话。提取待办、摘要与报告会发送所选范围内的消息或资料及报告主题。请仅使用已获授权的脱敏资料。
      </p>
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
        <p>
          支持 TXT、Markdown 和 PDF，单份至多 20 MiB。上传后留在本页会轮询处理状态，离开后再次进入会自动续查。
        </p>
        <input
          type="file"
          accept=".txt,.md,.pdf"
          multiple
          :disabled="busy"
          @change="upload"
        />
        <el-button text :disabled="busy" @click="run(load)">刷新状态</el-button>
        <article v-for="d in docs" :key="d.doc_id">
          <strong>{{ d.filename }}</strong> ·
          {{
            d.status === "ready"
              ? "可用"
              : d.status === "failed"
                ? "处理失败"
                : uploadingIds.includes(d.doc_id) || ["pending", "parsing", "indexing", "deleting"].includes(d.status)
                  ? "处理中"
                  : d.status
          }}
          <span v-if="d.error_message" class="error-text">
            {{ d.error_message }}</span
          >
          <div class="row">
            <el-button
              v-if="d.status === 'ready'"
              :disabled="busy"
              @click="run(() => analyzeDocument(d))"
              >{{ batches.has(d.doc_id) ? "聊天摘要" : "分析" }}</el-button
            >
            <el-button
              v-if="d.status === 'failed'"
              :disabled="busy"
              @click="retryDocument(d)"
              >重试</el-button
            >
            <el-button
              text
              type="danger"
              :disabled="busy"
              @click="run(() => remove('/documents/' + d.doc_id))"
              >删除</el-button
            >
          </div>
          <p
            v-if="
              analysis?.doc_id === d.doc_id ||
              (analysis?.source_id &&
                sourceForDocument(d.doc_id)?.source_id === analysis.source_id)
            "
            class="analysis-result"
          >
            <b>摘要：</b>{{ analysis.summary }}<br />
            <b>关键词：</b>{{ analysis.keywords.join("、") }}
            <template v-if="analysis.key_points.length"
              ><br /><b>要点：</b>{{ analysis.key_points.join("；") }}</template
            >
          </p>
        </article>
      </template>
      <template v-else-if="tab === '问答'">
        <fieldset class="scope" :disabled="busy">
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
                @change="scopeChanged"
            /></label>
            <label
              >从（含）<input
                type="datetime-local"
                v-model="start"
                @change="scopeChanged"
            /></label>
            <label
              >到（不含）<input
                type="datetime-local"
                v-model="end"
                @change="scopeChanged"
            /></label>
            <p>按北京时间筛选。切换来源、发送人或时间范围会开始新问答，不沿用旧范围回答。</p>
          </template>
        </fieldset>
        <div class="row">
          <el-select
            v-model="cid"
            placeholder="新会话"
            :disabled="busy"
            @change="conversationChanged"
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
            maxlength="4000"
            placeholder="输入问题"
            @keyup.enter="run(submit)"
          />
          <el-button type="primary" :loading="busy" @click="run(submit)"
            >提问</el-button
          >
        </div>
        <el-checkbox v-if="!group && !cloudRag" v-model="hybrid"
          >联合网络检索（示例来源）</el-checkbox
        >
        <div v-if="streamNotice" class="panel notice" role="status">
          {{ streamNotice }}
        </div>
        <article v-for="m in messages" :key="m.message_id">
          <small>{{ m.role === "user" ? "你" : "知识助手" }}</small>
          <pre>{{ m.content }}</pre>
          <Sources :items="m.sources" />{{ m.warnings.join(" ") }}
        </article>
        <div v-if="draft" class="stream-draft">
          <small>正在接收回答（增量解码）</small>
          <pre>{{ draft }}</pre>
        </div>
      </template>
      <template v-else-if="tab === '报告'">
        <fieldset class="scope report-scope" :disabled="busy">
          <legend>摘要与报告范围</legend>
          <label
            >资料来源
            <select
              v-model="reportSource"
              aria-label="报告来源"
              @change="
                reportStart = '';
                reportEnd = '';
                reportContextChanged();
              "
            >
              <option value="">普通附件（保留原路径）</option>
              <option
                v-for="s in groups"
                :key="s.source_id"
                :value="s.source_id"
              >
                {{ s.name }} · {{ s.source_id.slice(0, 6) }}
              </option>
            </select>
          </label>
          <template v-if="reportSource">
            <label
              >从（含）<input
                type="datetime-local"
                v-model="reportStart"
                aria-label="报告开始时间"
                @change="reportContextChanged"
            /></label>
            <label
              >到（不含）<input
                type="datetime-local"
                v-model="reportEnd"
                aria-label="报告结束时间"
                @change="reportContextChanged"
            /></label>
            <p>
              聊天摘要和报告只使用所选会话、北京时间范围内的原消息；留空表示不限。引用可点击复查。
            </p>
          </template>
          <p v-else>
            选择聊天会话后，报告仅依据该会话内的消息生成。
          </p>
        </fieldset>
        <div v-if="reportSource" class="row report-actions">
          <el-button :disabled="busy" @click="run(analyzeChat)"
            >生成会话摘要</el-button
          >
          <span>按上方会话与时间汇总关键信息</span>
        </div>
        <div
          v-if="analysis?.source_id && analysis.source_id === reportSource"
          class="panel analysis-result"
        >
          <b>聊天摘要</b>
          <p>{{ analysis.summary }}</p>
          <p><b>关键词：</b>{{ analysis.keywords.join("、") }}</p>
          <p v-if="analysis.key_points.length">
            <b>要点：</b>{{ analysis.key_points.join("；") }}
          </p>
        </div>
        <div class="row">
          <el-input
            v-model="input"
            maxlength="200"
            placeholder="输入报告主题"
            @keyup.enter="run(submit)"
          />
          <el-button type="primary" :loading="busy" @click="run(submit)"
            >生成报告</el-button
          >
        </div>
        <el-checkbox v-if="!reportSource && !cloudRag" v-model="hybrid"
          >联合网络检索（示例来源）</el-checkbox
        >
        <article v-for="r in reports" :key="r.report_id">
          <p class="report-scope-label">
            {{ reportScopelabel(r) }} · 生成于 {{ displayTime(r.created_at) }}
          </p>
          <pre>{{ r.markdown }}</pre>
          <p v-if="r.warnings.length" class="report-warning">
            检索提示：{{ warningText(r) }}
          </p>
          <Sources :items="r.sources" />
          <el-button :disabled="busy" @click="run(() => download(r.report_id))"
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
.panel {
  padding: 14px 16px;
  background: #edf7f4;
  border-radius: 10px;
  margin: 14px 0;
}
.notice {
  border-left: 4px solid #cb7d28;
  color: #75450f;
  font-size: 14px;
  line-height: 1.7;
}
.stream-draft {
  padding: 12px 16px;
  background: #f7faf9;
  border-left: 3px solid #11685e;
  margin-top: 16px;
}
.report-actions span {
  color: #59716b;
  font-size: 13px;
}
.report-scope-label {
  margin: 0 0 8px;
  color: #36534d;
  font-weight: 600;
}
.report-warning {
  padding: 8px 10px;
  border-left: 3px solid #cb7d28;
  background: #fff6e8;
  color: #75450f;
  font-size: 13px;
}
.analysis-result b {
  color: #174f46;
}
.error-text {
  color: #a33a2b;
  overflow-wrap: anywhere;
}
</style>
