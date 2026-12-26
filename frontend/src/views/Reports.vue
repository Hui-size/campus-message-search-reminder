<script setup lang="ts">
import { sourceLabel } from "../api/inbox";
import { computed, ref, watch, nextTick } from "vue";
import { ElMessage } from "element-plus";
import { cloudRag, type Model } from "../api";
import { displayTime, type Source } from "../api/inbox";
import Glyph from "../components/Glyph.vue";
import Sources from "../components/Sources.vue";
type Report = Model["Report"];
const props = defineProps<{
  items: Report[];
  groups: Source[];
  busy: boolean;
  failed: boolean;
  analysis?: Model["Analysis"];
}>();
const emit = defineEmits<{
  generate: [string];
  reset: [];
  analyze: [];
  download: [string];
  refresh: [];
}>();
const selected = defineModel<string>("selected", { required: true });
const source = defineModel<string>("source", { required: true });
const start = defineModel<string>("start", { required: true });
const end = defineModel<string>("end", { required: true });
const hybrid = defineModel<boolean>("hybrid", { required: true });
const showAllPending = ref(false);
const topic = ref(""),
  open = ref(false),
  pending = ref(""),
  search = ref(""),
  tab = ref("全部"),
  oldest = ref(false),
  raw = ref(false),
  wide = ref(false);
const paper = ref<HTMLElement>(),
  list = ref<HTMLElement>(),
  references = ref<InstanceType<typeof Sources>>();
