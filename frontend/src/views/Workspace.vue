<script setup lang="ts">
import {
  computed,
  ref,
  onMounted,
  onBeforeUnmount,
  defineAsyncComponent,
} from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { useSession } from "../stores/session";
import { createTaskDraft, type TaskDraft } from "../domain/tasks";
import {
  api,
  ask,
  authorizeCloud,
  cloudRag,
  download,
  notify,
  type Model,
} from "../api";
import { isAbortError, waitForDocument } from "../api/polling";
import { shanghai, type Source } from "../api/inbox";
import CampusNav from "../components/CampusNav.vue";
import Glyph from "../components/Glyph.vue";
import Inbox from "./Inbox.vue";
const Reports = defineAsyncComponent(() => import("./Reports.vue"));

const Questions = defineAsyncComponent(() => import("./Questions.vue"));
const Documents = defineAsyncComponent(() => import("./Documents.vue"));
const session = useSession(),
  busy = ref(false),
  tab = ref("消息中心");
const groups = ref<Source[]>([]),
  group = ref<string[]>([""]);
const selectedReport = ref("");
const reportReader = ref<InstanceType<typeof Reports>>();
const reportAnalysis = ref<Model["Analysis"]>();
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
  reportHybrid = ref(false),
  streamNotice = ref(""),
  uploadingIds = ref<string[]>([]);

const pages: Record<string, string> = {
  消息中心: "消息中心",
  待办: "待办事项",
  资料: "资料管理",
  问答: "智能问答",
  报告: "报告生成",
};
const currentLibrary = computed(() =>
  libraries.value.find((k) => k.kb_id === session.kb),
);
const inbox = ref<InstanceType<typeof Inbox>>();
const reminders = ref<Model["Reminder"][]>([]);
const messageCount = ref(0);
const sync = ref("正在加载");
const loadFailed = ref(false);
function navigate(name: string) {
  if (tab.value !== name) input.value = "";
  tab.value = name;
}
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

// Consent is local to this session and can be requested while workspace data loads.
const requestingConsent = ref(false);
async function requestConsent() {
  if (requestingConsent.value) return;
  requestingConsent.value = true;
  try {
    await authorizeCloud();
  } catch (error) {
    notify(error);
  } finally {
    requestingConsent.value = false;
  }
}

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

const toolTurn = ref<{ id: string; drafts: TaskDraft[] }>();
function resolved(key: string) {
  if (toolTurn.value)
    toolTurn.value.drafts = toolTurn.value.drafts.filter((d) => d.key !== key);
}
function stopConversation() {
  toolTurn.value = undefined;
  asking.value = "";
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
const asking = ref(""),
  historyFailed = ref(false),
  unknownScope = ref(false);
// Conversation summaries do not carry filters. Keep exact scopes in memory only.
const scopes = new Map<
  string,
  {
    group: string[];
    hybrid: boolean;
  }
>();
function clearConversation() {
  historyFailed.value = unknownScope.value = false;
  stopConversation();
  cid.value = "";
  messages.value = [];
}
function resetScope() {
  hybrid.value = false;
  scopeChanged();
}
function scopeChanged() {
  // Keep the thread and its citations, but retire actions from the old scope.
  toolTurn.value = undefined;
  unknownScope.value = false;
  if (!cid.value) return;
  scopes.set(cid.value, {
    group: [...group.value],
    hybrid: hybrid.value,
  });
}

async function sourcePurged(id: string, removed: boolean) {
  if (analysis.value?.source_id === id) analysis.value = undefined;
  if (reportSource.value === id) {
    stopReports();
    reportAnalysis.value = undefined;
  }
  if (group.value.includes(id)) {
    if (removed) group.value = group.value.filter((value) => value !== id);
    if (!group.value.length) group.value = [""];
    resetScope();
  }
  await load();
  if (cid.value && !asking.value) await history();
}
async function reloadWorkspace() {
  await Promise.all([load(), inbox.value?.load()]);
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
    loadFailed.value = false;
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
      reportAnalysis.value = undefined;
    }
    for (const document of documents)
      if (
        !batches.value.has(document.doc_id) &&
        ["pending", "parsing", "indexing", "deleting"].includes(document.status)
      )
        trackDocument(document, kb);
    return true;
  } catch (error) {
    if (!isAbortError(error) && alive && serial === loadSerial) {
      loadFailed.value = true;
      notify(error);
    }
    return false;
  }
}

