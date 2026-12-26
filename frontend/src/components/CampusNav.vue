<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount } from "vue";
import { api, type Model, notify } from "../api";
import {
  displayTime,
  sourceLabel,
  type Reminder,
  type Source,
} from "../api/inbox";
import { useSession } from "../stores/session";
import Glyph from "./Glyph.vue";
import { ClickOutside as vClickOutside } from "element-plus";
const props = defineProps<{
  pages: Record<string, string>;
  tab: string;
  busy: boolean;
  libraries: Model["KB"][];
  reminders: Reminder[];
  groups: Source[];
  reports: Model["Report"][];
  messageCount: number;
}>();
const emit = defineEmits<{
  navigate: [string];
  select: [string];
  create: [];
  remove: [string];
  task: [Reminder];
  source: [string];
  report: [string];
}>();
const icons = {
  消息中心: "mail",
  待办: "tasks",
  资料: "folder",
  问答: "chat",
  报告: "report",
} as const;
const session = useSession(),
  name = ref(""),
  search = ref(false),
  query = ref("");
const accountOpen = ref(false);
const accountTrigger = ref<HTMLButtonElement>();
function closeAccount() {
  accountOpen.value = false;
}
function escapeAccount() {
  if (!accountOpen.value) return;
  closeAccount();
  accountTrigger.value?.focus();
}
function leaveAccount(event: FocusEvent) {
  const account = event.currentTarget as HTMLElement;
  if (!account.contains(event.relatedTarget as Node | null)) closeAccount();
}
const pending = computed(
  () => props.reminders.filter((t) => t.status === "pending").length,
);
const results = computed(() => {
  const term = query.value.trim().toLowerCase();
  const matches = (s: string) => s.toLowerCase().includes(term);
  return [
    ...Object.entries(props.pages)
      .filter(([, label]) => session.kb && matches(label))
      .map(([id, label]) => ({
        label,
        type: "页面",
        go: () => emit("navigate", id),
      })),
    ...props.libraries
      .filter((k) => matches(k.name))
      .map((k) => ({
        label: k.name,
        type: "知识库",
        go: () => emit("select", k.kb_id),
      })),
    ...props.reminders
      .filter((t) => matches(t.title))
      .map((t) => ({
        label: t.title,
        type: "待办",
        go: () => emit("task", t),
      })),
    ...props.groups
      .filter((g) => g.kb_id === session.kb && matches(g.name))
      .map((g) => ({
        label: sourceLabel(g, props.groups),
        type: g.kind === "group" ? "群聊" : "私聊",
        go: () => emit("source", g.source_id),
      })),
    ...props.reports
      .filter((r) => r.kb_id === session.kb && matches(r.topic))
      .map((r) => ({
        label: r.topic,
        type: "报告 · " + displayTime(r.created_at),
        go: () => emit("report", r.report_id),
      })),
  ];
});
function openResult(index: number, event?: KeyboardEvent) {
  if (event?.isComposing || !search.value) return;
  const result = results.value[index];
  if (!result) return;
  search.value = false;
  result.go();
}
function start() {
  if (props.busy) return;
  closeAccount();
  query.value = "";
  search.value = true;
}
function shortcut(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if (!document.querySelector('.el-overlay:not([style*="display: none"])'))
      start();
  }
}
onMounted(() => {
  document.addEventListener("keydown", shortcut);
  api<Model["User"]>("/auth/me")
    .then((u) => (name.value = u.username))
    .catch(notify);
});
onBeforeUnmount(() => document.removeEventListener("keydown", shortcut));
</script>
<template>
  <aside class="campus-nav">
    <el-dropdown trigger="click" placement="bottom-start">
      <button class="plain brand">
        <span class="logo"><Glyph name="logo" :size="26" /></span
        ><span><b>Campus</b><small>校园工作空间</small></span
        ><Glyph name="down" :size="14" />
      </button>
      <template #dropdown
        ><el-dropdown-menu
          ><el-dropdown-item :disabled="busy" @click="emit('create')"
            >新建知识库</el-dropdown-item
          ><el-dropdown-item
            :disabled="busy || !session.kb"
            @click="emit('remove', session.kb)"
            >删除当前知识库</el-dropdown-item
          ></el-dropdown-menu
        ></template
      >
    </el-dropdown>
    <button class="plain search-trigger" :disabled="busy" @click="start">
      <Glyph name="search" :size="16" />搜索<kbd>Ctrl K</kbd>
    </button>
    <nav>
      <button
        v-for="(icon, key) in icons"
        :key="key"
        class="plain nav-link"
        :disabled="busy || !session.kb"
        :aria-current="session.kb && tab === key ? 'page' : undefined"
        @click="emit('navigate', key)"
      >
        <Glyph :name="icon" :size="20" /><span>{{ pages[key] }}</span
        ><span
          class="count"
          v-if="key === '消息中心' && messageCount"
          title="当前会话消息数"
          >{{ messageCount }}</span
        ><span
          class="count"
          v-if="key === '待办' && pending"
          title="未完成待办"
          >{{ pending }}</span
        >
      </button>
    </nav>
    <div class="library-label">
      知识库<button
        class="plain"
        aria-label="创建知识库"
        :disabled="busy"
        @click="emit('create')"
      >
        <Glyph name="plus" :size="16" />
      </button>
    </div>
    <div class="libraries">
      <div class="library-row" v-for="k in libraries" :key="k.kb_id">
        <button
          class="plain"
          :class="{ chosen: k.kb_id === session.kb }"
          :disabled="busy"
          @click="emit('select', k.kb_id)"
        >
          <i /><span class="cut" :title="k.name">{{ k.name }}</span>
        </button>
        <button
          class="plain delete-library"
          :aria-label="'删除知识库「' + k.name + '」'"
          title="删除知识库"
          :disabled="busy"
          @click="emit('remove', k.kb_id)"
        >
          <Glyph name="trash" :size="16" />
        </button>
      </div>
      <button class="plain add-lib" :disabled="busy" @click="emit('create')">
        ＋ 新建知识库
      </button>
    </div>
    <slot name="consent" />
    <div
      class="account"
      v-click-outside="closeAccount"
      @keydown.esc="escapeAccount"
      @focusout="leaveAccount"
    >
      <button
        ref="accountTrigger"
        type="button"
        class="plain account-trigger"
        aria-label="个人账户"
        aria-controls="account-options"
        :aria-expanded="accountOpen"
        @click="accountOpen = !accountOpen"
      >
        <span class="avatar" aria-hidden="true">{{
          name.slice(0, 1).toUpperCase() || "我"
        }}</span>
        个人账户
        <span class="account-more"><Glyph name="more" /></span>
      </button>
      <div v-show="accountOpen" id="account-options" class="account-options">
        <div class="account-identity">
          <span>当前账户</span>
          <strong class="cut" :title="name">{{ name || "个人账户" }}</strong>
        </div>
        <button
          type="button"
          class="plain sign-out"
          @click="
            session.setToken('');
            $router.replace('/login');
          "
        >
          <Glyph name="logout" :size="16" />退出登录
        </button>
      </div>
    </div>
    <el-dialog
      v-model="search"
      title="搜索工作空间"
      width="490px"
      append-to-body
      @opened="($refs.field as HTMLInputElement)?.focus()"
    >
      <input
        ref="field"
        class="query"
        v-model="query"
        placeholder="搜索页面、知识库、当前库待办、会话和报告"
        @keydown.enter.stop.prevent="openResult(0, $event)"
      />
      <div class="search-results">
        <button
          v-for="(r, i) in results"
          :key="i"
          class="plain"
          @click="openResult(i)"
        >
          <span class="cut" :title="r.label">{{ r.label }}</span><span>{{
            r.type
          }}</span>
        </button>
        <p v-if="!results.length">没有匹配的结果</p>
      </div></el-dialog
    >
  </aside>
</template>