const labels = ["全部", "聊天", "附件"];
function groupName(id: string) {
  return props.groups.find((g) => g.source_id === id)?.name || "原会话不可用";
}
function origin(r: Report) {
  return r.source_id
    ? groupName(r.source_id)
    : r.mode === "hybrid"
      ? "附件与网络"
      : "普通附件";
}
function scope(r: Report) {
  if (!r.source_id) return origin(r);
  const from = r.start_at ? displayTime(r.start_at) : "最早",
    to = r.end_at ? displayTime(r.end_at) : "最新";
  return "聊天会话：" + origin(r) + " · " + from + " 至 " + to;
}
const results = computed(() => {
  const term = search.value.trim().toLowerCase();
  return props.items
    .filter(
      (r) =>
        (tab.value === "全部" || (tab.value === "聊天") === !!r.source_id) &&
        [r.topic, origin(r)].some((s) => s.toLowerCase().includes(term)),
    )
    .sort(
      (a, b) =>
        (Date.parse(a.created_at) - Date.parse(b.created_at)) *
        (oldest.value ? 1 : -1),
    );
});
const current = computed(
  () =>
    results.value.find((r) => r.report_id === selected.value) ||
    results.value[0],
);
function reset() {
  search.value = "";
  tab.value = "全部";
  oldest.value = false;
}
function reveal(id: string) {
  if (!results.value.some((r) => r.report_id === id)) reset();
  raw.value = false;
  wide.value = false;
  paper.value?.scrollTo(0, 0);
  void nextTick(() => {
    list.value
      ?.querySelector('[aria-current="true"]')
      ?.scrollIntoView({ block: "nearest" });
  });
}
defineExpose({ reveal });
watch([tab, search, oldest], () => list.value?.scrollTo(0, 0));
watch(
  () => current.value?.report_id,
  () => {
    raw.value = false;
    showAllPending.value = false;
    paper.value?.scrollTo(0, 0);
    if (!current.value) wide.value = false;
  },
);
watch(raw, () => paper.value?.scrollTo(0, 0));
watch(selected, async (id) => {
  if (id && pending.value === "generate") {
    reset();
    open.value = false;
    topic.value = "";
    wide.value = false;
    await nextTick();
    list.value?.scrollTo(0, 0);
  }
});
watch(
  () => props.busy,
  (value) => {
    if (!value) pending.value = "";
  },
);
function startNew() {
  emit("reset");
  open.value = true;
}
function generate() {
  if (!topic.value.trim() || props.busy || invalid.value) return;
  pending.value = "generate";
  emit("generate", topic.value.trim());
}
function analyze() {
  pending.value = "summary";
  emit("analyze");
}
function resetRange() {
  start.value = end.value = "";
  emit("reset");
}
const invalid = computed(
  () =>
    !!(source.value && start.value && end.value && start.value >= end.value),
);
function warning(code: string) {
  return code === "SOURCE_DELETED"
    ? "引用的聊天来源已删除，请重新检索复核"
    : code;
}
async function copy() {
  if (!current.value) return;
  try {
    await navigator.clipboard.writeText(current.value.markdown);
    ElMessage.success("已复制 Markdown");
  } catch {
    ElMessage.warning("无法访问剪贴板，请在 Markdown 视图中选择正文复制");
  }
}
// Parse only the report format emitted by the server. Render all imported text as text nodes.
function parseTask(text: string) {
  const match =
    /^(.+)（负责人：([^；]+)；地点：([^；]+)；截止：([^；]+)；状态：(待处理|已完成|已取消)）((?:\[\d+\])*)$/.exec(
      text,
    );
  if (!match) return;
  const [, title, assignee, location, due, status, refs] = match;
  return { title, assignee, location, due, status, refs };
}
const blocks = computed(() => {
  const r = current.value;
  if (!r) return [];
  const lines = r.markdown.split(/\r?\n/);
  if (lines[0] === "# " + r.topic) lines.shift();
  const marker = Math.max(
    lines.lastIndexOf("## 参考来源"),
    lines.lastIndexOf("## 参考资料"),
  );
  const byRef = new Map(r.sources.map((s) => [s.ref, s]));
  const tail = lines.slice(marker + 1).filter((l) => l.trim());
  if (
    marker >= 0 &&
    r.sources.length &&
    tail.length === r.sources.length &&
    tail.every((l, i) => l.startsWith("- [" + r.sources[i].ref + "] "))
  )
    lines.splice(marker);
  let section = "";
  return lines
    .filter((l) => l.trim())
    .map((line) => {
      const heading = line.startsWith("## "),
        bullet = line.startsWith("- ");
      const text = heading ? line.slice(3) : bullet ? line.slice(2) : line;
      if (heading) section = text;
      const task =
        section === "已确认事项" && bullet ? parseTask(text) : undefined;
      const parts = (task ? task.refs : text).split(/(\[\d+\])/g).map((t) => ({
        text: t,
        ref: /^\[\d+\]$/.test(t)
          ? byRef.get(Number(t.slice(1, -1)))
          : undefined,
      }));
      return {
        heading,
        bullet,
        parts,
        text,
        task,
        pending: section === "待核实事项" && bullet,
      };
    });
});
const pendingRows = computed(() => blocks.value.filter((line) => line.pending));
const visibleBlocks = computed(() => {
  if (showAllPending.value || pendingRows.value.length <= 5)
    return blocks.value;
  const hidden = new Set(pendingRows.value.slice(5));
  return blocks.value.filter((line) => !hidden.has(line));
});
const headings = computed(() => blocks.value.filter((b) => b.heading));
function jump(n: number) {
  const el = paper.value?.querySelectorAll("h3")[n];
  el?.scrollIntoView({ block: "start" });
}
function exportSummary() {
  const data = props.analysis;
  if (!data || data.source_id !== source.value) return;
  const block = (text: string) =>
    text
      .split(/\r?\n/)
      .map((line) => "    " + line)
      .join("\n");
  const text = [
    "# 聊天摘要",
    block(groupName(source.value)),
    block(data.summary),
    "## 关键词",
    block(data.keywords.join("、")),
    "## 要点",
    ...data.key_points.map(block),
  ].join("\n\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([text], { type: "text/markdown;charset=utf-8" }),
  );
  link.download = "聊天摘要-" + source.value.slice(0, 8) + ".md";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
</script>
<template>
  <div class="reports">
    <Teleport to="#report-actions"
      ><button class="primary-action" :disabled="busy" @click="startNew">
        <Glyph name="plus" :size="16" />新建报告
      </button></Teleport
    >
    <aside v-if="!wide" class="report-list">
      <div class="report-list-head">
        <strong>我的报告</strong
        ><span
          >{{ search.trim() || tab !== "全部" ? results.length + " / " : ""
          }}{{ items.length }}</span
        >
        <button
          class="plain more"
          :disabled="busy"
          title="刷新报告"
          aria-label="刷新报告"
          @click="emit('refresh')"
        >
          <Glyph name="refresh" :size="15" />
        </button>
      </div>
      <div class="report-search">
        <Glyph name="search" :size="16" /><input
          v-model="search"
          placeholder="搜索报告或会话"
        /><button
          v-if="search"
          class="plain"
          aria-label="清除搜索"
          @click="search = ''"
        >
          <Glyph name="close" :size="14" />
        </button>
      </div>
      <div class="report-tabs">
        <button
          v-for="name in labels"
          :key="name"
          class="plain"
          :aria-pressed="tab === name"
          @click="tab = name"
        >
          {{ name }}
        </button>
        <button
          class="plain report-sort"
          :title="oldest ? '切换为最新优先' : '切换为最早优先'"
          @click="oldest = !oldest"
        >
          <Glyph name="sort" :size="14" />{{ oldest ? "最早" : "最新" }}
        </button>
      </div>
      <div class="report-results" ref="list">
        <button
          v-for="r in results"
          :key="r.report_id"
          class="plain report-link"
          :title="r.topic + ' · ' + scope(r)"
          :aria-current="
            current?.report_id === r.report_id ? 'true' : undefined
          "
          @click="selected = r.report_id"
        >
          <Glyph name="report" :size="18" /><span class="report-info"
            ><b class="cut">{{ r.topic }}</b
            ><span
              ><span class="cut">{{ origin(r) }}</span
              ><time :title="displayTime(r.created_at)">{{
                displayTime(r.created_at).slice(5)
              }}</time></span
            ></span
          >
        </button>
        <p v-if="!items.length && !failed">暂无报告</p>
      </div>
    </aside>
    <article v-if="current" class="report-reader">
      <div class="reader-tools">
        <button
          class="plain more"
          :title="wide ? '显示报告列表' : '专注阅读'"
          :aria-label="wide ? '显示报告列表' : '专注阅读'"
          @click="wide = !wide"
        >
          <Glyph :name="wide ? 'shrink' : 'expand'" :size="16" />
        </button>
        <div class="view-switch">
          <button class="plain" :aria-pressed="!raw" @click="raw = false">
            阅读</button
          ><button class="plain" :aria-pressed="raw" @click="raw = true">
            Markdown
          </button>
        </div>
        <el-dropdown
          v-if="!raw && (headings.length || current.sources.length)"
          trigger="click"
          placement="bottom-start"
          @command="jump"
        >
          <button class="plain toc">
            <Glyph name="list" :size="16" />目录
          </button>
          <template #dropdown
            ><el-dropdown-menu>
              <el-dropdown-item
                v-for="(h, i) in headings"
                :key="i"
                :command="i"
                >{{ h.text }}</el-dropdown-item
              >
              <el-dropdown-item
                v-if="current.sources.length"
                :command="headings.length"
                >参考来源</el-dropdown-item
              >
            </el-dropdown-menu></template
          ></el-dropdown
        >
        <span class="bar-space" />
        <button
          class="plain more"
          title="复制 Markdown"
          aria-label="复制 Markdown"
          @click="copy"
        >
          <Glyph name="copy" :size="16" />
        </button>
        <button
          class="plain tool"
          :disabled="busy"
          @click="emit('download', current.report_id)"
        >
          <Glyph name="download" :size="16" />下载 Markdown
        </button>
      </div>
      <div class="paper-scroll" ref="paper">
        <div class="paper">
          <p v-if="failed" class="report-warning">
            报告列表同步失败，请刷新后核对。
          </p>
          <div v-for="w in current.warnings" :key="w" class="report-warning">
            {{ warning(w) }}
          </div>
          <pre v-if="raw" class="report-raw">{{ current.markdown }}</pre>
          <template v-else>
            <h1>{{ current.topic }}</h1>
            <div class="report-meta">
              <span
                ><Glyph name="history" :size="15" />生成于
                {{ displayTime(current.created_at) }}</span
              >
              <button
                v-if="current.sources.length"
                class="plain"
                @click="jump(headings.length)"
              >
                <Glyph name="file" :size="15" />{{ current.sources.length }}
                条引用
              </button>
            </div>
            <div class="report-origin">
              <Glyph
                :name="current.source_id ? 'chat' : 'folder'"
                :size="16"
              />{{ scope(current) }}
            </div>
            <div class="report-body">
              <template v-for="(line, i) in visibleBlocks" :key="i">
                <h3 v-if="line.heading">{{ line.text }}</h3>
                <template v-else-if="line.task">
                  <div
                    v-if="!visibleBlocks[i - 1]?.task"
                    class="report-task task-head"
                  >
                    <span>事项</span><span>负责人</span><span>地点 / 渠道</span
                    ><span>截止时间</span><span>状态</span>
                  </div>
                  <div class="report-task">
                    <span class="rt-name"
                      >{{ line.task.title
                      }}<template v-for="(s, j) in line.parts" :key="j"
                        ><button
                          v-if="s.ref"
                          class="plain source-no"
                          :title="'定位引用 ' + s.ref.ref"
                          @click="references?.show(s.ref)"
                        >
                          {{ s.ref.ref }}</button
                        ><template v-else>{{ s.text }}</template></template
                      ></span
                    >
                    <span class="rt-owner">{{ line.task.assignee }}</span><span
                      class="rt-location"
                      >{{ line.task.location }}</span
                    ><span class="rt-due">{{ line.task.due }}</span
                    ><span class="rt-state" :data-status="line.task.status">{{
                      line.task.status
                    }}</span>
                  </div></template
                >
                <p
                  v-else
                  :class="{
                    bullet: line.bullet,
                    extent: line.text.startsWith('消息范围：'),
                  }"
                >
                  <template v-for="(s, j) in line.parts" :key="j"
                    ><button
                      v-if="s.ref"
                      class="plain source-no"
                      :title="'定位引用 ' + s.ref.ref"
                      @click="references?.show(s.ref)"
                    >
                      {{ s.ref.ref }}</button
                    ><template v-else>{{ s.text }}</template></template
                  >
                </p>
                <button
                  v-if="
                    pendingRows.length > 5 &&
                    line ===
                      pendingRows[showAllPending ? pendingRows.length - 1 : 4]
                  "
                  class="plain tool"
                  :aria-expanded="showAllPending"
                  @click="showAllPending = !showAllPending"
                >
                  {{
                    showAllPending
                      ? "收起待核实事项"
                      : `展开其余 ${pendingRows.length - 5} 项`
                  }}
                </button>
              </template>
            </div>
            <template v-if="current.sources.length"
              ><h3>参考来源</h3>
              <Sources
                ref="references"
                :key="current.report_id"
                :items="current.sources"
            /></template>
          </template>
        </div>
      </div>
    </article>
    <div v-else class="reports-empty">
      <Glyph name="report" :size="32" />
      <template v-if="failed"
        ><strong>暂时无法获取报告</strong
        ><button class="plain tool" @click="emit('refresh')">
          重试
        </button></template
      >
      <template v-else-if="items.length"
        ><strong>没有匹配的报告</strong
        ><button class="plain tool" @click="reset">清空筛选</button></template
      >
      <template v-else
        ><h2>创建第一份报告</h2>
        <p>从聊天记录或已上传的资料生成报告，保留可核对的引用。</p>
        <button class="plain tool" :disabled="busy" @click="startNew">
          <Glyph name="plus" :size="16" />选择资料来源
        </button></template
      >
    </div>
    <el-dialog
      v-model="open"
      title="新建报告"
      width="550px"
      class="report-modal"
      :close-on-click-modal="false"
      :close-on-press-escape="!busy"
      :show-close="!busy"
      destroy-on-close
    >
      <form @submit.prevent="generate">
        <fieldset :disabled="busy" class="report-form">
          <label
            >报告主题<input
              type="text"
              placeholder="输入报告主题"
              v-model="topic"
              maxlength="200"
          /></label>
          <label
            >资料来源<select
              v-model="source"
              aria-label="报告来源"
              @change="resetRange"
            >
              <option value="">普通附件</option>
              <option
                v-for="g in groups"
                :key="g.source_id"
                :value="g.source_id"
              >
                {{ sourceLabel(g, groups) }}
              </option>
            </select></label
          >
          <template v-if="source">
            <div class="report-dates">
              <label
                >开始时间（含）<input
                  v-model="start"
                  type="datetime-local"
                  aria-label="报告开始时间"
                  @input="emit('reset')"
              /></label>
              <label
                >结束时间（不含）<input
                  v-model="end"
                  type="datetime-local"
                  aria-label="报告结束时间"
                  @input="emit('reset')"
              /></label>
            </div>
            <p v-if="invalid" class="report-warning">
              结束时间必须晚于开始时间。
            </p>
            <p v-else>
              摘要和报告仅使用所选会话的消息。按北京时间筛选，时间可留空。
            </p>
            <button
              type="button"
              class="plain tool"
              :disabled="invalid || busy"
              @click="analyze"
            >
              <Glyph name="chat" :size="16" />{{
                pending === "summary" ? "正在汇总…" : "生成会话摘要"
              }}
            </button>
            <div v-if="analysis?.source_id === source" class="analysis-result">
              <b>聊天摘要</b
              ><el-button text size="small" @click="exportSummary"
                ><Glyph name="download" :size="14" />下载摘要</el-button
              >
              <p>{{ analysis.summary }}</p>
              <p>关键词：{{ analysis.keywords.join("、") }}</p>
              <ul v-if="analysis.key_points.length">
                <li v-for="(point, i) in analysis.key_points" :key="i">
                  {{ point }}
                </li>
              </ul>
            </div>
          </template>
          <template v-else
            ><p>从当前知识库的附件检索与主题相关的资料。</p>
            <label v-if="!cloudRag" class="report-network"
              ><input
                type="checkbox"
                v-model="hybrid"
              />联合网络检索（示例来源）</label
            ></template
          >
          <p v-if="cloudRag" class="report-warning">
            授权智能处理后，生成报告时会将所选范围内的消息或资料及报告主题发送至云端大模型服务。请仅使用已授权的脱敏内容。
          </p>
        </fieldset>
        <div class="report-submit">
          <button
            type="button"
            class="plain tool"
            :disabled="busy"
            @click="open = false"
          >
            取消</button
          ><button
            class="primary-action"
            :disabled="busy || invalid || !topic.trim()"
          >
            {{ pending === "generate" ? "生成中…" : "生成报告" }}
          </button>
        </div>
      </form>
    </el-dialog>
  </div>
