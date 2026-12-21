<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { api, notify, type Model } from "../api";
import {
  displayTime,
  shanghai,
  type ChatRow,
  type Suggestion,
  type Reminder,
} from "../api/inbox";
import MessageCenter from "./MessageCenter.vue";
const props = defineProps<{ kb: string; tab: string }>();
const emit = defineEmits<{ changed: []; tasks: [] }>();
const items = ref<Reminder[]>([]),
  busy = ref(false),
  open = ref(false);
const due = computed(() => items.value.filter((t) => t.is_due && !t.read_at));
const editing = ref<Reminder>(),
  suggestion = ref<Suggestion>(),
  evidence = ref<ChatRow[]>([]);
const form = ref({
  title: "",
  assignee: "",
  location: "",
  due: "",
  remind: "",
});
const labels = { pending: "待完成", completed: "已完成", cancelled: "已取消" };
const notified = new Set<string>();
let timer: number,
  serial = 0,
  request = "",
  alive = true;
async function load() {
  const id = ++serial;
  try {
    const result = await api<Reminder[]>("/reminders?kb_id=" + props.kb);
    if (id !== serial || !alive) return;
    items.value = result;
    for (const item of due.value) {
      const key = item.reminder_id + ":" + item.version;
      if (notified.has(key)) continue;
      notified.add(key);
      ElMessage.warning((item.overdue ? "已逾期 · " : "提醒 · ") + item.title);
    }
  } catch (e) {
    if (alive) notify(e);
  }
}
onMounted(() => {
  load();
  timer = window.setInterval(load, 60000);
  window.addEventListener("focus", load);
});
onUnmounted(() => {
  alive = false;
  clearInterval(timer);
  window.removeEventListener("focus", load);
});
watch(
  () => props.tab,
  () => load(),
);
function review(s: Suggestion, rows: ChatRow[]) {
  editing.value = undefined;
  suggestion.value = s;
  evidence.value = rows;
  request = crypto.randomUUID();
  form.value = {
    title: s.title,
    assignee: s.assignee,
    location: s.location,
    due: "",
    remind: "",
  };
  open.value = true;
}
function edit(item: Reminder) {
  editing.value = item;
  suggestion.value = undefined;
  evidence.value = [];
  form.value = {
    title: item.title,
    assignee: item.assignee,
    location: item.location,
    due: displayTime(item.due_at).replace(" ", "T"),
    remind: displayTime(item.remind_at).replace(" ", "T"),
  };
  open.value = true;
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
async function run(fn: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  try {
    await fn();
  } catch (e) {
    notify(e);
  } finally {
    await load();
    busy.value = false;
  }
}
async function save() {
  const { title, assignee, location, due, remind } = form.value;
  if (!title.trim() || !due || !remind)
    throw Error("请填写标题、截止和提醒时间");
  if (remind > due) throw Error("提醒不能晚于截止时间");
  const fields = {
    title,
    assignee,
    location,
    due_at: shanghai(due),
    remind_at: shanghai(remind),
    confirm_past: false,
  };
  if (Date.parse(fields.due_at) < Date.now()) {
    await ElMessageBox.confirm("截止时间已过，仍要保存吗？", "请核对日期");
    fields.confirm_past = true;
  }
  if (editing.value) await change(editing.value, fields);
  else
    await api("/reminders", "POST", {
      ...fields,
      kb_id: props.kb,
      request_id: request,
      evidence_ids: suggestion.value!.evidence_ids,
    } satisfies Model["ReminderInput"]);
  open.value = false;
  emit("tasks");
  ElMessage.success("已保存待办");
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
      :kb="kb"
      @changed="emit('changed')"
      @review="review"
    />
    <template v-if="tab === '待办'">
      <div class="row">
        <h3>待办清单</h3>
        <el-button text @click="load">刷新</el-button>
      </div>
      <p>按北京时间显示。页面打开时每分钟检查一次，返回页面时补查。</p>
      <p v-if="!items.length">
        暂无待办。在消息中心选择通知，提取并确认后会出现在这里。
      </p>
      <article v-for="t in items" :key="t.reminder_id">
        <el-tag :type="t.overdue ? 'danger' : t.is_due ? 'warning' : 'info'">{{
          t.overdue ? "已逾期" : labels[t.status]
        }}</el-tag>
        <strong> {{ t.title }}</strong>
        <p v-if="t.assignee || t.location">
          {{ [t.assignee, t.location].filter(Boolean).join(" · ") }}
        </p>
        <p>
          截止 {{ displayTime(t.due_at) }}　提醒 {{ displayTime(t.remind_at) }}
          {{ t.read_at ? "（已读）" : "" }}
        </p>
        <p v-if="t.source_missing">来源已删除，请重新核实任务。</p>
        <div class="row" v-if="t.status === 'pending'">
          <el-button
            v-if="t.is_due && !t.read_at"
            :disabled="busy"
            @click="run(() => change(t, { read: true }))"
            >标为已读</el-button
          >
          <el-button :disabled="busy" @click="edit(t)">编辑</el-button>
          <el-button
            type="primary"
            :disabled="busy"
            @click="run(() => change(t, { status: 'completed' }))"
            >完成</el-button
          >
          <el-button
            text
            :disabled="busy"
            @click="run(() => change(t, { status: 'cancelled' }))"
            >取消待办</el-button
          >
        </div>
      </article>
    </template>
    <el-dialog
      v-model="open"
      :title="editing ? '编辑待办' : '核对待办建议'"
      width="min(580px, 94vw)"
      :show-close="!busy"
      :close-on-click-modal="false"
      :close-on-press-escape="!busy"
    >
      <p v-if="suggestion">{{ suggestion.reason }}</p>
      <div v-if="evidence.length" class="panel evidence">
        <div v-for="m in evidence" :key="m.msg_id">
          <b>{{ m.sender }} · {{ displayTime(m.sent_at) }}</b>
          <pre>{{ m.body }}</pre>
        </div>
      </div>
      <label>任务标题<el-input v-model="form.title" maxlength="200" /></label>
      <div class="row">
        <label>负责人<el-input v-model="form.assignee" maxlength="80" /></label
        ><label
          >地点或提交渠道<el-input v-model="form.location" maxlength="200"
        /></label>
      </div>
      <label
        >截止时间（北京时间） <input type="datetime-local" v-model="form.due"
      /></label>
      <label
        >提醒时间（北京时间）
        <input type="datetime-local" v-model="form.remind"
      /></label>
      <template #footer
        ><el-button :disabled="busy" @click="open = false">{{
          editing ? "返回" : "忽略"
        }}</el-button
        ><el-button type="primary" :loading="busy" @click="run(save)">{{
          editing ? "保存修改" : "确认创建"
        }}</el-button></template
      >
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
.workspace .el-radio-group {
  row-gap: 8px;
}
</style>
