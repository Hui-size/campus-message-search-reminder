<script setup lang="ts">
import { sourceLabel } from "../api/inbox";
import {
  computed,
  ref,
  watch,
  nextTick,
  onBeforeUnmount,
  onMounted,
} from "vue";
import { ElMessage } from "element-plus";
import { api, cloudRag, type Model } from "../api";
import { displayTime, type Source } from "../api/inbox";
import Glyph from "../components/Glyph.vue";
type Evidence = Model["Source"];
type Message = Model["Message"];
import type { TaskDraft } from "../domain/tasks";
const props = defineProps<{
  toolTurn?: { id: string; drafts: TaskDraft[] };
  kb: string;
  cid: string;
  groups: Source[];
  messages: Message[];
  chats: Model["Conversation"][];
  draft: string;
  asking: string;
  busy: boolean;
  notice: string;
  unknownScope: boolean;
  failed: boolean;
}>();
const emit = defineEmits<{
  review: [draft: TaskDraft];
  ignore: [key: string];
  conversation: [string];
  remove: [Model["Conversation"]];
  source: [];
  scope: [];
  submit: [];
  retry: [];
}>();
const group = defineModel<string[]>("group", { required: true });
const input = defineModel<string>("input", { required: true });
const hybrid = defineModel<boolean>("hybrid", { required: true });
const sentLabel = (date: string) =>
  day(date) === day(new Date().toISOString())
    ? displayTime(date).slice(11)
    : displayTime(date).slice(5);
const showHistory = ref(true),
  query = ref(""),
  thread = ref<HTMLElement>(),
  editor = ref<HTMLTextAreaElement>();
const choices = computed(() => [
  { id: "", label: "普通附件" },
  ...props.groups.map((s) => ({
    id: s.source_id,
    label: sourceLabel(s, props.groups),
  })),
]);
const selection = ref<string[]>([]);
const picking = ref(false);
const hasChats = computed(() => group.value.some(Boolean));
const sourceName = computed(() => {
  const selected = choices.value.filter((c) => group.value.includes(c.id));
  return selected.length === group.value.length
    ? selected.map((c) => c.label).join("、")
    : "";
});
function applySelection() {
  if (!selection.value.length || props.busy) return;
  picking.value = false;
  if (
    selection.value.length === group.value.length &&
    selection.value.every((id) => group.value.includes(id))
  ) {
    if (props.unknownScope) emit("scope");
    return;
  }
  group.value = [...selection.value];
  emit("source");
}
const menu = ref<{ chat: Model["Conversation"]; left: number; top: number }>();
function openMenu(
  event: MouseEvent | KeyboardEvent,
  chat: Model["Conversation"],
) {
  if (props.busy) return;
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
  menu.value = {
    chat,
    left: Math.max(
      4,
      Math.min(
        event instanceof MouseEvent ? event.clientX : rect.left,
        window.innerWidth - 156,
      ),
    ),
    top: Math.max(
      4,
      Math.min(
        event instanceof MouseEvent ? event.clientY : rect.bottom,
        window.innerHeight - 58,
      ),
    ),
  };
  nextTick(() =>
    document
      .querySelector<HTMLButtonElement>(".qa-delete-menu button")
      ?.focus(),
  );
}
function closeMenu() {
  menu.value = undefined;
}
function requestRemoval() {
  const chat = menu.value?.chat;
  closeMenu();
  if (chat && !props.busy) emit("remove", chat);
}
const conversations = computed(() =>
  props.chats
    .filter((c) =>
      c.title.toLowerCase().includes(query.value.trim().toLowerCase()),
    )
    .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at)),
);
const day = (date: string) => displayTime(date).slice(0, 10);
function heading(date: string) {
  const d = day(date);
  if (d === day(new Date().toISOString())) return "今天";
  if (d === day(new Date(Date.now() - 86400000).toISOString())) return "昨天";
  return d;
}
const samples = computed(() =>
  hasChats.value
    ? [
        "项目报告什么时候提交？",
        "答辩地点有变化吗？",
        "总结群聊，列出任务并整理成待办",
      ]
    : [
        "课程设计的提交要求是什么？",
        "项目报告需要包含哪些内容？",
        "请归纳资料中的关键时间节点。",
      ],
);
function fill(text: string) {
  input.value = text;
  editor.value?.focus();
}
function send() {
  if (!props.busy && !props.failed && sourceName.value && input.value.trim())
    emit("submit");
}
function keydown(e: KeyboardEvent) {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault();
    send();
  }
}
async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success("已复制回答");
  } catch {
    ElMessage.warning("无法访问剪贴板，请选中回答复制");
  }
}
const collapsed = ref(new Set<string>());
function toggle(id: string) {
  if (collapsed.value.has(id)) collapsed.value.delete(id);
  else collapsed.value.add(id);
}
const active = ref<Evidence>(),
  context = ref<Model["ChatContext"]>(),
  loading = ref(false),
  sourceError = ref(false);
