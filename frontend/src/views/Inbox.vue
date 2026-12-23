<script setup lang="ts">
import {
  computed,
  ref,
  onMounted,
  onBeforeUnmount,
  watch,
} from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { ApiError, api, notify, type Model } from "../api";
import {
  displayTime,
  type ChatRow,
  type Reminder,
  type Suggestion,
} from "../api/inbox";
import { isAbortError } from "../api/polling";
import {
  createTaskDraft,
  diffReminder,
  formForExisting,
  patchFromDiff,
  reminderForm,
  suggestionForm,
  taskWarnings,
  validateTaskForm,
  type FieldDiff,
  type TaskDraft,
  type TaskForm,
  type TaskFields,
} from "../domain/tasks";
import MessageCenter from "./MessageCenter.vue";

const props = defineProps<{ kb: string; tab: string }>();
const emit = defineEmits<{ changed: []; tasks: [] }>();

type ReminderFilter = "all" | "today" | "near" | "overdue" | "completed";
interface Conflict {
  kind: "version" | "request";
  message: string;
  latest?: Reminder;
}

const items = ref<Reminder[]>([]),
  busy = ref(false),
  open = ref(false),
  filter = ref<ReminderFilter>("all"),
  now = ref(Date.now());
const queue = ref<TaskDraft[]>([]),
  queueScope = ref(""),
  messageScope = ref(""),
  activeSource = ref(""),
  activeKey = ref(""),
  baseSnapshot = ref<Reminder>(),
  form = ref<TaskForm>(blankForm()),
  conflict = ref<Conflict>();

const labels = { pending: "待完成", completed: "已完成", cancelled: "已取消" };
const filterOptions: { value: ReminderFilter; label: string }[] = [
  { value: "all", label: "全部" },
  { value: "today", label: "今日" },
  { value: "near", label: "临近（24 小时）" },
  { value: "overdue", label: "逾期" },
  { value: "completed", label: "已完成" },
];
const due = computed(() =>
  items.value.filter(
    (task) =>
      task.status === "pending" && task.is_due && !task.read_at,
  ),
);
const activeDraft = computed(() =>
  queue.value.find((draft) => draft.key === activeKey.value),
);
const targetOptions = computed(() =>
  items.value.filter((task) => task.status === "pending"),
);
const validation = computed(() => validateTaskForm(form.value));
const scheduleWarnings = computed(() =>
  taskWarnings(
    form.value,
    items.value,
    baseSnapshot.value?.reminder_id,
    activeDraft.value?.suggestion.evidence_ids,
  ),
);
const differences = computed<FieldDiff[]>(() =>
  baseSnapshot.value
    ? diffReminder(baseSnapshot.value, form.value)
    : [],
);
const conflictDifferences = computed<FieldDiff[]>(() =>
  conflict.value?.latest
    ? diffReminder(conflict.value.latest, form.value)
    : [],
);
const previewDifferences = computed(() =>
  conflict.value ? conflictDifferences.value : differences.value,
);
const canSubmit = computed(
  () =>
    !busy.value &&
    !conflict.value &&
    validation.value.errors.length === 0 &&
    (baseSnapshot.value
      ? baseSnapshot.value.status === "pending" &&
        differences.value.length > 0
      : !activeDraft.value?.missingEvidenceIds.length),
);
const filteredItems = computed(() => {
  const current = now.value;
  const today = displayTime(new Date(current)).slice(0, 10);
  return items.value.filter((task) => {
    if (filter.value === "all") return true;
    if (filter.value === "completed") return task.status === "completed";
    if (task.status !== "pending") return false;
    if (filter.value === "today")
      return displayTime(task.due_at).startsWith(today);
    if (filter.value === "overdue") return task.overdue;
    const remaining = Date.parse(task.due_at) - current;
    return (
      task.status === "pending" &&
      !task.overdue &&
      remaining >= 0 &&
      remaining <= 24 * 60 * 60 * 1000
    );
  });
});

