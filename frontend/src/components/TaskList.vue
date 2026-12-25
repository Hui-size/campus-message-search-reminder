<script setup lang="ts">
import { ref, computed, reactive, watch } from "vue";
import { displayTime, type Reminder } from "../api/inbox";
import Glyph from "./Glyph.vue";
const props = defineProps<{
  items: Reminder[];
  all: Reminder[];
  filter: string;
  busy: boolean;
  loading: boolean;
  failed: boolean;
}>();
const emit = defineEmits<{
  edit: [Reminder];
  detail: [Reminder];
  update: [Reminder, "completed" | "cancelled" | "read"];
  retry: [];
  remove: [Reminder[]];
}>();
const search = ref(""),
  order = ref("默认排序"),
  collapsed = ref<string[]>([]);
const columns = reactive({
  编号: true,
  地点: true,
  截止时间: true,
  负责人: true,
});
const ids = computed(
  () =>
    new Map(
      props.all.map((t, i) => [
        t.reminder_id,
        "TASK-" + String(i + 1).padStart(2, "0"),
      ]),
    ),
);
const groups = computed(() => {
  const rows = props.items.filter((t) =>
    [t.title, t.assignee, t.location]
      .join(" ")
      .toLowerCase()
      .includes(search.value.trim().toLowerCase()),
  );
  if (order.value !== "默认排序")
    rows.sort(
      (a, b) =>
        (Date.parse(a.due_at) - Date.parse(b.due_at)) *
        (order.value === "最早截止" ? 1 : -1),
    );
  return ["已逾期", "待完成", "已完成", "已取消"]
    .map((label) => ({
      label,
      rows: rows.filter(
        (t) =>
          (t.status === "pending"
            ? t.overdue
              ? "已逾期"
              : "待完成"
            : t.status === "completed"
              ? "已完成"
              : "已取消") === label,
      ),
    }))
    .filter(
      (g) =>
        g.rows.length ||
        (g.label === "待完成" &&
          props.filter === "all" &&
          !search.value.trim()),
    );
});
const selected = ref<string[]>([]);
const completed = computed(
  () => groups.value.find((g) => g.label === "已完成")?.rows ?? [],
);
const checked = computed(() =>
  completed.value.filter((t) => selected.value.includes(t.reminder_id)),
);
watch([search, () => props.filter], () => {
  selected.value = [];
});
watch(completed, () => {
  selected.value = checked.value.map((t) => t.reminder_id);
});
function selectAll() {
  selected.value =
    checked.value.length === completed.value.length
      ? []
      : completed.value.map((t) => t.reminder_id);
}
function toggle(label: string) {
  collapsed.value = collapsed.value.includes(label)
    ? collapsed.value.filter((k) => k !== label)
    : [...collapsed.value, label];
}
function shortDate(value: string) {
  const time = displayTime(value);
  return time.replace(/^\d{4}-0?(\d+)-0?(\d+)/, "$1月$2日");
}
</script>
<template>
  <div class="tasks">
    <div class="task-tools">
      <el-popover trigger="click" placement="bottom-start" :width="248">
        <template #reference
          ><button class="plain tool" :class="{ active: search }">
            <Glyph name="filter" :size="16" />筛选
          </button></template
        >
        <el-input
          v-model="search"
          clearable
          placeholder="按标题、负责人或地点筛选"
        />
      </el-popover>
      <el-dropdown
        trigger="click"
        placement="bottom-start"
        @command="(v: string) => (order = v)"
      >
        <button class="plain tool" :class="{ active: order !== '默认排序' }">
          <Glyph name="sort" :size="16" />{{
            order === "默认排序" ? "排序" : order
          }}
        </button>
        <template #dropdown
          ><el-dropdown-menu
            ><el-dropdown-item
              v-for="s in ['默认排序', '最早截止', '最晚截止']"
              :key="s"
              :command="s"
              >{{ s }} {{ order === s ? "✓" : "" }}</el-dropdown-item
            ></el-dropdown-menu
          ></template
        ></el-dropdown
      >
      <button
        v-if="search"
        class="plain query-tag"
        title="清空筛选"
        @click="search = ''"
      >
        <span class="cut">{{ search }}</span><Glyph name="close" :size="14" />
      </button>
      <el-popover trigger="click" placement="bottom-end" :width="154">
        <template #reference
          ><button class="plain display">
            <Glyph name="settings" :size="16" />显示设置
          </button></template
        >
        <label v-for="(_, k) in columns" :key="k" class="column-option"
          ><input type="checkbox" v-model="columns[k]" /> {{ k }}</label
        >
      </el-popover>
    </div>
    <div v-if="failed" class="empty">
      同步失败，列表可能未更新。<button
        class="plain tool"
        @click="emit('retry')"
      >
        重试
      </button>
    </div>
    <div v-if="loading" class="empty">正在加载待办…</div>
    <div v-else-if="!groups.length" class="empty">
      当前筛选下没有待办，请切换分类查看。
    </div>
    <section
      v-else
      v-for="g in groups"
      :key="g.label"
      class="task-group"
      :data-state="g.label"
    >
      <div class="task-heading">
        <button
          class="plain group-title"
          :aria-expanded="!collapsed.includes(g.label)"
          @click="toggle(g.label)"
        >
          <Glyph name="down" :size="16" /><strong>{{ g.label }}</strong>
          <span>{{ g.rows.length }}</span>
        </button>
        <div
          class="completed-actions"
          v-if="g.label === '已完成' && !collapsed.includes(g.label)"
        >
          <label
            ><input
              type="checkbox"
              :checked="checked.length === g.rows.length"
              :indeterminate="
                checked.length > 0 && checked.length < g.rows.length
              "
              :disabled="busy || failed"
              @change="selectAll"
            />{{ search.trim() ? "全选筛选结果" : "全选" }}</label
          >
          <button
            class="plain remove-completed"
            :disabled="!checked.length || busy || failed"
            @click="emit('remove', checked)"
          >
            <Glyph name="trash" :size="15" />删除{{
              checked.length ? "（" + checked.length + "）" : ""
            }}
          </button>
        </div>
      </div>
      <template v-if="!collapsed.includes(g.label)">
        <div class="empty" v-if="!g.rows.length && !failed">暂无待办事项</div>
        <article class="task-row" v-for="t in g.rows" :key="t.reminder_id">
          <input
            v-if="t.status === 'completed'"
            type="checkbox"
            class="select-completed"
            v-model="selected"
            :aria-label="'选择已完成待办「' + t.title + '」'"
            :value="t.reminder_id"
            :disabled="busy || failed"
          />
          <button
            v-else
            class="plain ring"
            :aria-label="t.status === 'pending' ? '完成' : g.label"
            :disabled="busy || t.status !== 'pending'"
            @click="emit('update', t, 'completed')"
          >
            <Glyph
              :name="t.status === 'cancelled' ? 'close' : 'check'"
              :size="14"
            />
          </button>
          <button class="plain task-info" @click="emit('detail', t)">
            <span v-if="columns.编号" class="task-id">{{
              ids.get(t.reminder_id)
            }}</span>
            <span class="task-name cut" :title="t.title"
              >{{ t.title
              }}<small v-if="t.source_missing"
                >来源已删除，请重新核实任务。</small
              ></span
            >
            <Glyph
              v-if="t.is_due && !t.read_at && t.status === 'pending'"
              name="bell"
              :size="15"
            />
            <span v-if="columns.地点" class="place"
              ><span class="cut" v-if="t.location" :title="t.location">{{
                t.location
              }}</span></span
            >
            <time
              v-if="columns.截止时间"
              :title="
                '截止 ' +
                displayTime(t.due_at) +
                ' · 提醒 ' +
                displayTime(t.remind_at)
              "
              ><i />{{ shortDate(t.due_at) }}</time
            >
            <span v-if="columns.负责人" class="owner cut" :title="t.assignee">{{
              t.assignee
            }}</span>
          </button>
          <el-dropdown trigger="click" placement="bottom-end">
            <button class="plain more" aria-label="更多操作">
              <Glyph name="more" />
            </button>
            <template #dropdown
              ><el-dropdown-menu>
                <el-dropdown-item @click="emit('detail', t)"
                  >查看详情</el-dropdown-item
                >
                <el-dropdown-item
                  v-if="t.status === 'completed'"
                  divided
                  :disabled="busy || failed"
                  @click="emit('remove', [t])"
                  ><span class="remove-completed"
                    >删除待办</span
                  ></el-dropdown-item
                >
                <template v-if="t.status === 'pending'">
                  <el-dropdown-item
                    v-if="t.is_due && !t.read_at"
                    :disabled="busy"
                    @click="emit('update', t, 'read')"
                    >标为已读</el-dropdown-item
                  >
                  <el-dropdown-item :disabled="busy" @click="emit('edit', t)"
                    >改期 / 编辑</el-dropdown-item
                  >
                  <el-dropdown-item
                    :disabled="busy"
                    @click="emit('update', t, 'completed')"
                    >完成</el-dropdown-item
                  >
                  <el-dropdown-item
                    divided
                    :disabled="busy"
                    @click="emit('update', t, 'cancelled')"
                    >取消待办</el-dropdown-item
                  >
                </template></el-dropdown-menu
              ></template
            ></el-dropdown
          >
        </article></template
      >
    </section>
  </div>
</template>