let request: AbortController | undefined;
function close() {
  request?.abort();
  request = undefined;
  active.value = undefined;
  context.value = undefined;
  loading.value = sourceError.value = false;
}
function escape(e: KeyboardEvent) {
  if (e.key === "Escape") {
    if (menu.value) closeMenu();
    else if (picking.value) picking.value = false;
    else if (active.value) close();
  }
}
async function locate(s: Evidence) {
  close();
  if (s.type === "web") return;
  active.value = s;
  if (s.type !== "chat") return;
  const controller = new AbortController();
  request = controller;
  loading.value = true;
  const params = new URLSearchParams({
    kb_id: props.kb,
    source_id: s.source_id,
    radius: "2",
  });
  try {
    const response = await api<Model["ChatContext"]>(
      "/chat-messages/" + s.msg_id + "/context?" + params,
      "GET",
      undefined,
      { signal: controller.signal },
    );
    if (controller.signal.aborted) return;
    if (
      response.focus_id !== s.msg_id ||
      !response.messages.some((m) => m.msg_id === s.msg_id) ||
      response.messages.some(
        (m) => m.source_id !== s.source_id || m.kb_id !== props.kb,
      )
    ) {
      sourceError.value = true;
      return;
    }
    context.value = response;
    await nextTick();
    if (!controller.signal.aborted)
      document
        .querySelector(".qa-context .focus")
        ?.scrollIntoView({ block: "nearest" });
  } catch {
    if (!controller.signal.aborted) sourceError.value = true;
  } finally {
    if (request === controller) loading.value = false;
  }
}
function parts(m: Message) {
  if (!m.sources.length) return [{ text: m.content, ref: undefined }];
  return m.content.split(/(\[\d+\])/g).map((text) => ({
    text,
    ref: /^\[\d+\]$/.test(text)
      ? m.sources.find(
          (s) => s.ref === Number(text.slice(1, -1)) && s.type !== "web",
        )
      : undefined,
  }));
}
const pinned = ref(true);
function resizeEditor() {
  const area = editor.value;
  if (!area) return;
  area.style.height = "auto";
  area.style.height = Math.min(area.scrollHeight, 138) + "px";
}
watch(input, resizeEditor, { flush: "post" });
watch(
  () => props.busy,
  (busy, old) => {
    if (
      !busy &&
      old &&
      !props.failed &&
      document.activeElement === document.body
    )
      editor.value?.focus();
  },
  { flush: "post" },
);
function trackScroll() {
  const el = thread.value;
  if (el) pinned.value = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
}
function bottom() {
  const el = thread.value;
  if (el) el.scrollTop = el.scrollHeight;
}
watch(
  () => props.cid,
  (cid) => {
    if (!cid) query.value = "";
    close();
    collapsed.value.clear();
    pinned.value = true;
  },
);
watch(
  () => props.messages,
  () => {
    close();
    if (pinned.value) bottom();
  },
  { flush: "post" },
);
watch(
  () => props.asking,
  (q) => {
    if (q) {
      query.value = "";
      close();
      pinned.value = true;
      bottom();
    }
  },
  { flush: "post" },
);
watch(
  () => props.draft,
  () => {
    if (pinned.value) bottom();
  },
  { flush: "post" },
);
onMounted(() => {
  document.addEventListener("keydown", escape);
  resizeEditor();
  bottom();
});
onBeforeUnmount(() => {
  close();
  document.removeEventListener("keydown", escape);
});
</script>
<template>
  <div class="qa">
    <div class="qa-bar">
      <span>检索范围</span>
      <el-popover
        v-model:visible="picking"
        trigger="click"
        placement="bottom-start"
        :width="300"
        @show="selection = [...group]"
      >
        <template #reference>
          <button
            class="plain qa-picker"
            aria-label="检索来源"
            :title="sourceName"
            :disabled="busy"
            :aria-expanded="picking"
          >
            <Glyph :name="hasChats ? 'chat' : 'folder'" :size="17" />
            <b class="cut">{{
              !sourceName
                ? "来源不可用"
                : group.length > 1
                  ? "已选 " + group.length + " 个来源"
                  : sourceName
            }}</b>
            <Glyph name="down" :size="14" />
          </button>
        </template>
        <div class="qa-choices">
          <header>
            检索范围 · 可多选
            <button class="plain" @click="selection = choices.map((c) => c.id)">
              全选
            </button>
          </header>
          <div class="qa-options">
            <div v-for="choice in choices" :key="choice.id">
              <label
                ><input
                  type="checkbox"
                  v-model="selection"
                  :value="choice.id"
                />
                <span class="cut" :title="choice.label">{{
                  choice.label
                }}</span>
              </label>
              <button class="plain" @click="selection = [choice.id]">
                仅选
              </button>
            </div>
          </div>
          <footer>
            <small>{{
              selection.length
                ? "已选 " + selection.length + " 项"
                : "至少选择一项"
            }}</small>
            <el-button size="small" @click="picking = false">取消</el-button>
            <el-button
              size="small"
              type="primary"
              :disabled="busy || !selection.length"
              @click="applySelection"
              >确定</el-button
            >
          </footer>
        </div>
      </el-popover>
      <label v-if="!hasChats && !cloudRag" class="qa-hybrid"
        ><input
          type="checkbox"
          v-model="hybrid"
          :disabled="busy"
          @change="emit('scope')"
        />联合网络检索（示例来源）</label
      >
      <button
        class="plain qa-history-toggle"
        :aria-pressed="showHistory && !active"
        @click="
          if (active) {
            close();
            showHistory = true;
          } else showHistory = !showHistory;
        "
      >
        <Glyph name="history" :size="17" />历史会话
      </button>
    </div>
    <div v-if="unknownScope" class="qa-hint">
      请核对上方检索范围，确认后可在这段对话中继续提问。
    </div>
    <div class="qa-layout">
      <section class="qa-main">
        <div class="qa-scroll" ref="thread" @scroll="trackScroll">
          <div
            class="qa-empty"
            v-if="
              !messages.length &&
              !asking &&
              !busy &&
              !failed &&
              !notice &&
              !draft
            "
          >
            <span class="qa-logo"><Glyph name="logo" :size="28" /></span>
            <h2>想了解什么？</h2>
            <p>
              {{
                group.length > 1
                  ? "在所选来源中检索。查聊天记录时，可以直接在问题里写日期和姓名。"
                  : hasChats
                    ? "直接在问题里写日期或姓名，点击引用可核对原消息。"
                    : "从当前知识库的附件中查找答案，也可以切换到聊天记录。"
              }}
            </p>
            <button
              v-for="q in samples"
              :key="q"
              class="plain"
              @click="fill(q)"
            >
              {{ q }}<Glyph name="arrow" :size="15" />
            </button>
          </div>
          <div v-else class="qa-log">
            <div v-if="failed" class="qa-hint">
              会话加载失败
              <button
                class="plain tool"
                @click="emit('retry')"
                :disabled="busy"
              >
                重新加载
              </button>
            </div>
            <div v-if="busy && !messages.length && !asking" class="qa-loading">
              正在加载会话…
            </div>
            <article
              v-for="m in messages"
              :key="m.message_id"
              class="qa-message"
              :class="m.role"
            >
              <span class="qa-avatar"
                ><Glyph
                  :name="m.role === 'user' ? 'person' : 'logo'"
                  :size="18"
              /></span>
              <div class="qa-text">
                <div class="qa-byline">
                  <b>{{ m.role === "user" ? "你" : "知识助手" }}</b><time
                    :title="displayTime(m.created_at)"
                    >{{ sentLabel(m.created_at) }}</time
                  >
                  <button
                    v-if="m.role === 'assistant'"
                    class="plain"
                    @click="copy(m.content)"
                    aria-label="复制回答"
                    title="复制回答"
                  >
                    <Glyph name="copy" :size="15" />
                  </button>
                </div>
                <div class="qa-body">
                  <template v-for="(part, i) in parts(m)" :key="i"
                    ><button
                      v-if="part.ref"
                      class="plain ref-num"
                      :aria-label="'查看引用 ' + part.ref.ref"
                      @click="locate(part.ref)"
                    >
                      {{ part.ref.ref }}</button
                    ><template v-else>{{ part.text }}</template></template
                  >
                </div>
                <div v-if="m.sources.length" class="qa-evidence">
                  <button
                    class="plain qa-ref-title"
                    :aria-expanded="!collapsed.has(m.message_id)"
                    @click="toggle(m.message_id)"
                  >
                    引用来源 · {{ m.sources.length
                    }}<Glyph name="down" :size="14" />
                  </button>
                  <div v-show="!collapsed.has(m.message_id)">
                    <template v-for="s in m.sources" :key="s.ref">
                      <a
                        v-if="s.type === 'web' && /^https?:\/\//.test(s.url)"
                        :href="s.url"
                        target="_blank"
                        rel="noopener noreferrer"
                        class="plain evidence-row"
                        ><span class="ref-num">{{ s.ref }}</span
                        ><span class="cut">网络 · {{ s.title }}</span
                        ><Glyph name="arrow" :size="14"
                      /></a>
                      <button
                        v-else-if="s.type !== 'web'"
                        class="plain evidence-row"
                        :class="{
                          citation: s.type === 'chat',
                          picked: active === s,
                        }"
                        :title="s.excerpt"
                        @click="locate(s)"
                      >
                        <span class="ref-num">{{ s.ref }}</span><Glyph
                          :name="s.type === 'chat' ? 'chat' : 'file'"
                          :size="15"
                        />
                        <template v-if="s.type === 'chat'"
                          ><span class="cut"
                            >{{ s.sender }} · {{ s.source }}</span
                          ><time>{{ displayTime(s.sent_at).slice(5) }}</time
                          ><span>查看原消息</span></template
                        >
                        <template v-else
                          ><span class="cut"
                            >本地 · {{ s.source
                            }}{{
                              s.page ? " · 第 " + s.page + " 页" : ""
                            }}</span
                          ><span>查看摘录</span></template
                        >
                        <Glyph name="arrow" :size="14" /></button
                    ></template>
                  </div>
                </div>
                <p v-for="w in m.warnings" :key="w" class="qa-warning">
                  {{
                    w === "SOURCE_DELETED" ? "引用来源已删除，请重新检索。" : w
                  }}
                </p>
                <template v-if="toolTurn?.id === m.message_id">
                  <div
                    v-for="item in toolTurn.drafts"
                    :key="item.key"
                    class="tool-review"
                  >
                    <Glyph name="check" :size="15" /><span class="cut">{{
                      item.suggestion.title
                    }}</span>
                    <button :disabled="busy" @click="emit('review', item)">
                      核对待办</button
                    ><button :disabled="busy" @click="emit('ignore', item.key)">
                      忽略
                    </button>
                  </div></template
                >
              </div>
            </article>
            <template v-if="asking">
              <article class="qa-message user">
                <span class="qa-avatar"><Glyph name="person" /></span>
                <div class="qa-text">
                  <b>你</b>
                  <div class="qa-body">{{ asking }}</div>
                </div>
              </article>
              <article class="qa-message assistant">
                <span class="qa-avatar"><Glyph name="logo" /></span>
                <div class="qa-text">
                  <b>知识助手</b>
                  <div class="qa-body">{{ draft || "正在检索…" }}</div>
                </div>
              </article>
            </template>
            <template v-if="draft && !asking && failed"
              ><b>暂存的回答片段</b>
              <div class="qa-body">{{ draft }}</div></template
            >
            <p class="qa-warning" v-if="notice" role="status">{{ notice }}</p>
          </div>
        </div>
        <div class="qa-compose">
          <div class="qa-editor">
            <textarea
              ref="editor"
              v-model="input"
              placeholder="输入问题"
              aria-label="输入问题"
              maxlength="4000"
              rows="1"
              :disabled="busy"
              @keydown="keydown"
            ></textarea>
            <div>
              <button
                v-if="!pinned"
                class="plain qa-bottom"
                title="跳至最新"
                @click="bottom"
              >
                <Glyph name="down" :size="15" />最新消息</button
              ><span v-else>Enter 发送 · Shift + Enter 换行</span
              ><span v-if="input.length > 3500">{{ input.length }} / 4000</span>
              <button
                class="primary-action"
                :disabled="busy || failed || !input.trim() || !sourceName"
                @click="send"
              >
                <Glyph name="send" :size="16" />{{
                  asking ? "生成中…" : "提问"
                }}
              </button>
            </div>
          </div>
        </div>
      </section>
      <aside v-if="active && active.type !== 'web'" class="qa-rail qa-proof">
        <div class="qa-rail-title">
          <strong>{{
            active.type === "chat" ? "引用原文与上下文" : "资料摘录"
          }}</strong><button
            class="plain more"
            aria-label="关闭引用"
            @click="close"
          >
            <Glyph name="close" />
          </button>
        </div>
        <div class="qa-context">
          <div class="qa-origin">
            <Glyph
              :name="active.type === 'chat' ? 'chat' : 'file'"
              :size="16"
            />{{ active.source }}
          </div>
          <template v-if="active.type === 'chat'">
            <p>高亮为引用原文，前后消息可能在筛选范围之外。</p>
            <div v-if="loading">正在读取原消息…</div>
            <div v-else-if="sourceError">
              暂时无法读取原消息。<button
                class="plain tool"
                @click="locate(active)"
              >
                重试
              </button>
            </div>
            <div
              v-for="row in context?.messages"
              :key="row.msg_id"
              class="qa-context-line"
              :class="{ focus: row.msg_id === context?.focus_id }"
            >
              <b>{{ row.sender }}</b><time>{{ displayTime(row.sent_at) }}</time>
              <pre>{{ row.body }}</pre>
            </div>
            <template v-if="sourceError"
              ><b>回答中的摘录</b>
              <pre>{{ active.excerpt }}</pre>
            </template>
          </template>
          <template v-else
            ><p v-if="active.page">第 {{ active.page }} 页</p>
            <pre>{{ active.excerpt }}</pre>
          </template>
        </div>
      </aside>
      <aside v-else-if="showHistory" class="qa-rail qa-history">
        <div class="qa-rail-title">
          <strong>历史会话</strong><span>{{ chats.length }}</span
          ><button
            class="plain more"
            aria-label="收起历史"
            @click="showHistory = false"
          >
            <Glyph name="close" :size="16" />
          </button>
        </div>
        <div class="qa-find">
          <Glyph name="search" :size="15" /><input
            v-model="query"
            placeholder="搜索会话标题"
          /><button
            class="plain"
            v-if="query"
            aria-label="清空搜索"
            @click="query = ''"
          >
            <Glyph name="close" :size="14" />
          </button>
        </div>
        <div class="qa-history-list">
          <template v-for="(c, i) in conversations" :key="c.conversation_id">
            <div
              class="qa-day"
              v-if="
                !i || day(c.updated_at) !== day(conversations[i - 1].updated_at)
              "
            >
              {{ heading(c.updated_at) }}
            </div>
            <button
              class="plain qa-entry"
              :title="c.title + ' · 右键删除会话'"
              @contextmenu.prevent="openMenu($event, c)"
              @keydown.shift.f10.prevent="openMenu($event, c)"
              :disabled="busy"
              :aria-current="c.conversation_id === cid ? 'true' : undefined"
              @click="emit('conversation', c.conversation_id)"
            >
              <Glyph name="chat" :size="16" /><span class="cut">{{
                c.title
              }}</span
              ><time>{{ displayTime(c.updated_at).slice(11) }}</time>
            </button>
          </template>
          <p v-if="!conversations.length">
            {{ query ? "未找到匹配的会话" : "暂无历史会话" }}
          </p>
        </div>
      </aside>
    </div>
    <Teleport to="body">
      <div
        v-if="menu"
        class="qa-menu-mask"
        @click="closeMenu"
        @contextmenu.prevent="closeMenu"
      >
        <div
          role="menu"
          class="qa-delete-menu"
          :style="{ left: menu.left + 'px', top: menu.top + 'px' }"
        >
          <button class="plain" role="menuitem" @click.stop="requestRemoval">
            删除会话
          </button>
        </div>
      </div>
    </Teleport>
  </div>