function blankForm(): TaskForm {
  return { title: "", assignee: "", location: "", due: "", remind: "" };
}
function filterCount(value: ReminderFilter) {
  if (value === "all") return items.value.length;
  if (value === "completed")
    return items.value.filter((task) => task.status === "completed").length;
  const today = displayTime(new Date(now.value)).slice(0, 10);
  const current = now.value;
  return items.value.filter((task) => {
    if (task.status !== "pending") return false;
    if (value === "today")
      return displayTime(task.due_at).startsWith(today);
    if (value === "overdue") return task.overdue;
    const remaining = Date.parse(task.due_at) - current;
    return !task.overdue && remaining >= 0 && remaining <= 86_400_000;
  }).length;
}

let alive = true,
  serial = 0,
  loadAbort: AbortController | undefined,
  timer = 0;
const notified = new Set<string>();

async function load() {
  const id = ++serial;
  const kb = props.kb;
  loadAbort?.abort();
  const controller = new AbortController();
  loadAbort = controller;
  try {
    const result = await api<Reminder[]>(
      "/reminders?kb_id=" + kb,
      "GET",
      undefined,
      { signal: controller.signal },
    );
    if (!alive || id !== serial || kb !== props.kb) return;
    items.value = result;
    now.value = Date.now();
    for (const task of result) {
      if (task.status !== "pending" || !task.is_due || task.read_at) continue;
      const key = task.reminder_id + ":" + task.version;
      if (notified.has(key)) continue;
      notified.add(key);
      ElMessage.warning((task.overdue ? "已逾期 · " : "提醒 · ") + task.title);
    }
  } catch (error) {
    if (alive && id === serial && !isAbortError(error)) notify(error);
  }
}

function refreshOnReturn() {
  if (document.visibilityState !== "hidden") void load();
}
onMounted(() => {
  void load();
  timer = window.setInterval(load, 60_000);
  window.addEventListener("focus", load);
  document.addEventListener("visibilitychange", refreshOnReturn);
});
onBeforeUnmount(() => {
  alive = false;
  serial++;
  loadAbort?.abort();
  clearInterval(timer);
  window.removeEventListener("focus", load);
  document.removeEventListener("visibilitychange", refreshOnReturn);
});
watch(
  () => props.tab,
  () => {
    if (alive) void load();
  },
);

async function run(job: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  try {
    await job();
  } catch (error) {
    notify(error);
  } finally {
    if (alive) await load();
    busy.value = false;
  }
}

/** Keep every model suggestion as its own draft. Ignoring one only removes it. */
function review(suggestions: Suggestion[], rows: ChatRow[], scope: string) {
  if (messageScope.value && scope !== messageScope.value) return;
  queueScope.value = scope;
  queue.value = suggestions.map((suggestion) =>
    createTaskDraft(suggestion, rows),
  );
  filter.value = "all";
}
function messageScopeChanged(scope: string) {
  messageScope.value = scope;
  if (!queue.value.length || scope === queueScope.value) return;
  const hadActiveDraft = !!activeDraft.value;
  queue.value = [];
  queueScope.value = "";
  if (hadActiveDraft) {
    activeKey.value = "";
    baseSnapshot.value = undefined;
    conflict.value = undefined;
    open.value = false;
  }
}
watch(activeSource, (sourceId) => {
  messageScopeChanged(props.kb + ":" + sourceId);
});
function ignoreDraft(draft: TaskDraft) {
  queue.value = queue.value.filter((item) => item.key !== draft.key);
  if (activeKey.value === draft.key) {
    activeKey.value = "";
    baseSnapshot.value = undefined;
    conflict.value = undefined;
    open.value = false;
  }
}
function saveDraftState() {
  if (!activeDraft.value) return;
  activeDraft.value.form = { ...form.value };
  activeDraft.value.targetId = baseSnapshot.value?.reminder_id || "";
}
function openDraft(draft: TaskDraft) {
  activeKey.value = draft.key;
  conflict.value = undefined;
  const target = draft.targetId
    ? items.value.find(
        (task) =>
          task.reminder_id === draft.targetId && task.status === "pending",
      )
    : undefined;
  if (target) {
    baseSnapshot.value = { ...target };
    form.value = { ...draft.form };
  } else {
    baseSnapshot.value = undefined;
    draft.targetId = "";
    form.value = { ...draft.form };
    draft.form = { ...form.value };
  }
  open.value = true;
}
function edit(item: Reminder) {
  activeKey.value = "";
  conflict.value = undefined;
  baseSnapshot.value = { ...item };
  form.value = reminderForm(item);
  open.value = true;
}
function dialogClosed() {
  saveDraftState();
  conflict.value = undefined;
  baseSnapshot.value = undefined;
}
function chooseTarget() {
  const draft = activeDraft.value;
  conflict.value = undefined;
  if (!draft || !draft.targetId) {
    baseSnapshot.value = undefined;
    if (draft) {
      form.value = suggestionForm(draft.suggestion);
      draft.form = { ...form.value };
    }
    saveDraftState();
    return;
  }
  const target = items.value.find(
    (task) =>
      task.reminder_id === draft.targetId && task.status === "pending",
  );
  if (!target) {
    draft.targetId = "";
    baseSnapshot.value = undefined;
    form.value = suggestionForm(draft.suggestion);
    saveDraftState();
    return;
  }
  baseSnapshot.value = { ...target };
  form.value = formForExisting(draft.suggestion, target);
  saveDraftState();
}