async function select(k: string) {
  if (k && k === session.kb && inbox.value) {
    await reloadWorkspace();
    return;
  }
  loadSerial++;
  loadAbort?.abort();
  loadAbort = undefined;
  stopConversation();
  stopReports();
  stopDocumentPolls();
  scopes.clear();
  unknownScope.value = historyFailed.value = false;
  messageCount.value = 0;
  reminders.value = [];
  sync.value = "正在加载";
  session.kb = k;
  group.value = [""];
  reportSource.value = reportStart.value = reportEnd.value = "";
  selectedReport.value = "";
  reportAnalysis.value = undefined;
  reportHybrid.value = false;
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
const libraryState = ref<"loading" | "ready" | "failed">("loading");
async function refresh(k = "") {
  libraryState.value = "loading";
  try {
    libraries.value = await api("/kbs");
    libraryState.value = "ready";
  } catch (error) {
    libraryState.value = "failed";
    throw error;
  }
  await select(k || libraries.value[0]?.kb_id || "");
}
async function create() {
  const { value } = await ElMessageBox.prompt(
    "请输入知识库名称",
    "新建知识库",
    {
      confirmButtonText: "创建",
      cancelButtonText: "取消",
      inputPlaceholder: "例如 软件工程课程",
      inputPattern: /\S/,
      inputErrorMessage: "请输入知识库名称",
    },
  );
  const kb = await api<Model["KB"]>("/kbs", "POST", { name: value });
  await refresh(kb.kb_id);
}
async function remove(path: string) {
  const library = libraries.value.find((k) => path === "/kbs/" + k.kb_id);
  const target = docs.value.find((doc) => path === "/documents/" + doc.doc_id);
  await ElMessageBox.confirm(
    library
      ? "永久删除知识库「" +
          library.name +
          "」？库内的会话、消息、资料、待办、问答和报告将一并删除，无法恢复。"
      : target
        ? "确认删除「" + target.filename + "」及关联数据？"
        : "确认删除这项内容及关联数据？",
    "删除确认",
    {
      confirmButtonText: "删除",
      cancelButtonText: "取消",
    },
  );
  const kb = session.kb;
  await api(path, "DELETE");
  if (kb !== session.kb || !alive) return;
  if (path.startsWith("/documents/")) {
    const docId = path.slice("/documents/".length);
    documentPolls.get(docId)?.abort();
    documentPolls.delete(docId);
    uploadingIds.value = uploadingIds.value.filter((id) => id !== docId);
  }
  if (!library || library.kb_id === kb)
    analysis.value = reportAnalysis.value = undefined;
  if (library) {
    libraries.value = libraries.value.filter((k) => k.kb_id !== library.kb_id);
    if (library.kb_id === kb) await select(libraries.value[0]?.kb_id || "");
    ElMessage.success("知识库已删除");
  } else {
    await load();
    await history();
  }
}

function updateDocument(next: Model["Document"]) {
  const exists = docs.value.some((doc) => doc.doc_id === next.doc_id);
  docs.value = exists
    ? docs.value.map((doc) => (doc.doc_id === next.doc_id ? next : doc))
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
          alive && session.kb === kb && documentPolls.get(docId) === controller,
      },
    );
    if (!alive || session.kb !== kb || documentPolls.get(docId) !== controller)
      return;
    updateDocument(state);
    if (state.status === "failed" || state.status === "delete_failed")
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
async function upload(files: File[]) {
  const kb = session.kb;
  await run(async () => {
    for (const file of files) {
      const data = new FormData();
      data.append("kb_id", kb);
      data.append("file", file);
      try {
        const accepted = await api<Model["Document"]>(
          "/documents",
          "POST",
          data,
        );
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
    historyFailed.value = false;
    if (!asking.value) draft.value = "";
    messages.value = result;
    return true;
  } catch (error) {
    if (!isAbortError(error) && alive && serial === historySerial) {
      historyFailed.value = true;
      notify(error);
    }
    return false;
  }
}
async function removeConversation(chat: Model["Conversation"]) {
  const kb = session.kb;
  const id = chat.conversation_id;
  try {
    await ElMessageBox.confirm(
      "确定删除「" +
        chat.title +
        "」及全部问答记录？删除后无法恢复。原聊天消息、附件和待办会保留。",
      "删除历史会话",
      { type: "warning", confirmButtonText: "删除", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  if (!alive || kb !== session.kb) return;
  await run(async () => {
    await api("/chat/conversations/" + id, "DELETE");
    if (!alive || kb !== session.kb) return;
    chats.value = chats.value.filter((item) => item.conversation_id !== id);
    scopes.delete(id);
    if (cid.value === id) clearConversation();
    ElMessage.success("已删除问答会话");
  });
}
function conversationChanged(id: string) {
  if (busy.value) return;
  input.value = "";
  cid.value = id;
  historyFailed.value = false;
  const saved = scopes.get(id);
  const scope =
    saved &&
    saved.group.every(
      (id) => !id || groups.value.some((s) => s.source_id === id),
    )
      ? saved
      : undefined;
  unknownScope.value = !scope;
  group.value = scope?.group || [""];
  hybrid.value = !!scope?.hybrid && !cloudRag.value;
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
function chatFilters(): Model["QuestionFilters"] | undefined {
  const [first, ...others] = group.value.filter(Boolean).sort();
  if (!first || tab.value !== "问答") return undefined;
  return {
    source_id: first,
    ...(others.length ? { additional_source_ids: others } : {}),
    ...(group.value.includes("") ? { include_attachments: true } : {}),
  };
}
async function submit() {
  const question = input.value.trim();
  if (!question) return;
  if (tab.value !== "问答") return;
  const kb = session.kb;
  const before = askSerial;
  await authorizeCloud();
  if (
    !alive ||
    kb !== session.kb ||
    before !== askSerial ||
    tab.value !== "问答"
  )
    return;
  // 只有明确的聊天提问才允许从附件切换到群聊。短群名可能与附件标题重合。
  const mentionsChat = /群|会话|聊天|整理成待办|提取待办/.test(question);
  const matches = mentionsChat
    ? groups.value.filter(
        (g) => g.name.length >= 2 && question.includes(g.name),
      )
    : [];
  const chatsSelected = group.value.some(Boolean);
  if (
    (!chatsSelected && matches.length > 1) ||
    (chatsSelected &&
      matches.some(
        (g) =>
          !matches.some(
            (s) => s.name === g.name && group.value.includes(s.source_id),
          ),
      ))
  )
    throw Error("请在检索范围中勾选问题涉及的会话");
  if (!chatsSelected && matches.length === 1) {
    group.value = [matches[0].source_id];
    resetScope();
  }
  if (
    !group.value.some(Boolean) &&
    /群里|群聊|整理成待办|提取待办/.test(question)
  )
    throw Error("请先在检索范围中勾选聊天会话");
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
  scopeChanged();
  asking.value = question;
  try {
    let candidates: TaskDraft[] = [];
    await ask(
      { kb_id: kb, mode, question, conversation_id: conversation, filters },
      (event, value) => {
        if (!alive || serial !== askSerial) return;
        if (event === "tools")
          candidates = value.suggestions.map((s: Model["Suggestion"]) =>
            createTaskDraft(s, value.rows),
          );
        if (event === "done" && candidates.length)
          toolTurn.value = { id: value.message_id, drafts: candidates };
        if (event === "delta") draft.value += value.text;
      },
      controller.signal,
    );
    input.value = "";
  } catch (error) {
    if (isAbortError(error) || !alive || serial !== askSerial) return;
    streamNotice.value =
      "回答中断，问题已保留。请核对会话记录后再决定是否重试。";
    notify(error);
  } finally {
    if (alive && serial === askSerial && kb === session.kb) {
      const refreshed = await history();
      asking.value = "";
      if (alive && serial === askSerial && refreshed) draft.value = "";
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
  const mode = reportSource.value
    ? "local"
    : reportHybrid.value
      ? "hybrid"
      : "local";
  const payload: Model["ReportInput"] = {
    kb_id: kb,
    topic: question,
    mode,
    ...(reportSource.value ? { source_id: reportSource.value, ...range } : {}),
  };
  const created = await api<Model["Report"]>("/reports", "POST", payload, {
    signal: controller.signal,
  });
  if (!alive || serial !== reportSerial || kb !== session.kb) return;
  reports.value = [
    created,
    ...reports.value.filter((r) => r.report_id !== created.report_id),
  ];
  selectedReport.value = created.report_id;
  await load();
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
  if (
    result.source_id !== reportSource.value ||
    JSON.stringify(range) !== JSON.stringify(reportRange())
  )
    return;
  if (alive && kb === session.kb) reportAnalysis.value = result;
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
    <CampusNav
      :tab="tab"
      :pages="pages"
      :libraries="libraries"
      :busy="busy"
      :reminders="reminders"
      :groups="groups"
      :reports="reports"
      @source="
        (id) => {
          inbox?.openSource(id);
          navigate('消息中心');
        }
      "
      @report="
        (id) => {
          reportReader?.reveal(id);
          selectedReport = id;
          navigate('报告');
        }
      "
      :message-count="messageCount"
      @navigate="navigate"
      @select="(k) => run(() => select(k))"
      @create="run(create)"
      @remove="(id) => run(() => remove('/kbs/' + id))"
      @task="
        (t) => {
          navigate('待办');
          inbox?.showTask(t);
        }
      "
    >
      <template #consent>
        <div
          v-if="cloudRag"
          class="consent-row"
          title="请仅使用已获授权的脱敏资料"
        >
          <span
            >智能处理 · {{ session.cloudAllowed ? "已授权" : "尚未授权" }}</span
          >
          <button
            class="plain"
            v-if="session.cloudAllowed"
            @click="session.cloudAllowed = false"
          >
            撤销授权
          </button>
          <button
            class="plain"
            v-else
            :disabled="requestingConsent"
            @click="requestConsent"
          >
            授权智能处理
          </button>
        </div>
      </template>
    </CampusNav>
    <section class="workpane">
      <header class="topline">
        <h2>{{ currentLibrary?.name || "校园工作空间" }}</h2>
        <span class="slash">/</span>
        <strong>{{ currentLibrary ? pages[tab] : "知识库" }}</strong>
        <button
          v-if="currentLibrary && tab === '待办'"
          class="primary-action"
          @click="inbox?.newTask()"
        >
          <Glyph name="plus" :size="16" />新建待办
        </button>
        <div
          v-if="currentLibrary && tab === '资料'"
          id="document-actions"
        ></div>
        <button
          v-if="currentLibrary && tab === '问答'"
          class="primary-action"
          :disabled="busy"
          @click="
            clearConversation();
            input = '';
          "
        >
          <Glyph name="plus" :size="16" />新建对话
        </button>
        <div id="report-actions" v-if="currentLibrary && tab === '报告'"></div>
        <div
          id="message-actions"
          v-if="currentLibrary && tab === '消息中心'"
        ></div>
      </header>
      <div
        class="workbody"
        :class="{
          taskspace: tab === '待办',
          reportspace: currentLibrary && tab === '报告',
          qaspace: currentLibrary && tab === '问答',
          docspace: currentLibrary && tab === '资料',
          mailspace: currentLibrary && tab === '消息中心',
        }"
      >
        <template v-if="currentLibrary">
          <Inbox
            ref="inbox"
            :documents="docs"
            @resolved="resolved"
            :groups="groups"
            @reminders="(value) => (reminders = value)"
            @count="(value) => (messageCount = value)"
            @sync="(value) => (sync = value)"
            @messages="navigate('消息中心')"
            :key="session.kb"
            :kb="session.kb"
            :tab="tab"
            @changed="run(load)"
            @purged="sourcePurged"
            @tasks="
              tab = '待办';
              input = '';
            "
          />
          <Documents
            v-if="tab === '资料'"
            :key="session.kb"
            :docs="docs"
            :groups="groups"
            :busy="busy"
            :failed="loadFailed"
            :analysis="analysis"
            :tracking="uploadingIds"
            @upload="upload"
            @refresh="run(load)"
            @retry="retryDocument"
            @analyze="(doc) => run(() => analyzeDocument(doc))"
            @remove="(doc) => run(() => remove('/documents/' + doc.doc_id))"
          />
          <Questions
            :tool-turn="toolTurn"
            @review="inbox?.reviewAssistant($event)"
            @ignore="resolved"
            v-else-if="tab === '问答'"
            :key="session.kb"
            :kb="session.kb"
            :groups="groups"
            :busy="busy"
            :messages="messages"
            :chats="chats"
            :cid="cid"
            :draft="draft"
            :notice="streamNotice"
            :asking="asking"
            :unknown-scope="unknownScope"
            :failed="historyFailed"
            v-model:group="group"
            v-model:hybrid="hybrid"
            v-model:input="input"
            @conversation="conversationChanged"
            @remove="removeConversation"
            @scope="scopeChanged"
            @source="resetScope"
            @submit="run(submit)"
            @retry="run(history)"
          />
          <Reports
            ref="reportReader"
            v-else-if="tab === '报告'"
            :key="session.kb"
            :groups="groups"
            :items="reports"
            :busy="busy"
            :failed="loadFailed"
            :analysis="reportAnalysis"
            v-model:selected="selectedReport"
            v-model:source="reportSource"
            v-model:start="reportStart"
            v-model:end="reportEnd"
            v-model:hybrid="reportHybrid"
            @reset="reportAnalysis = undefined"
            @analyze="run(analyzeChat)"
            @generate="(topic) => run(() => submitReport(topic))"
            @refresh="run(load)"
            @download="(id) => run(() => download(id))"
          />
        </template>
        <div v-else class="first-library">
          <p v-if="libraryState === 'loading'" role="status">正在加载知识库…</p>
          <template v-else-if="libraryState === 'failed'"
            ><h2>知识库加载失败</h2>
            <p>请检查连接后重试。</p>
            <button
              class="primary-action"
              :disabled="busy"
              @click="run(() => refresh())"
            >
              <Glyph name="refresh" :size="16" />重新加载
            </button></template
          >
          <template v-else>
            <Glyph name="folder" :size="34" />
            <h2>创建第一个知识库</h2>
            <p>
              用课程或项目命名，集中管理聊天记录、待办和资料。<br />请只导入已获授权的脱敏内容。
            </p>
            <button
              class="primary-action"
              :disabled="busy"
              @click="run(create)"
            >
              <Glyph name="plus" :size="16" />创建知识库
            </button>
          </template>
        </div>
      </div>
      <footer class="workspace-status">
        <span
          v-if="currentLibrary"
          :class="{ offline: loadFailed || sync !== '已同步' }"
          ><i />{{ loadFailed ? "加载失败" : sync }}</span
        >
        <span v-else>校园工作空间</span>
        <button
          v-if="currentLibrary"
          class="plain"
          aria-label="刷新"
          title="刷新当前知识库"
          @click="run(reloadWorkspace)"
        >
          <Glyph name="refresh" :size="14" /> 北京时间 · 自动刷新
        </button>
      </footer>
    </section>
  </main>
</template>

<style scoped>
.panel {
  padding: 14px 16px;
  background: #edf7f4;
  border-radius: 10px;
  margin: 14px 0;
}

.error-text {
  color: #a33a2b;
  overflow-wrap: anywhere;
}
.consent-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: auto 12px 0;
  padding: 8px 4px;
  font-size: 12px;
  color: var(--muted);
}
.consent-row button {
  font-size: 12px;
  padding: 5px;
  color: var(--dark);
}
</style>
