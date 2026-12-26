<script setup lang="ts">
import { sourceLabel } from "../api/inbox";
import {
  computed,
  watch,
  ref,
  onMounted,
  onBeforeUnmount,
  nextTick,
} from "vue";
import MediaImport from "../components/MediaImport.vue";
import Glyph from "../components/Glyph.vue";
import "./messages.css";
import { ElMessage, ElDialog, ElMessageBox } from "element-plus";
import { api, notify, cloudRag, type Model } from "../api";
import { isAbortError, waitForDocument } from "../api/polling";
import {
  displayTime,
  type Source,
  type ChatRow,
  type Suggestion,
} from "../api/inbox";
export interface ReadingPosition {
  scope: string;
  id: string;
  scrollTop: number;
  limit: number;
  keyword: string;
  sender: string;
  exactSender: boolean;
  descending: boolean;
}
const props = defineProps<{
  position?: ReadingPosition;
  kb: string;
  draftCount: number;
  documents: Model["Document"][];
}>();
const emit = defineEmits<{
  remember: [position: ReadingPosition];
  review: [Suggestion[], ChatRow[], string];
  manual: [ChatRow[]];
  changed: [];
  purged: [id: string, removed: boolean];
  count: [number];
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
  exactSender = ref(false),
  startDay = ref(""),
  endDay = ref("");
const senderQuery = computed(() => sender.value.trim().toLowerCase());
const invalidDates = computed(
  () => !!endDay.value && startDay.value > endDay.value,
);
const filterCount = computed(
  () =>
    Number(!!senderQuery.value) + Number(!!(startDay.value || endDay.value)),
);
watch(rows, (value) => emit("count", value.length));
const activeId = ref(""),
  expanded = ref(false),
  draftsOpen = ref(!!props.draftCount);
const readerCollapsed = defineModel<boolean>("readerCollapsed", {
  default: false,
});
const readerLabel = computed(() =>
  draftsOpen.value && props.draftCount ? "待办建议" : "消息详情",
);
const toggleLabel = computed(
  () => (readerCollapsed.value ? "展开" : "收起") + readerLabel.value,
);
function showDrafts() {
  draftsOpen.value = true;
  readerCollapsed.value = false;
}
function toggleDrafts() {
  if (!draftsOpen.value || readerCollapsed.value) return showDrafts();
  draftsOpen.value = false;
}
function toggleMessage(id: string) {
  selected.value = selected.value.includes(id)
    ? selected.value.filter((item) => item !== id)
    : [...selected.value, id];
}
const activeSource = computed(() =>
  sources.value.find((s) => s.source_id === source.value),
);
const focus = ref(""),
  context = ref<ChatRow[]>([]);
interface ImportJob {
  docId: string;
  filename: string;
  status: string;
  error: string;
  pollingStopped: boolean;
  progress?: Model["Document"]["index_progress"];
}
const importJob = ref<ImportJob>();
let listRequest = 0;
let alive = true,
  importSerial = 0,
  importAbort: AbortController | undefined,
  reviewSerial = 0,
  reviewAbort: AbortController | undefined;
const stamps = new WeakMap<ChatRow, string>();
function timestamp(m: ChatRow) {
  let value = stamps.get(m);
  if (!value) {
    value = displayTime(m.sent_at);
    stamps.set(m, value);
  }
  return value;
}
const chronological = computed(() =>
  [...rows.value].sort((a, b) => Date.parse(a.sent_at) - Date.parse(b.sent_at)),
);
const visible = computed(() =>
  chronological.value.filter(
    (m) =>
      (!senderQuery.value ||
        (exactSender.value
          ? m.sender === sender.value
          : m.sender.toLowerCase().includes(senderQuery.value))) &&
      (!startDay.value || dateKey(m) >= startDay.value) &&
      (!endDay.value || dateKey(m) <= endDay.value) &&
      m.body.includes(keyword.value.trim()),
  ),
);

const thread = ref<HTMLElement>();
const list = ref<HTMLElement>();
const loadingContext = ref(false),
  contextFailed = ref(false),
  loadFailed = ref(false);
const orderDesc = ref(false);
const ordered = computed(() =>
  orderDesc.value ? [...visible.value].reverse() : visible.value,
);
const current = computed(
  () =>
    ordered.value.find((m) => m.msg_id === activeId.value) ?? ordered.value[0],
);
// Render long imports in batches while filters and selection use the complete conversation.
const pageSize = 80;
const limit = ref(pageSize);
const rendered = computed(() =>
  ordered.value
    .slice(0, limit.value)
    .map((m) => ({ m, part: preview(m.body) })),
);
function moreRows() {
  const el = list.value;
  if (
    el &&
    el.scrollHeight - el.scrollTop - el.clientHeight < 220 &&
    limit.value < ordered.value.length
  )
    limit.value += pageSize;
}
function preview(body: string) {
  const term = keyword.value.trim(),
    index = body.indexOf(term);
  if (!term || index < 0)
    return { before: body.slice(0, 120), match: "", after: "" };
  const start = Math.max(0, index - 4);
  return {
    before: (start ? "…" : "") + body.slice(start, index),
    match: term,
    after: body.slice(index + term.length, index + term.length + 100),
  };
}
const colors = ["#e4e6f7", "#f2e5dd", "#dfedeb", "#eee5f2", "#e5ebf4"];
const senders = computed(() => [...new Set(rows.value.map((m) => m.sender))]);
function suggestSenders(query: string) {
  const term = exactSender.value ? "" : query.trim().toLowerCase();
  const matches = senders.value
    .filter((name) => name.toLowerCase().includes(term))
    .map((value) => ({ value }));
  return term ? matches : [{ value: "" }, ...matches];
}
const avatarColors = computed(
  () =>
    new Map(
      senders.value.map((sender, i) => [sender, colors[i % colors.length]]),
    ),
);
function avatar(sender: string) {
  return avatarColors.value.get(sender);
}
function dateKey(m: ChatRow) {
  return timestamp(m).slice(0, 10);
}
function dateLabel(m: ChatRow) {
  return dateKey(m).replace(/^(\d+)-0?(\d+)-0?(\d+)/, "$1年$2月$3日");
}
function openMessage(m: ChatRow) {
  activeId.value = m.msg_id;
  draftsOpen.value = false;
}
function resetFilters() {
  sender.value = startDay.value = endDay.value = "";
  exactSender.value = false;
  orderDesc.value = false;
  activeId.value = "";
  list.value?.scrollTo(0, 0);
}
function clearFilters() {
  keyword.value = "";
  resetFilters();
}
async function copyBody(body: string) {
  try {
    await navigator.clipboard.writeText(body);
    ElMessage.success("已复制原文");
  } catch {
    ElMessage.warning("无法访问剪贴板，请选中原文复制");
  }
}
watch([keyword, sender, exactSender, startDay, endDay, orderDesc], () => {
  activeId.value = "";
  limit.value = pageSize;
  list.value?.scrollTo(0, 0);
});
watch(draftsOpen, () => thread.value?.scrollTo(0, 0));
watch(
  () => props.draftCount,
  (n) => {
    if (!n) draftsOpen.value = false;
  },
);
const chosen = computed(() =>
  visible.value.filter((m) => selected.value.includes(m.msg_id)),
);
const base = () => "?kb_id=" + props.kb + "&source_id=" + source.value;
const scopeId = () => props.kb + ":" + source.value;
// The message center is unmounted when navigating to another workspace tab.
const rangeKey = () => "message-dates:" + scopeId();
watch(
  scopeId,
  () => {
    const saved = sessionStorage.getItem(rangeKey()) || "";
    const [start = "", end = ""] = saved.split("|");
    startDay.value = start;
    endDay.value = end;
  },
  { immediate: true, flush: "sync" },
);
watch([startDay, endDay], ([start, end]) => {
  if (!source.value) return;
  if (start || end) sessionStorage.setItem(rangeKey(), start + "|" + end);
  else sessionStorage.removeItem(rangeKey());
});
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
async function refresh(position?: ReadingPosition) {
  rows.value = [];
  limit.value = pageSize;
  list.value?.scrollTo(0, 0);
  selected.value = [];
  focus.value = "";
  keyword.value = sender.value = "";
  exactSender.value = false;
  loadFailed.value = false;
  activeId.value = "";
  const id = ++listRequest;
  if (!source.value) return;
  try {
    const data = await api<ChatRow[]>("/chat-messages" + base());
    if (!alive || id !== listRequest) return;
    rows.value = data;
    if (position?.scope !== scopeId()) return;
    keyword.value = position.keyword;
    sender.value = position.sender;
    exactSender.value = position.exactSender;
    orderDesc.value = position.descending;
    // Let filter watchers reset the list before restoring a later batch.
    await nextTick();
    if (!alive || id !== listRequest || position.scope !== scopeId()) return;
    const index = ordered.value.findIndex((m) => m.msg_id === position.id);
    if (index < 0) return;
    limit.value = Math.max(position.limit, index + pageSize);
    activeId.value = position.id;
    await nextTick();
    if (alive && id === listRequest) list.value?.scrollTo(0, position.scrollTop);
  } catch (error) {
    if (alive && id === listRequest) {
      loadFailed.value = true;
      notify(error);
    }
  }
}
async function init() {
  sources.value = await api("/message-sources?kb_id=" + props.kb);
  const selected = sources.value.some(
    (item) => item.source_id === source.value,
  );
  source.value = selected ? source.value : sources.value[0]?.source_id || "";
  await nextTick();
  if (!alive) return;
  creating.value = !source.value;
  await refresh(props.position);
  restoreImport();
}
onMounted(() => run(init));
onBeforeUnmount(() => {
  if (current.value && current.value.source_id === source.value) {
    emit("remember", {
      scope: scopeId(),
      id: current.value.msg_id,
      scrollTop: list.value?.scrollTop ?? 0,
      limit: limit.value,
      keyword: keyword.value,
      sender: sender.value,
      exactSender: exactSender.value,
      descending: orderDesc.value,
    });
  }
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
  await changeSource();
  emit("changed");
}
// Restore only the current conversation. Reading status must never submit a retry.
function restoreImport() {
  if (!alive || importJob.value || !activeSource.value) return;
  const ids = new Set(activeSource.value.doc_ids);
  const doc = props.documents.find(
    (d) =>
      ids.has(d.doc_id) &&
      ["pending", "parsing", "indexing", "failed"].includes(d.status),
  );
  if (!doc) return;
  const controller = new AbortController();
  importAbort = controller;
  const job = {
    docId: doc.doc_id,
    filename: doc.filename,
    status: doc.status,
    error: doc.error_message || "",
    pollingStopped: false,
  };
  importJob.value = job;
  if (doc.status !== "failed")
    void followDocument(
      job,
      ++importSerial,
      props.kb,
      source.value,
      controller,
    );
}
watch(() => props.documents, restoreImport);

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
      async (id, signal) => {
        const doc = await api<Model["Document"]>(
          "/documents/" + id,
          "GET",
          undefined,
          {
            signal,
          },
        );
        if (alive && serial === importSerial && importJob.value?.docId === id)
          importJob.value.progress = doc.index_progress;
        return doc;
      },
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
const mediaMode = ref(false);
const mediaKey = ref(0);
watch(showImport, () => {
  mediaMode.value = false;
  mediaKey.value++;
});
function appendRecord(record: string) {
  text.value = [text.value.trimEnd(), record].filter(Boolean).join("\n");
  mediaMode.value = false;
  mediaKey.value++;
}
async function upload(file?: File, content = text.value) {
  // FormData 的文本字段会把换行扩为 CRLF。以 UTF-8 文件发送，保留粘贴的字节数。
  const payload =
    file ??
    new File([content], "chat.txt", { type: "text/plain;charset=utf-8" });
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
  const doc = await api<Model["Document"]>("/chat-imports", "POST", form, {
    signal: controller.signal,
  });
  if (serial !== importSerial || !alive) return;
  const job: ImportJob = {
    docId: doc.doc_id,
    filename: doc.filename,
    status: doc.status,
    error: "",
    pollingStopped: false,
  };
  importJob.value = job;
  if (activeSource.value && !activeSource.value.doc_ids?.includes(doc.doc_id))
    activeSource.value.doc_ids = [
      ...(activeSource.value.doc_ids ?? []),
      doc.doc_id,
    ];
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
const retryContext = ref(0);
watch(
  [() => current.value?.msg_id, source, retryContext],
  async ([id], _, onCleanup) => {
    context.value = [];
    focus.value = "";
    expanded.value = false;
    contextFailed.value = false;
    loadingContext.value = false;
    thread.value?.scrollTo(0, 0);
    if (!id || current.value?.source_id !== source.value) return;
    const controller = new AbortController();
    onCleanup(() => controller.abort());
    loadingContext.value = true;
    try {
      const result = await api<Model["ChatContext"]>(
        "/chat-messages/" + id + "/context" + base(),
        "GET",
        undefined,
        { signal: controller.signal },
      );
      if (controller.signal.aborted) return;
      if (result.focus_id !== current.value?.msg_id) {
        contextFailed.value = true;
        return;
      }
      context.value = result.messages;
      focus.value = result.focus_id;
    } catch (error) {
      if (!controller.signal.aborted) contextFailed.value = true;
    } finally {
      if (!controller.signal.aborted) loadingContext.value = false;
    }
  },
);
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
      try {
        await ElMessageBox.confirm(
          `未自动识别到待办。要将选中的 ${evidence.length} 条消息关联到一条待办，手动填写任务内容吗？`,
          "手动创建待办",
          { confirmButtonText: "手动创建", cancelButtonText: "返回选择" },
        );
      } catch {
        return;
      }
      if (alive && serial === reviewSerial && scope === scopeId())
        emit("manual", evidence);
      return;
    }
    emit("review", suggestions, evidence, scope);
    showDrafts();
  } catch (error) {
    if (!isAbortError(error)) notify(error);
  } finally {
    if (reviewAbort === controller) reviewAbort = undefined;
    if (serial === reviewSerial) reviewing.value = false;
  }
}
function openSource(id: string) {
  if (source.value === id) return;
  if (busy.value) {
    ElMessage.info("正在处理会话，请稍后再试");
    return;
  }
  source.value = id;
  void run(changeSource);
}
defineExpose({ openSource });
async function changeSource() {
  await nextTick();
  cancelReview();
  importSerial++;
  importAbort?.abort();
  importAbort = undefined;
  importJob.value = undefined;
  text.value = "";
  await refresh();
  restoreImport();
}
type SourceAction = "重命名会话" | "清空聊天记录" | "删除会话";
const operation = ref<SourceAction>("重命名会话");
const target = ref<Source>();
const newName = ref("");
const managing = ref(false);
function manage(action: SourceAction) {
  if (!activeSource.value || busy.value || reviewing.value) return;
  target.value = activeSource.value;
  newName.value = activeSource.value.name;
  operation.value = action;
  managing.value = true;
}
async function submitAction() {
  const item = target.value;
  if (
    !item ||
    !managing.value ||
    item.source_id !== source.value ||
    item.kb_id !== props.kb
  )
    return;
  const id = item.source_id,
    action = operation.value;
  const url = "/message-sources/" + id,
    query = "?kb_id=" + props.kb;
  if (action === "重命名会话") {
    const value = newName.value.trim();
    if (!value || value === item.name) return;
    const updated = await api<Source>(url + query, "PATCH", { name: value });
    if (!alive) return;
    Object.assign(item, updated);
    if (importJob.value)
      importJob.value.filename = "聊天记录 · " + updated.name + ".txt";
    managing.value = false;
    emit("changed");
    ElMessage.success("会话已重命名");
    return;
  }
  const remove = action === "删除会话";
  await api(url + (remove ? "" : "/messages") + query, "DELETE");
  if (!alive) return;
  sessionStorage.removeItem(rangeKey());
  resetFilters();
  managing.value = false;
  if (remove) {
    sources.value = sources.value.filter((s) => s.source_id !== id);
    source.value = sources.value[0]?.source_id || "";
    creating.value = sources.value.length === 0;
  } else item.doc_ids = [];
  emit("purged", id, remove);
  await changeSource();
  ElMessage.success(remove ? "会话已删除" : "聊天记录已清空");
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
    emit("changed");
  } else {
    job.status = "pending";
  }
  job.error = "";
  job.pollingStopped = false;
  job.progress = undefined;
  void followDocument(job, serial, props.kb, source.value, controller);
}
</script>
<template>
  <div class="message-hub">
    <Teleport to="#message-actions">
      <button
        v-if="sources.length"
        class="plain tool"
        :disabled="busy"
        @click="toggleCreating"
      >
        <Glyph name="plus" :size="16" />新建会话
      </button>
      <button
        v-if="source"
        class="primary-action"
        :disabled="busy"
        @click="showImport = true"
      >
        <Glyph name="upload" :size="16" />导入记录
      </button>
    </Teleport>
    <component
      :is="sources.length ? ElDialog : 'div'"
      v-if="creating"
      :model-value="creating"
      @close="creating = false"
      :title="sources.length ? '新建会话' : undefined"
      width="440px"
      :class="sources.length ? '' : 'mail-empty'"
      ><h2 v-if="!sources.length">创建第一个会话</h2>
      <div class="create-source">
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
      </div></component
    >
    <template v-if="source">
      <div class="source-bar">
        <div class="source-picker">
          <Glyph :name="activeSource?.kind === 'group' ? 'people' : 'chat'" />
          <b class="cut">{{
            activeSource ? sourceLabel(activeSource, sources) : ""
          }}</b><Glyph name="down" :size="15" />
          <select
            v-model="source"
            aria-label="当前会话"
            :disabled="busy"
            @change="run(changeSource)"
          >
            <option
              v-for="s in sources"
              :key="s.source_id"
              :value="s.source_id"
            >
              {{ sourceLabel(s, sources) }} ·
              {{ s.kind === "group" ? "群聊" : "私聊" }}
            </option>
          </select>
        </div>
        <el-dropdown
          trigger="click"
          placement="bottom-start"
          :disabled="busy || reviewing"
          @command="manage"
        >
          <button
            class="plain icon-action"
            aria-label="会话管理"
            title="会话管理"
            :disabled="busy || reviewing"
          >
            <Glyph name="more" :size="17" />
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="重命名会话"
                ><Glyph name="edit" :size="15" />重命名会话</el-dropdown-item
              >
              <el-dropdown-item command="清空聊天记录"
                ><Glyph name="mail" :size="15" />清空聊天记录</el-dropdown-item
              >
              <el-dropdown-item divided command="删除会话"
                ><span class="error-text"
                  ><Glyph name="trash" :size="15" /> 删除会话</span
                ></el-dropdown-item
              >
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <button
          class="plain icon-action"
          aria-label="刷新消息"
          title="刷新消息"
          :disabled="busy"
          @click="run(refresh)"
        >
          <Glyph name="refresh" :size="16" />
        </button>
        <span class="spacer" />
        <button
          v-if="draftCount"
          class="plain view-drafts"
          @click="toggleDrafts"
        >
          {{
            draftsOpen && !readerCollapsed ? "返回原文" : "待核对 " + draftCount
          }}
        </button>
        <button
          v-if="chosen.length"
          class="plain tool manual-task"
          :disabled="busy || reviewing || chosen.length > 100"
          @click="emit('manual', chosen)"
        >
          手动创建
        </button>
        <button
          class="plain tool extract"
          :disabled="busy || reviewing || !chosen.length || chosen.length > 100"
          @click="review"
        >
          <Glyph name="tasks" :size="16" />{{
            reviewing ? "提取中…" : "提取待办（" + chosen.length + "）"
          }}
        </button>
      </div>
      <el-dialog
        v-model="managing"
        :title="operation"
        width="440px"
        destroy-on-close
        :close-on-click-modal="false"
        :close-on-press-escape="!busy"
        :show-close="!busy"
      >
        <form
          v-if="target"
          class="source-action"
          @submit.prevent="run(submitAction)"
        >
          <p>
            当前{{ target.kind === "group" ? "群聊" : "私聊" }}「{{
              sourceLabel(target, sources)
            }}」
          </p>
          <el-input
            v-if="operation === '重命名会话'"
            v-model="newName"
            placeholder="输入新的会话名称"
            :disabled="busy"
            maxlength="80"
            show-word-limit
          />
          <template v-else>
            <p>
              {{
                operation === "删除会话"
                  ? "将删除此会话及全部聊天记录。"
                  : "将清空全部聊天记录，保留此会话。"
              }}对应导入批次和检索索引将一并移除。已保存的待办保留，原消息将无法查看。引用这些消息的报告和问答也可能无法查看。
            </p>
            <strong class="error-text">此操作无法撤销。</strong>
          </template>
          <footer>
            <el-button :disabled="busy" @click="managing = false"
              >取消</el-button
            >
            <el-button
              v-if="operation === '重命名会话'"
              native-type="submit"
              type="primary"
              :loading="busy"
              :disabled="!newName.trim() || newName.trim() === target.name"
              >保存名称</el-button
            >
            <el-button
              v-else
              type="danger"
              native-type="submit"
              :loading="busy"
              >{{
                operation === "删除会话" ? "确认删除会话" : "确认清空记录"
              }}</el-button
            >
          </footer>
        </form>
      </el-dialog>
      <el-dialog
        v-model="showImport"
        title="导入聊天记录"
        width="560px"
        destroy-on-close
      >
        <div class="mail-import">
          <strong>{{ activeSource?.name }}</strong>
          <p v-if="cloudRag" role="status">
            授权智能处理后，导入时会将聊天正文发送至云端向量服务。
          </p>
          <div class="import-tabs">
            <button
              class="plain"
              :aria-pressed="!mediaMode"
              :disabled="busy"
              @click="mediaMode = false"
            >
              文本 / TXT
            </button>
            <button
              class="plain"
              :aria-pressed="mediaMode"
              :disabled="busy"
              @click="mediaMode = true"
            >
              图片 / 语音 / 视频
            </button>
          </div>
          <MediaImport
            v-show="mediaMode"
            :key="source + ':' + mediaKey"
            :busy="busy"
            :has-draft="!!text.trim()"
            @append="appendRecord"
            @save="(record) => run(() => upload(undefined, record))"
          />
          <template v-if="!mediaMode">
            <p>请仅导入有权使用的脱敏记录。每条一行，时间按北京时间填写。</p>
            <el-input
              type="textarea"
              v-model="text"
              :rows="6"
              placeholder="2026-12-21 10:00 | 张老师 | 请提交项目报告。"
            />
            <div class="row import-actions">
              <span>UTF-8 · 最大 2 MiB</span>
              <el-button
                type="primary"
                :disabled="busy || !text.trim()"
                @click="run(() => upload())"
                >导入文本</el-button
              >
              <label class="plain file-trigger">
                <Glyph name="upload" :size="15" />上传 TXT 文件
                <input
                  aria-label="上传聊天记录"
                  type="file"
                  accept=".txt"
                  :disabled="busy || !!text"
                  @change="pick"
              /></label>
            </div>
          </template>
        </div>
      </el-dialog>
      <div v-if="importJob" class="import-status" role="status">
        <b>{{ importJob.filename }}</b>
        <span>
          {{
            importJob.status === "ready"
              ? "已可用"
              : importJob.status === "failed"
                ? "处理失败"
                : importJob.pollingStopped
                  ? "状态查询中断"
                  : importJob.progress
                    ? `处理中 · 已索引 ${importJob.progress.completed} / ${importJob.progress.total} 个知识块`
                    : "处理中（长记录可能需要几分钟，可离开本页，无需重复导入）"
          }}
        </span>
        <span v-if="importJob.error" class="error-text">{{
          importJob.error
        }}</span>
        <el-button
          v-if="importJob.status === 'failed' || importJob.pollingStopped"
          :disabled="busy"
          @click="run(retryImport)"
          >{{
            importJob.status === "failed" ? "重试处理" : "重新查询"
          }}</el-button
        >
      </div>

      <div v-if="busy && !rows.length" class="mail-empty">正在加载消息…</div>
      <div v-else-if="loadFailed" class="mail-empty">
        消息加载失败<button class="plain tool" @click="run(refresh)">
          重新加载
        </button>
      </div>
      <div v-else-if="!rows.length" class="mail-empty">
        <Glyph name="mail" :size="28" />会话暂无消息，请导入聊天记录。
      </div>
      <div
        v-else
        class="mail-grid"
        :class="{ 'reader-collapsed': readerCollapsed }"
      >
        <section class="mail-list">
          <div class="mail-search">
            <div>
              <Glyph name="search" :size="16" /><input
                v-model="keyword"
                placeholder="搜索消息正文"
                aria-label="搜索消息正文"
              /><button
                v-if="keyword"
                class="plain"
                aria-label="清除搜索"
                @click="keyword = ''"
              >
                <Glyph name="close" :size="15" />
              </button>
            </div>
            <el-popover
              trigger="click"
              placement="bottom-end"
              :width="344"
              popper-class="mail-filter-popup"
            >
              <template #reference>
                <button class="plain tool" :class="{ active: filterCount }">
                  <Glyph name="filter" :size="16" />筛选{{ filterCount || "" }}
                </button>
              </template>
              <div class="mail-filters">
                <div>
                  <label for="mail-sender">发送人</label>
                  <el-autocomplete
                    id="mail-sender"
                    v-model="sender"
                    aria-label="发送人"
                    placeholder="选择或输入发送人"
                    :fetch-suggestions="suggestSenders"
                    :teleported="false"
                    :debounce="0"
                    clearable
                    @input="exactSender = false"
                    @clear="exactSender = false"
                    @select="exactSender = !!sender"
                  >
                    <template #suffix
                      ><Glyph v-if="!sender" name="down" :size="14"
                    /></template>
                    <template #default="{ item }">{{
                      item.value || "全部发送人"
                    }}</template>
                  </el-autocomplete>
                </div>
                <div class="mail-dates">
                  <label
                    >开始日期<input
                      type="date"
                      v-model="startDay"
                      :max="endDay || undefined"
                      aria-label="开始日期"
                  /></label>
                  <label
                    >截止日期<input
                      type="date"
                      v-model="endDay"
                      :min="startDay || undefined"
                      aria-label="截止日期"
                  /></label>
                </div>
                <div class="mail-filter-footer">
                  <span v-if="invalidDates" role="alert"
                    >截止日期不能早于开始日期</span
                  >
                  <span v-else aria-live="polite"
                    >匹配 {{ visible.length }} 条消息</span
                  >
                  <button class="plain tool" @click="clearFilters">
                    重置筛选
                  </button>
                </div>
              </div>
            </el-popover>
          </div>
          <div class="list-meta">
            <span>{{ visible.length }} 条消息</span>
            <button v-if="selected.length" class="plain" @click="selected = []">
              清空选择
            </button>
            <button class="plain" @click="orderDesc = !orderDesc">
              <Glyph name="sort" :size="14" />{{
                orderDesc ? "最新在前" : "最早在前"
              }}
            </button>
          </div>
          <div ref="list" class="mail-scroll" @scroll="moreRows">
            <template v-for="({ m, part }, i) in rendered" :key="m.msg_id">
              <div
                v-if="!i || dateKey(m) !== dateKey(ordered[i - 1])"
                class="date-band"
              >
                {{ dateLabel(m) }}
              </div>
              <article
                class="mail-item"
                :class="{ current: current?.msg_id === m.msg_id }"
              >
                <input
                  type="checkbox"
                  :value="m.msg_id"
                  v-model="selected"
                  :aria-label="'选择消息 ' + m.sender"
                />
                <button
                  class="plain message-link"
                  :aria-current="
                    current?.msg_id === m.msg_id ? 'true' : undefined
                  "
                  @click="openMessage(m)"
                >
                  <span
                    class="sender-icon"
                    :style="{ background: avatar(m.sender) }"
                    >{{ m.sender.slice(0, 1) }}</span
                  >
                  <span class="mail-lines"
                    ><span
                      ><b class="cut">{{ m.sender }}</b
                      ><time>{{ timestamp(m).slice(11) }}</time></span
                    >
                    <span class="cut"
                      >{{ part.before
                      }}<mark v-if="part.match">{{ part.match }}</mark
                      >{{ part.after }}</span
                    ></span
                  >
                </button>
              </article>
            </template>
            <button
              v-if="limit < ordered.length"
              class="plain more-rows"
              @click="limit += pageSize"
            >
              加载更多消息
            </button>
            <div v-if="!visible.length" class="mail-empty">
              没有匹配的消息<button class="plain tool" @click="clearFilters">
                清空筛选
              </button>
            </div>
          </div>
          <div class="mail-hint">
            {{
              chosen.length > 100
                ? "超过 100 条，请减少选择"
                : "仅提取当前列表中勾选的消息，最多 100 条"
            }}
          </div>
        </section>
        <button
          type="button"
          class="plain reader-toggle"
          :aria-label="toggleLabel"
          :title="toggleLabel"
          :aria-expanded="!readerCollapsed"
          aria-controls="message-reader"
          @click="readerCollapsed = !readerCollapsed"
        >
          <Glyph
            :name="readerCollapsed ? 'panelOpen' : 'panelClose'"
            :size="18"
          />
          <span v-if="readerCollapsed">{{ readerLabel }}</span>
        </button>
        <section
          id="message-reader"
          class="mail-reader"
          :aria-label="readerLabel"
        >
          <div class="reader-title">
            <strong>{{ readerLabel }}</strong>
            <template v-if="current && !(draftsOpen && draftCount)">
              <button class="plain" @click="copyBody(current.body)">
                <Glyph name="copy" :size="15" />复制原文
              </button>
              <button class="plain" :disabled="!focus" @click="expanded = true">
                <Glyph name="chat" :size="15" />上下文
              </button>
            </template>
          </div>
          <div class="reader-scroll" ref="thread">
            <div v-if="draftsOpen && draftCount" class="draft-pane">
              <slot />
            </div>
            <template v-else-if="current">
              <div class="original">
                <div class="byline">
                  <span
                    class="sender-icon"
                    :style="{ background: avatar(current.sender) }"
                    >{{ current.sender.slice(0, 1) }}</span
                  >
                  <div>
                    <b>{{ current.sender }}</b>
                    <div>
                      {{ displayTime(current.sent_at) }} ·
                      {{ activeSource?.name }}
                    </div>
                  </div>
                </div>
                <pre>{{ current.body }}</pre>
                <button
                  class="plain tool"
                  @click="toggleMessage(current.msg_id)"
                >
                  <Glyph
                    :name="selected.includes(current.msg_id) ? 'check' : 'plus'"
                    :size="15"
                  />{{
                    selected.includes(current.msg_id)
                      ? "取消选中"
                      : "选中此消息"
                  }}
                </button>
              </div>
              <div class="context-list">
                <strong>前后消息</strong>
                <p v-if="loadingContext">正在加载前后文…</p>
                <p v-else-if="contextFailed">
                  上下文加载失败
                  <button class="plain tool" @click="retryContext++">
                    重试
                  </button>
                </p>
                <p v-else-if="context.length < 2">这条消息暂无前后文。</p>
                <template v-else v-for="m in context" :key="m.msg_id">
                  <div v-if="m.msg_id === focus" class="anchor-mark">
                    当前消息 · {{ timestamp(m).slice(11) }}
                  </div>
                  <div v-else class="neighbor">
                    <div>
                      <b>{{ m.sender }}</b><time>{{
                        dateKey(m) === dateKey(current)
                          ? timestamp(m).slice(11)
                          : displayTime(m.sent_at)
                      }}</time>
                    </div>
                    <pre>{{ m.body }}</pre>
                  </div>
                </template>
              </div>
            </template>
            <div v-else class="mail-empty">请选择一条消息</div>
          </div>
        </section>
      </div>
    </template>
    <div v-else-if="!creating" class="mail-empty">
      <span v-if="busy">正在加载会话…</span
      ><button v-else class="plain tool" @click="run(init)">
        重新加载会话
      </button>
    </div>
    <el-dialog v-model="expanded" title="原消息与前后文" width="560px"
      ><div
        v-for="m in context"
        :key="m.msg_id"
        class="full-context"
        :class="{ highlighted: m.msg_id === focus }"
      >
        <b>{{ m.sender }} · {{ displayTime(m.sent_at) }}</b>
        <pre>{{ m.body }}</pre>
      </div></el-dialog
    >
  </div>
</template>