type WithoutVersion<T> = T extends unknown ? Omit<T, "version"> : never;
async function change(
  item: Reminder,
  fields: WithoutVersion<Model["ReminderPatch"]>,
) {
  await api("/reminders/" + item.reminder_id, "PATCH", {
    version: item.version,
    ...fields,
  } satisfies Model["ReminderPatch"]);
}
async function acceptPast(fields: TaskFields, always: boolean) {
  const timesChanged =
    always ||
    !baseSnapshot.value ||
    Date.parse(fields.due_at) !== Date.parse(baseSnapshot.value.due_at) ||
    Date.parse(fields.remind_at) !== Date.parse(baseSnapshot.value.remind_at);
  if (!timesChanged || Date.parse(fields.due_at) >= Date.now()) return false;
  await ElMessageBox.confirm(
    "截止时间早于当前时间。请再次核对日期；确认后才会保存。",
    "请核对历史日期",
    { confirmButtonText: "确认保存", cancelButtonText: "返回核对" },
  );
  return true;
}
async function noteConflict(error: unknown) {
  if (!(error instanceof ApiError) || error.status !== 409) return false;
  if (
    error.code !== "VERSION_CONFLICT" &&
    error.code !== "STATUS_CONFLICT" &&
    error.code !== "REQUEST_CONFLICT"
  )
    return false;
  await load();
  if (error.code === "REQUEST_CONFLICT") {
    conflict.value = {
      kind: "request",
      message:
        "这个确认编号已被服务端用于另一组内容。已刷新待办；请先核对，再明确换用新编号，系统不会自动重复创建。",
    };
    return true;
  }
  const latest = baseSnapshot.value
    ? items.value.find(
        (task) => task.reminder_id === baseSnapshot.value?.reminder_id,
      )
    : undefined;
  if (latest) {
    conflict.value = {
      kind: "version",
      latest: { ...latest },
      message:
        latest.status === "pending"
          ? "这条待办已被其他操作更新。已刷新到最新版本；请核对下方最新旧值与当前草稿，确认后才继续 PATCH。"
          : "这条待办已在其他页面结束，不能继续修改。请关闭后查看最新状态。",
    };
  }
  return true;
}
function useLatestVersion() {
  if (!conflict.value?.latest) return;
  if (conflict.value.latest.status !== "pending") {
    conflict.value = undefined;
    open.value = false;
    return;
  }
  baseSnapshot.value = { ...conflict.value.latest };
  conflict.value = undefined;
}
function renewRequestId() {
  if (!activeDraft.value) return;
  activeDraft.value.requestId = crypto.randomUUID();
  conflict.value = undefined;
}