</template>
<style>
#report-actions {
  margin-left: auto;
}
.workbody.reportspace:not(.taskspace) {
  display: flex;
  flex-direction: column;
  padding: 0;
}
.reportspace > .inbox > .panel {
  border-radius: 0;
  margin: 0;
  padding: 6px 18px;
  font-size: 13px;
  border-bottom: 1px solid var(--line);
}
.reports {
  flex: 1;
  min-height: 340px;
  display: flex;
  font-size: 14px;
}
.report-list,
.report-reader,
.report-info,
.reports-empty {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.report-list {
  width: clamp(258px, 23vw, 340px);
  border-right: 1px solid var(--line);
  flex: none;
}
.report-list-head,
.report-search,
.report-tabs,
.report-info > span,
.reader-tools,
.view-switch,
.report-meta,
.report-meta span,
.report-origin,
.report-submit,
.report-dates {
  display: flex;
  align-items: center;
  gap: 10px;
}
.report-list-head,
.reader-tools {
  min-height: 55px;
  padding: 0 18px;
}
.report-list-head span,
.report-info > span,
.report-tabs,
.report-meta,
.report-origin,
.report-form p {
  font-size: 13px;
  color: var(--muted);
}
.report-list-head button,
.report-sort {
  margin-left: auto;
}
.report-search {
  height: 33px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  margin: 0 16px 10px;
  padding: 0 9px;
  color: var(--muted);
  gap: 7px;
}
.report-search:focus-within {
  border-color: var(--accent);
}
.report-search input {
  background: none;
  outline: none;
  border: 0;
  min-width: 0;
  flex: 1;
  font-size: 14px;
}
.report-tabs {
  padding: 0 16px;
  gap: 17px;
  border-bottom: 1px solid var(--line);
  height: 38px;
}
.report-tabs button {
  border-radius: 0;
  height: 100%;
  padding: 0 3px;
}
.report-tabs [aria-pressed="true"] {
  font-weight: 600;
  color: var(--dark);
  border-bottom: 2px solid var(--dark);
}
.report-results,
.paper-scroll {
  overflow: auto;
  flex: 1;
  scrollbar-width: thin;
  overscroll-behavior: contain;
}
.report-results p {
  padding: 0 18px;
}
.report-results .report-link {
  width: 100%;
  padding: 14px 17px;
  border-bottom: 1px solid #eeeef1;
  gap: 10px;
  align-items: flex-start;
  text-align: left;
  border-radius: 0;
}
.report-link svg {
  color: var(--muted);
  margin-top: 1px;
}
.report-link[aria-current] {
  border-left: 3px solid var(--accent);
  padding-left: 14px;
  background: #f2f2f8;
}
.report-link[aria-current] svg {
  color: #696fab;
}
.report-info {
  flex: 1;
  gap: 5px;
}
.report-info b {
  font-size: 14px;
  font-weight: 500;
}
.report-link[aria-current] b {
  font-weight: 600;
}
.report-info > span {
  font-size: 12px;
  justify-content: space-between;
}
.report-info time {
  color: var(--quiet);
}
.report-reader {
  flex: 1;
  min-height: 0;
  border: 0;
  padding: 0;
  margin: 0;
}
.reader-tools {
  border-bottom: 1px solid var(--line);
  padding: 0 20px;
  color: var(--muted);
  gap: 14px;
}
.bar-space {
  flex: 1;
}
.reader-tools .el-dropdown {
  color: var(--muted);
}
.reader-tools .tool {
  color: var(--ink);
  height: 31px;
  font-size: 13px;
  padding: 0 10px;
}
.view-switch {
  background: #f1f1f3;
  border: 1px solid var(--line);
  border-radius: 6px;
  gap: 2px;
  padding: 2px;
}
.view-switch button {
  height: 25px;
  padding: 0 10px;
  font-size: 13px;
  border-radius: 4px;
}
.view-switch button[aria-pressed="true"] {
  color: var(--dark);
  background: white;
  font-weight: 500;
}
.reader-tools .toc {
  padding: 5px 6px;
  font-size: 13px;
}
.paper {
  max-width: 835px;
  margin: 0 auto;
  padding: 32px clamp(26px, 3.3vw, 58px) 72px;
  color: var(--ink);
  overflow-wrap: anywhere;
}
.paper h1 {
  font-size: 26px;
  font-weight: 650;
  line-height: 1.45;
  margin: 0 0 14px;
  color: var(--dark);
}
.report-meta {
  gap: 18px;
  flex-wrap: wrap;
  margin-bottom: 9px;
}
.report-origin,
.report-meta span {
  gap: 7px;
}
.report-origin {
  padding-bottom: 21px;
  border-bottom: 1px solid var(--line);
}
.paper h3 {
  font-size: 17px;
  color: var(--dark);
  font-weight: 600;
  margin: 25px 0 10px;
  scroll-margin-top: 18px;
}
.report-body p {
  font-size: 15px;
  color: var(--ink);
  line-height: 1.85;
  margin: 8px 0;
}
.report-body .bullet {
  position: relative;
  padding-left: 18px;
}
.bullet:before {
  content: "";
  width: 5px;
  height: 5px;
  background: #838391;
  border-radius: 50%;
  position: absolute;
  top: 11px;
  left: 2px;
}
.report-body .extent {
  font-size: 13px;
  color: var(--muted);
  margin-top: 15px;
}
.paper .source-no {
  display: inline-flex;
  justify-content: center;
  align-items: center;
  border-radius: 4px;
  min-width: 20px;
  height: 20px;
  font-size: 12px;
  background: #ececf8;
  color: #5e6396;
  padding: 0 4px;
  font-weight: 600;
}
.report-body .source-no {
  margin: 0 3px;
  vertical-align: 1px;
}
.report-raw {
  font:
    14px/1.85 Consolas,
    "Microsoft YaHei",
    monospace;
  margin: 0;
  white-space: pre-wrap;
}
.reports-empty {
  flex: 1;
  align-items: center;
  justify-content: center;
  gap: 14px;
  padding: 22px;
  text-align: center;
}
.reports-empty svg {
  color: var(--muted);
}
.reports-empty h2 {
  font-size: 19px;
}
.reports-empty p {
  margin: 0;
}
.report-modal .el-dialog__body {
  max-height: 66vh;
  overflow: auto;
}
.report-form {
  border: 0;
  margin: 0;
  padding: 0;
  min-width: 0;
}
.report-form label {
  font-size: 14px;
  margin: 0 0 15px;
}
.report-form input:not([type="checkbox"]),
.report-form select {
  display: block;
  border: 1px solid var(--line);
  padding: 0 10px;
  height: 36px;
  border-radius: var(--radius);
  margin-top: 7px;
  width: 100%;
  background: white;
  color: var(--ink);
}
.report-form p {
  margin: 6px 0 12px;
}
.report-form .report-network {
  font-size: 13px;
  margin: 0;
}
.report-network input {
  accent-color: var(--dark);
  vertical-align: middle;
}
.report-dates label {
  flex: 1;
  min-width: 0;
  margin: 0 0 5px;
}
.report-submit {
  padding-top: 14px;
  margin-top: 16px;
  border-top: 1px solid var(--line);
  justify-content: flex-end;
  position: sticky;
  bottom: 0;
  background: white;
}
.report-form .analysis-result {
  padding: 12px 15px;
  background: var(--soft);
  border-left: 2px solid var(--accent);
  margin-top: 12px;
  overflow-wrap: anywhere;
}
.report-form .analysis-result ul {
  padding-left: 18px;
  margin-bottom: 0;
}
.report-warning,
.report-form .report-warning {
  font-size: 13px;
  color: #90501d;
  background: #fff7ec;
  padding: 9px 13px;
  margin: 0 0 16px;
}
@media (max-width: 1120px) {
  .reader-tools {
    padding: 0 12px;
    gap: 7px;
  }
  .report-list {
    width: 250px;
  }
  .report-tabs {
    gap: 12px;
  }
  .paper {
    padding: 22px 24px 54px;
  }
  .paper h1 {
    font-size: 23px;
  }
  .report-body p {
    font-size: 14px;
  }
  .paper h3 {
    margin: 19px 0 9px;
    font-size: 16px;
  }
  .report-results .report-link {
    padding-block: 12px;
  }
}

.paper-scroll {
  container-type: inline-size;
}
.report-task {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 12% 16% 127px 67px;
  align-items: center;
  gap: 9px;
  padding: 11px 9px;
  border-bottom: 1px solid var(--line);
  font-size: 13px;
}
.report-task.task-head {
  font-size: 12px;
  color: var(--muted);
  background: var(--soft);
  padding-block: 7px;
}
.rt-name {
  font-weight: 500;
  font-size: 14px;
}
.rt-name .source-no {
  margin-left: 7px;
}
.rt-owner,
.rt-location,
.rt-due {
  color: var(--muted);
}
.rt-due {
  white-space: nowrap;
}
.rt-state {
  display: flex;
  align-items: center;
  gap: 6px;
}
.rt-state:before {
  content: "";
  width: 7px;
  height: 7px;
  background: #c49248;
  border-radius: 50%;
}
.rt-state[data-status="已完成"]:before {
  background: var(--green);
}
.rt-state[data-status="已取消"]:before {
  background: var(--quiet);
}
@container (max-width:700px) {
  .report-task.task-head {
    display: none;
  }
  .report-task {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 15px;
    padding: 9px 0;
  }
  .rt-name {
    width: 100%;
  }
  .rt-owner:before {
    content: "负责人 · ";
  }
  .rt-location:before {
    content: "地点 · ";
  }
  .rt-due:before {
    content: "截止 · ";
  }
  .rt-state {
    margin-left: auto;
  }
}
.report-modal .el-dialog__body {
  scrollbar-width: thin;
}
.report-modal .el-dialog__header {
  font-weight: 600;
}
.report-modal.el-dialog {
  padding: 22px 24px;
  border-radius: 8px;
}
.report-form .analysis-result {
  max-height: 22vh;
  overflow: auto;
  scrollbar-width: thin;
}
@media (max-height: 720px) {
  .report-modal.el-dialog {
    margin-top: 5vh;
  }
  .report-modal .el-dialog__body {
    max-height: 72vh;
  }
}
</style>