</template>
<style>
.workbody.qaspace:not(.taskspace) {
  padding: 0;
  display: flex;
  flex-direction: column;
}
.qaspace > .inbox > .panel {
  border-radius: 0;
  margin: 0;
  padding: 6px 20px;
  font-size: 13px;
  border-bottom: 1px solid var(--line);
}
.qa {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 385px;
  font-size: 14px;
}
.qa-bar,
.qa-picker,
.qa-hybrid,
.qa-byline,
.qa-editor > div,
.qa-rail-title,
.qa-find,
.qa-origin {
  display: flex;
  align-items: center;
  gap: 9px;
}
.qa-bar {
  min-height: 54px;
  border-bottom: 1px solid var(--line);
  padding: 0 var(--gutter);
  color: var(--muted);
  gap: 13px;
}
.qa-bar > span {
  font-size: 13px;
  white-space: nowrap;
}
.qa-picker {
  position: relative;
  min-width: 125px;
  max-width: 34%;
  color: var(--ink);
  gap: 8px;
  border: 1px solid var(--line);
  height: 32px;
  padding: 0 10px;
  border-radius: var(--radius);
}
.qa-picker b {
  font-weight: 500;
}
.qa-picker svg:last-of-type {
  margin-left: auto;
}
.qa-choices header,
.qa-choices footer,
.qa-options > div,
.qa-options label {
  display: flex;
  align-items: center;
  gap: 8px;
}
.qa-choices header,
.qa-choices footer {
  justify-content: space-between;
  padding: 4px;
  color: var(--muted);
}
.qa-choices small {
  margin-right: auto;
  font-size: 13px;
}
.qa-choices .plain {
  font-size: 13px;
  padding: 3px 6px;
}
.qa-options {
  max-height: min(320px, 48vh);
  overflow: auto;
  margin: 6px 0 10px;
  padding: 6px 0;
  border-block: 1px solid var(--line);
}
.qa-options label {
  flex: 1;
  min-width: 0;
  cursor: pointer;
  height: 36px;
}
.qa-options input {
  accent-color: var(--dark);
}
.qa-options > div:hover {
  background: var(--soft);
}
.qa-menu-mask {
  position: fixed;
  inset: 0;
  z-index: 3000;
}
.qa-delete-menu {
  position: absolute;
  width: 148px;
  padding: 5px;
  background: white;
  border: 1px solid var(--line);
  border-radius: 8px;
  box-shadow: 0 5px 20px #2022311c;
}
.qa-delete-menu button {
  width: 100%;
  padding: 8px;
  color: #bc3535;
}
.qa-picker:hover,
.qa-picker:focus-within {
  background: var(--soft);
  border-color: #c7c7d2;
}
.qa-history-toggle {
  height: 32px;
  padding: 0 7px;
  min-width: 0;
}
.qa-history-toggle {
  margin-left: auto;
  flex: none;
}
.qa-history-toggle[aria-pressed="true"] {
  color: var(--ink);
  background: var(--soft);
}
.qa-hybrid {
  margin: 0;
  font-size: 13px;
  gap: 6px;
}
.qa-hybrid input {
  accent-color: var(--dark);
}
.qa-hint {
  width: 100%;
  margin: 0;
  font-size: 12px;
  color: var(--muted);
}
.qa-hint {
  padding: 6px 18px;
  background: #fff8ed;
  color: #805621;
}
.qa-layout,
.qa-main,
.qa-rail {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1;
}
.qa-main,
.qa-rail {
  flex-direction: column;
}
.qa-scroll,
.qa-history-list,
.qa-context {
  flex: 1;
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
}
.qa-log,
.qa-compose {
  width: 100%;
  max-width: 860px;
  margin: auto;
  padding: 0 32px;
}
.qa-message {
  display: flex;
  gap: 13px;
  margin: 0;
  border: 0;
  padding: 24px 0 0;
}
.qa-message + .assistant {
  padding-top: 23px;
}
.qa-message.assistant {
  padding-bottom: 23px;
  border-bottom: 1px solid var(--line);
}
.qa-avatar,
.qa-logo {
  display: grid;
  place-items: center;
  flex: none;
  width: 29px;
  height: 29px;
  background: var(--dark);
  color: white;
  border-radius: 7px;
}
.user .qa-avatar {
  border-radius: 50%;
  color: #515160;
  background: #ececf1;
}
.qa-text {
  flex: 1;
  min-width: 0;
}
.qa-byline {
  height: 28px;
  color: var(--dark);
}
.qa time {
  font-size: 12px;
  color: var(--quiet);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.qa-byline button {
  margin-left: auto;
  color: var(--muted);
  padding: 5px;
}
.qa-body {
  margin-top: 5px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: 15px;
  line-height: 1.9;
}
.qa-evidence {
  margin-top: 11px;
  font-size: 13px;
}
.qa-ref-title {
  color: var(--muted);
  height: 26px;
  margin-bottom: 5px;
}
.qa-ref-title[aria-expanded="false"] svg {
  transform: rotate(-90deg);
}
.qa .ref-num {
  display: inline-flex;
  justify-content: center;
  align-items: center;
  min-width: 19px;
  height: 19px;
  border-radius: 4px;
  padding: 0 4px;
  background: #ececf6;
  color: #5e6099;
  font-size: 12px;
  font-weight: 600;
  vertical-align: 1px;
}
.qa-body .ref-num {
  margin: 0 5px 0 1px;
}
.qa .evidence-row {
  width: 100%;
  height: 36px;
  text-decoration: none;
  justify-content: start;
  gap: 8px;
  font-size: 13px;
  color: var(--muted);
  font-weight: 400;
  padding: 0 8px;
  background: var(--soft);
  margin-top: 4px;
}
.evidence-row .cut {
  margin-right: auto;
  color: var(--ink);
}
.qa .evidence-row.picked {
  background: #efeff9;
}
.qa-warning {
  font-size: 13px;
  color: #965f22;
}
.qa-compose {
  padding-block: 12px 20px;
  position: relative;
}
.qa-editor {
  padding: 12px 14px 10px;
  border: 1px solid #ceced6;
  border-radius: 9px;
}
.qa-editor:focus-within {
  border-color: var(--accent);
}
.qa-editor textarea {
  min-height: 43px;
  resize: none;
  border: none;
  outline: none;
  width: 100%;
  font-size: 15px;
  padding: 0;
  line-height: 1.65;
  background: transparent;
}
.qa-editor > div {
  color: var(--quiet);
  font-size: 12px;
  margin-top: 5px;
}
.qa-editor .primary-action {
  margin-left: auto;
  font-size: 14px;
  height: 31px;
}
.qa-compose .qa-bottom {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
}
.qa-rail {
  flex: 0 0 clamp(248px, 21vw, 305px);
  border-left: 1px solid var(--line);
  background: #fcfcfd;
}
.qa-rail-title {
  padding: 0 18px;
  height: 52px;
}
.qa-rail-title span {
  color: var(--quiet);
  font-size: 13px;
}
.qa-rail-title button {
  margin-left: auto;
  color: var(--muted);
}
.qa-find {
  background: white;
  border: 1px solid var(--line);
  margin: 0 16px 10px;
  height: 33px;
  border-radius: 6px;
  padding: 0 9px;
  color: var(--muted);
}
.qa-find:focus-within {
  border-color: var(--accent);
}
.qa-find input {
  background: none;
  border: none;
  outline: none;
  min-width: 0;
  flex: 1;
  font-size: 13px;
}
.qa-history-list {
  padding: 0 10px 14px;
}
.qa-history-list p,
.qa-day {
  font-size: 12px;
  color: var(--muted);
  margin: 11px 9px 5px;
}
.qa .qa-entry {
  width: 100%;
  justify-content: start;
  gap: 9px;
  padding: 0 9px;
  height: 40px;
  font-size: 14px;
}
.qa-entry svg {
  color: var(--muted);
}
.qa-entry time {
  margin-left: auto;
}
.qa-entry[aria-current] {
  background: #ededef;
  font-weight: 600;
}
.qa-entry[aria-current] time {
  font-weight: 400;
}
.qa-proof {
  flex-basis: clamp(300px, 28vw, 400px);
}
.qa-proof .qa-rail-title {
  border-bottom: 1px solid var(--line);
}
.qa-context {
  padding: 16px;
  overflow-wrap: anywhere;
}
.qa-origin {
  font-weight: 600;
}
.qa-context p {
  font-size: 13px;
  margin: 7px 0 20px;
}
.qa-context-line {
  border-left: 2px solid var(--line);
  padding: 10px 12px;
}
.qa-context-line time {
  margin-left: 10px;
}
.qa-context-line.focus {
  border-color: var(--accent);
  background: #efeff8;
}
.qa-context pre {
  margin: 5px 0 0;
  color: var(--ink);
  font-size: 14px;
}
.qa-empty {
  max-width: 490px;
  margin: clamp(30px, 12vh, 150px) auto 20px;
  padding: 0 28px;
}
.qa-logo {
  width: 44px;
  height: 44px;
  border-radius: 10px;
}
.qa-empty h2 {
  font-size: 23px;
  margin: 17px 0 6px;
}
.qa-empty p {
  margin: 0 0 20px;
}
.qa-empty .plain {
  width: 100%;
  justify-content: space-between;
  border-top: 1px solid var(--line);
  border-radius: 0;
  padding: 12px 0;
}
.qa-empty svg:not(.qa-logo svg) {
  color: var(--quiet);
}
.qa-loading {
  padding-top: 25px;
  color: var(--muted);
}
@media (max-width: 1170px) {
  .qa-log,
  .qa-compose {
    padding-inline: 18px;
  }
  .qa-message {
    gap: 10px;
    padding-top: 16px;
  }
  .qa-message + .assistant {
    padding: 16px 0;
  }
  .qa-body {
    font-size: 14px;
  }
  .qa-rail {
    flex-basis: 235px;
  }
  .qa-proof {
    flex-basis: 287px;
  }
  .qa-editor textarea {
    min-height: 32px;
  }
  .qa-compose {
    padding-block: 8px 12px;
  }
  .qa .evidence-row {
    gap: 5px;
  }
}

.qa-message:last-child {
  border-bottom: none;
}
.qa-body {
  word-break: break-word;
}
.qa-evidence .evidence-row {
  border: 1px solid transparent;
}
.qa-evidence .evidence-row.picked {
  border-color: #d6d6ef;
}
.qa-evidence .evidence-row:hover {
  color: var(--ink);
  background: #eeeef3;
}
.qa-history-list .qa-entry[aria-current] {
  background: #ebebef;
}
.qa-context-line pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.qa-editor textarea:disabled {
  color: var(--muted);
}
@media (max-height: 710px) {
  .qa-editor {
    display: flex;
    align-items: flex-end;
    gap: 8px;
    padding: 9px 11px;
  }
  .qa-editor textarea {
    min-height: 29px;
    max-height: 84px;
  }
  .qa-editor > div {
    margin: 0;
  }
  .qa-editor > div > span {
    display: none;
  }
  .qa-message {
    padding-top: 12px;
  }
  .qa-message + .assistant {
    padding: 12px 0 8px;
  }
  .qa-body {
    line-height: 1.75;
    margin-top: 2px;
  }
  .qa-evidence {
    margin-top: 6px;
  }
  .qa .evidence-row {
    height: 30px;
    margin-top: 3px;
  }
  .qa-ref-title {
    height: 20px;
    margin: 0 0 2px;
  }
  .qa-empty {
    margin-top: 36px;
  }
}
</style>

<style scoped>
.tool-review {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  border-top: 1px solid #e6e6e9;
  font-size: 13px;
}
.tool-review span {
  flex: 1;
}
.tool-review button {
  color: #505159;
  border: 1px solid #dedee3;
  border-radius: 5px;
  background: white;
  padding: 4px 9px;
  cursor: pointer;
}
.tool-review button:hover {
  background: #f1f1f4;
}
</style>