async function save() {
  const checked = validation.value;
  if (checked.errors.length || !checked.fields)
    throw Error(checked.errors[0] || "请核对表单");
  const fields = checked.fields;
  const draft = activeDraft.value;
  const confirmPast = await acceptPast(fields, !baseSnapshot.value);
  try {
    if (baseSnapshot.value) {
      const patch = patchFromDiff(baseSnapshot.value, form.value);
      if (!patch) throw Error("内容没有变化，无需保存");
      if (confirmPast) patch.confirm_past = true;
      await api(
        "/reminders/" + baseSnapshot.value.reminder_id,
        "PATCH",
        patch as Model["ReminderPatch"],
      );
      if (draft) queue.value = queue.value.filter((item) => item.key !== draft.key);
      ElMessage.success(
        draft && queue.value.length
          ? "已更新同一条待办，其他建议仍可继续核对"
          : "已更新同一条待办，版本已递增",
      );
    } else {
      if (!draft) throw Error("未找到待核对的建议");
      await api(
        "/reminders",
        "POST",
        {
          ...fields,
          kb_id: props.kb,
          request_id: draft.requestId,
          evidence_ids: draft.suggestion.evidence_ids,
          confirm_past: confirmPast,
        } satisfies Model["ReminderInput"],
      );
      queue.value = queue.value.filter((item) => item.key !== draft.key);
      ElMessage.success(
        queue.value.length
          ? "已确认这一条，其他建议仍可独立处理"
          : "已保存待办",
      );
    }
    activeKey.value = "";
    open.value = false;
    emit("tasks");
  } catch (error) {
    if (await noteConflict(error)) return;
    throw error;
  }
}
</script>

<template>
  <div class="inbox">
    <div v-if="due.length && tab !== '待办'" class="panel">
      有 {{ due.length }} 条未读提醒
      <el-button text @click="emit('tasks')">查看待办</el-button>
    </div>
    <MessageCenter
      v-if="tab === '消息中心'"
      v-model:source="activeSource"
      :kb="kb"
      @changed="emit('changed')"
      @review="review"
    />
    <section v-if="tab === '消息中心' && queue.length" class="suggestion-queue">
      <div class="row queue-title">
        <div>
          <h3>待核对建议（{{ queue.length }}）</h3>
          <p>每条独立核对、忽略或确认。模型给出的时间已换算为北京时间，空值必须人工补填。</p>
        </div>
      </div>
      <article
        v-for="(draft, index) in queue"
        :key="draft.key"
        class="suggestion-card"
        :data-suggestion-index="index + 1"
      >
        <div class="suggestion-heading">
          <span class="suggestion-number">{{ index + 1 }}</span>
          <div>
            <strong>{{ draft.suggestion.title }}</strong>
            <p v-if="draft.suggestion.assignee || draft.suggestion.location">
              {{ [draft.suggestion.assignee, draft.suggestion.location].filter(Boolean).join(" · ") }}
            </p>
          </div>
          <el-tag v-if="draft.suggestion.needs_review" type="warning"
            >需人工核对</el-tag
          >
        </div>
        <div class="model-times">
          <span>
            建议截止：
            <time v-if="draft.suggestion.due_at" :datetime="draft.suggestion.due_at">{{
              displayTime(draft.suggestion.due_at)
            }}</time>
            <b v-else>未提供，需补填</b>
          </span>
          <span>
            建议提醒：
            <time v-if="draft.suggestion.remind_at" :datetime="draft.suggestion.remind_at">{{
              displayTime(draft.suggestion.remind_at)
            }}</time>
            <b v-else>未提供，需补填</b>
          </span>
        </div>
        <p class="reason">{{ draft.suggestion.reason }}</p>
        <p v-if="draft.missingEvidenceIds.length" class="error-text">
          有 {{ draft.missingEvidenceIds.length }} 个证据 ID 不在本次返回的消息中，确认前请重新提取。
        </p>
        <div class="matched-evidence">
          <small>匹配证据（{{ draft.evidence.length }}）</small>
          <div v-for="row in draft.evidence" :key="row.msg_id">
            <b>{{ row.sender }} · {{ displayTime(row.sent_at) }}</b>
            <pre>{{ row.body }}</pre>
          </div>
        </div>
        <div class="row card-actions">
          <el-button :disabled="busy" @click="ignoreDraft(draft)"
            >忽略此条</el-button
          >
          <el-button type="primary" :disabled="busy" @click="openDraft(draft)"
            >核对并处理</el-button
          >
        </div>
      </article>
    </section>
    <template v-if="tab === '待办'">
      <div class="row">
        <h3>待办清单</h3>
        <el-button text :disabled="busy" @click="load">刷新</el-button>
      </div>
      <p>
        按北京时间显示；临近指尚未逾期且在未来 24 小时内截止。页面打开时每 60
        秒补查，返回页面时立即补查。
      </p>
      <el-radio-group v-model="filter" class="task-filters" aria-label="待办筛选">
        <el-radio-button
          v-for="option in filterOptions"
          :key="option.value"
          :value="option.value"
          >{{ option.label }}（{{ filterCount(option.value) }}）</el-radio-button
        >
      </el-radio-group>
      <p v-if="!items.length">
        暂无待办。在消息中心选择通知，提取并核对后会出现在这里。
      </p>
      <p v-else-if="!filteredItems.length" class="empty-filter">
        当前筛选下没有待办，请切换分类查看。
      </p>
      <article v-for="task in filteredItems" :key="task.reminder_id">
        <el-tag
          :type="
            task.overdue
              ? 'danger'
              : task.status === 'pending' && task.is_due
                ? 'warning'
                : task.status === 'completed'
                  ? 'success'
                  : 'info'
          "
          >{{
            task.status === "pending" && task.overdue
              ? "已逾期"
              : task.status === "pending" && task.is_due
                ? "已到提醒"
                : labels[task.status]
          }}</el-tag
        >
        <strong> {{ task.title }}</strong>
        <p v-if="task.assignee || task.location">
          {{ [task.assignee, task.location].filter(Boolean).join(" · ") }}
        </p>
        <p>
          截止 {{ displayTime(task.due_at) }}　提醒
          {{ displayTime(task.remind_at) }}
          {{ task.read_at ? "（已读）不等于完成" : "" }}　版本
          {{ task.version }}
        </p>
        <p v-if="task.source_missing" class="error-text">
          来源已删除，请重新核实任务。
        </p>
        <div v-if="task.status === 'pending'" class="row">
          <el-button
            v-if="task.is_due && !task.read_at"
            :disabled="busy"
            @click="run(() => change(task, { read: true }))"
            >标为已读</el-button
          >
          <el-button :disabled="busy" @click="edit(task)"
            >改期 / 编辑</el-button
          >
          <el-button
            type="primary"
            :disabled="busy"
            @click="run(() => change(task, { status: 'completed' }))"
            >完成</el-button
          >
          <el-button
            text
            :disabled="busy"
            @click="run(() => change(task, { status: 'cancelled' }))"
            >取消待办</el-button
          >
        </div>
      </article>
    </template>

    <el-dialog
      v-model="open"
      :title="
        baseSnapshot
          ? '核对新旧差异（更新同一条待办）'
          : '核对待办建议'
      "
      width="min(680px, 94vw)"
      :show-close="!busy"
      :close-on-click-modal="false"
      :close-on-press-escape="!busy"
      @closed="dialogClosed"
    >
      <p v-if="activeDraft" class="dialog-reason">
        <el-tag v-if="activeDraft.suggestion.needs_review" type="warning"
          >请核对原消息</el-tag
        >
        {{ activeDraft.suggestion.reason }}
      </p>
      <div
        v-if="activeDraft?.evidence.length"
        class="panel evidence"
      >
        <div v-for="row in activeDraft.evidence" :key="row.msg_id">
          <b>{{ row.sender }} · {{ displayTime(row.sent_at) }}</b>
          <pre>{{ row.body }}</pre>
        </div>
      </div>
      <p v-if="activeDraft?.missingEvidenceIds.length" class="error-text">
        当前响应中有证据 ID 无法匹配原消息，禁止自动确认；请关闭后重新提取。
      </p>
      <label v-if="activeDraft">
        处理方式
        <select
          v-model="activeDraft.targetId"
          aria-label="选择新建或更新已有待办"
          :disabled="busy"
          @change="chooseTarget"
        >
          <option value="">新建一条待办</option>
          <option
            v-for="task in targetOptions"
            :key="task.reminder_id"
            :value="task.reminder_id"
          >
            更新已有待办：{{ task.title }} · {{ displayTime(task.due_at) }}
          </option>
        </select>
      </label>
      <p v-if="activeDraft && !baseSnapshot" class="target-hint">
        若这是改期通知，可在上方明确选择要更新的旧待办；确认后保留同一 ID 和确认记录。
      </p>

      <div v-if="scheduleWarnings.length" class="conflict-panel" role="status">
        <p v-for="(warning, index) in scheduleWarnings" :key="index">{{ warning }}</p>
      </div>
      <div v-if="conflict" class="conflict-panel" role="alert">
        <strong>{{
          conflict.kind === "request" ? "确认编号冲突" : "版本冲突（409）"
        }}</strong>
        <p>{{ conflict.message }}</p>
        <p v-if="conflict.latest" class="latest-value">
          最新记录：{{ conflict.latest.title }}；截止
          {{ displayTime(conflict.latest.due_at) }}；版本
          {{ conflict.latest.version }}；状态
          {{ labels[conflict.latest.status] }}
        </p>
        <el-button
          v-if="conflict.kind === 'version' && conflict.latest?.status === 'pending'"
          type="warning"
          :disabled="busy"
          @click="useLatestVersion"
          >采用最新版本，继续核对</el-button
        >
        <el-button
          v-else-if="conflict.kind === 'request'"
          type="warning"
          :disabled="busy"
          @click="renewRequestId"
          >核对后换用新确认编号</el-button
        >
        <el-button
          v-else
          :disabled="busy"
          @click="
            conflict = undefined;
            open = false;
          "
          >关闭并查看最新待办</el-button
        >
      </div>

      <div v-if="baseSnapshot" class="change-preview">
        <h4>新旧差异</h4>
        <p v-if="conflict">
          {{
            conflictDifferences.length
              ? "最新版本到当前草稿："
              : "当前草稿已与最新版本一致，无需再次提交。"
          }}
        </p>
        <p v-else-if="!differences.length">
          当前草稿与已加载版本相同，请先修改再确认。
        </p>
        <dl v-if="previewDifferences.length">
          <template v-for="item in previewDifferences" :key="item.field">
            <dt>{{ item.label }}</dt>
            <dd>{{ item.before }} → <b>{{ item.after }}</b></dd>
          </template>
        </dl>
        <small>确认后 PATCH 同一条待办：{{ baseSnapshot.title }}（ID 不变，版本递增）</small>
      </div>

      <label>任务标题<el-input v-model="form.title" maxlength="200" /></label>
      <div class="row form-row">
        <label
          >负责人<el-input v-model="form.assignee" maxlength="80"
        /></label>
        <label
          >地点或提交渠道<el-input v-model="form.location" maxlength="200"
        /></label>
      </div>
      <div class="row form-row">
        <label>
          截止时间（北京时间）
          <input type="datetime-local" v-model="form.due" aria-label="截止时间" />
        </label>
        <label>
          提醒时间（北京时间）
          <input type="datetime-local" v-model="form.remind" aria-label="提醒时间" />
        </label>
      </div>
      <ul v-if="validation.errors.length" class="form-errors" role="alert">
        <li v-for="message in validation.errors" :key="message">
          {{ message }}
        </li>
      </ul>
      <p v-if="baseSnapshot && !validation.errors.length && !differences.length" class="target-hint">
        没有可提交的差异；修改内容后按钮才会启用。
      </p>
      <template #footer>
        <el-button :disabled="busy" @click="open = false"
          >{{ activeDraft ? "稍后核对" : "取消" }}</el-button
        >
        <el-button
          v-if="activeDraft"
          type="danger"
          plain
          :disabled="busy"
          @click="ignoreDraft(activeDraft)"
          >忽略此建议</el-button
        >
        <el-button
          type="primary"
          :loading="busy"
          :disabled="!canSubmit"
          @click="run(save)"
          >{{ baseSnapshot ? "确认更新同一待办" : "确认创建" }}</el-button
        >
      </template>
    </el-dialog>
  </div>
</template>

<style>
.inbox .row {
  flex-wrap: wrap;
  margin: 12px 0;
  gap: 10px;
}
.inbox .row > .el-input {
  flex: 1;
  min-width: 150px;
}
.inbox h3 {
  margin: 8px auto 8px 0;
}
.inbox .panel {
  padding: 14px 16px;
  background: #edf7f4;
  border-radius: 10px;
  margin: 14px 0;
}
.inbox .evidence {
  max-height: 180px;
  overflow: auto;
}
.inbox select,
.inbox input[type="date"],
.inbox input[type="datetime-local"] {
  border: 1px solid #cdded9;
  color: inherit;
  border-radius: 6px;
  padding: 7px;
  background: white;
  max-width: 100%;
  box-sizing: border-box;
}
.inbox article {
  padding: 4px 0;
  margin-top: 10px;
}
.inbox pre {
  margin: 6px 0 12px;
}
.inbox .import-status {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.inbox .error-text,
.inbox .form-errors {
  color: #a33a2b;
  overflow-wrap: anywhere;
}
.suggestion-queue {
  border: 0;
  padding: 4px 0;
  background: transparent;
  min-height: 0;
}
.suggestion-queue .queue-title {
  justify-content: space-between;
}
.suggestion-card {
  border: 1px solid #cfe2dc !important;
  border-radius: 12px;
  padding: 18px !important;
  background: #fbfffd;
}
.suggestion-heading {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.suggestion-heading > div {
  flex: 1;
  min-width: 0;
}
.suggestion-number {
  display: inline-grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex: 0 0 28px;
  border-radius: 50%;
  background: #11685e;
  color: white;
  font-weight: 700;
}
.model-times {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  margin: 12px 0;
  color: #1d5149;
  font-size: 14px;
}
.model-times b {
  color: #a35b16;
}
.suggestion-card .reason {
  margin: 8px 0;
}
.matched-evidence {
  border-left: 3px solid #b8d8cf;
  padding-left: 12px;
  margin: 12px 0;
}
.matched-evidence small {
  margin-top: 0;
}
.matched-evidence pre {
  margin: 3px 0 10px;
}
.card-actions {
  justify-content: flex-end;
  margin-bottom: 0 !important;
}
.task-filters {
  margin: 14px 0;
}
.task-filters .el-radio-button {
  margin-bottom: 6px;
}
.empty-filter {
  padding: 18px 0;
}
.dialog-reason {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.target-hint {
  font-size: 13px;
}
.conflict-panel {
  padding: 14px 16px;
  margin: 14px 0;
  border: 1px solid #e7b576;
  border-radius: 9px;
  background: #fff6e8;
}
.conflict-panel p {
  margin: 6px 0;
  color: #75450f;
}
.latest-value {
  font-weight: 600;
}
.change-preview {
  margin: 14px 0;
  padding: 14px 16px;
  border: 1px solid #c9ded8;
  border-radius: 9px;
  background: #f5fbf9;
}
.change-preview h4 {
  margin: 0 0 8px;
}
.change-preview dl {
  display: grid;
  grid-template-columns: minmax(90px, 30%) 1fr;
  gap: 8px 14px;
  margin: 8px 0 12px;
  font-size: 14px;
}
.change-preview dt {
  color: #59716b;
}
.change-preview dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.form-row > label {
  flex: 1;
  min-width: min(220px, 100%);
}
.form-row .el-input {
  margin-top: 6px;
}
.form-errors {
  padding-left: 20px;
  font-size: 14px;
}
.workspace .el-radio-group {
  row-gap: 8px;
}
@media (max-width: 720px) {
  .task-filters .el-radio-button {
    display: inline-block;
  }
  .change-preview dl {
    grid-template-columns: 1fr;
  }
  .change-preview dd {
    margin-bottom: 8px;
  }
}
</style>
