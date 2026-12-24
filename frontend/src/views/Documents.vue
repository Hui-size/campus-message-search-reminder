<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import type { Model } from "../api";
import { displayTime, type Source } from "../api/inbox";
import Glyph from "../components/Glyph.vue";
type Doc = Model["Document"];
const props = defineProps<{
  docs: Doc[];
  groups: Source[];
  busy: boolean;
  failed: boolean;
  analysis?: Model["Analysis"];
  tracking: string[];
}>();
const emit = defineEmits<{
  upload: [File[]];
  refresh: [];
  retry: [Doc];
  analyze: [Doc];
  remove: [Doc];
}>();
const labels = {
  pending: "等待处理",
  parsing: "解析中",
  indexing: "索引中",
  ready: "可用",
  failed: "处理失败",
  deleting: "删除中",
  delete_failed: "删除失败",
};
const tabs = ["全部", "文档", "聊天记录", "异常"];
const sortOptions = ["最近上传", "名称排序", "大小优先", "最近更新"];
const tab = ref("全部"),
  query = ref(""),
  sort = ref(sortOptions[0]),
  format = ref(""),
  status = ref("");
const active = ref(""),
  picker = ref<HTMLInputElement>(),
  pending = ref(""),
  dragging = ref(false);
const scroll = ref<HTMLElement>();
watch([query, tab, status, format, sort], () => scroll.value?.scrollTo(0, 0));
const sourceMap = computed(() => {
  const sources = new Map<string, Source>();
  for (const group of props.groups)
    for (const id of group.doc_ids ?? []) sources.set(id, group);
  return sources;
});
function source(d: Doc) {
  return sourceMap.value.get(d.doc_id);
}
function kind(d: Doc) {
  if (source(d)) return "聊天记录";
  const ext = d.filename.split(".").pop()?.toLowerCase();
  return ext === "md" ? "Markdown" : ext === "pdf" ? "PDF" : "TXT";
}
function icon(d: Doc) {
  switch (kind(d)) {
    case "聊天记录":
      return "chat";
    case "PDF":
      return "pdf";
    case "Markdown":
      return "markdown";
    default:
      return "file";
  }
}
function size(bytes: number) {
  if (bytes < 1024) return bytes + " B";
  return bytes < 1048576
    ? (bytes / 1024).toFixed(1) + " KB"
    : (bytes / 1048576).toFixed(1) + " MB";
}
function category(d: Doc) {
  if (d.status === "failed" || d.status === "delete_failed") return "异常";
  return d.status === "ready" ? "可用" : "处理中";
}
function matches(d: Doc, name: string) {
  if (name === "全部") return true;
  if (name === "异常") return category(d) === "异常";
  return name === "聊天记录" ? !!source(d) : !source(d);
}
const counts = computed(() =>
  tabs.map((t) => props.docs.filter((d) => matches(d, t)).length),
);
const visible = computed(() => {
  const term = query.value.trim().toLowerCase();
  return props.docs
    .filter(
      (d) =>
        matches(d, tab.value) &&
        (!format.value || kind(d) === format.value) &&
        (!status.value || category(d) === status.value) &&
        [d.filename, source(d)?.name].some((v) =>
          v?.toLowerCase().includes(term),
        ),
    )
    .sort((a, b) => {
      switch (sort.value) {
        case "名称排序":
          return a.filename.localeCompare(b.filename, "zh-CN", {
            numeric: true,
          });
        case "大小优先":
          return b.size_bytes - a.size_bytes;
        case "最近更新":
          return Date.parse(b.updated_at) - Date.parse(a.updated_at);
        default:
          return Date.parse(b.created_at) - Date.parse(a.created_at);
      }
    });
});
const current = computed(() =>
  visible.value.find((d) => d.doc_id === active.value),
);
const result = computed(() => {
  const d = current.value,
    a = props.analysis;
  if (!a || !d || d.status !== "ready" || a.kb_id !== d.kb_id) return;
  if (
    a.doc_id === d.doc_id ||
    (a.source_id && a.source_id === source(d)?.source_id)
  )
    return a;
});
const total = computed(() =>
  size(visible.value.reduce((sum, d) => sum + d.size_bytes, 0)),
);
watch(visible, (list) => {
  if (!list.some((d) => d.doc_id === active.value)) active.value = "";
});
watch(
  () => props.busy,
  (busy) => {
    if (!busy) pending.value = "";
  },
);
function open(d: Doc) {
  active.value = d.doc_id;
}
function analyze(d: Doc) {
  open(d);
  pending.value = d.doc_id;
  emit("analyze", d);
}
function clear() {
  format.value = status.value = query.value = "";
  tab.value = "全部";
}
function upload(files: FileList | null | undefined) {
  dragging.value = false;
  if (!files?.length) return;
  if (props.busy) {
    ElMessage.info("请等待当前操作完成后再上传");
    return;
  }
  const valid = Array.from(files).filter(
    (f) => /\.(txt|md|pdf)$/i.test(f.name) && f.size <= 20 * 1024 * 1024,
  );
  if (valid.length !== files.length)
    ElMessage.warning("已跳过格式不支持或超过 20 MiB 的文件");
  if (valid.length) {
    scroll.value?.scrollTo(0, 0);
    clear();
    sort.value = sortOptions[0];
    active.value = "";
    pending.value = "upload";
    emit("upload", valid);
  }
}
function pick() {
  upload(picker.value?.files);
  if (picker.value) picker.value.value = "";
}
</script>
<template>
  <section
    class="doc-library"
    @keydown.esc="active = ''"
    @dragover.prevent="dragging = !busy"
    @drop.prevent="upload($event.dataTransfer?.files)"
  >
    <Teleport to="#document-actions"
      ><button class="primary-action" :disabled="busy" @click="picker?.click()">
        <Glyph name="upload" :size="16" />{{
          pending === "upload" ? "上传中…" : "上传资料"
        }}
      </button></Teleport
    >
    <input
      hidden
      type="file"
      ref="picker"
      aria-label="上传资料文件"
      multiple
      accept=".txt,.md,.pdf"
      :disabled="busy"
      @change="pick"
    />
    <div class="task-tabs doc-tabs" aria-label="资料分类">
      <button
        class="plain"
        v-for="(item, i) in tabs"
        :key="item"
        :aria-pressed="tab === item"
        @click="
          tab = item;
          format = status = '';
        "
      >
        {{ item }} {{ counts[i] }}
      </button>
    </div>
    <div class="doc-tools">
      <div class="doc-query">
        <Glyph name="search" :size="16" /><input
          v-model="query"
          placeholder="搜索文件或会话"
          aria-label="搜索文件或会话"
        /><button
          class="plain"
          v-if="query"
          aria-label="清除搜索"
          @click="query = ''"
        >
          <Glyph name="close" :size="14" />
        </button>
      </div>
      <el-popover trigger="click" placement="bottom-start" :width="202">
        <template #reference
          ><button class="plain tool" :class="{ active: format || status }">
            <Glyph name="filter" :size="16" />筛选{{
              Number(!!format) + Number(!!status) || ""
            }}
          </button></template
        >
        <div class="doc-filter">
          <label
            >类型<select v-model="format">
              <option value="">全部类型</option>
              <option
                v-for="v in ['PDF', 'Markdown', 'TXT', '聊天记录']"
                :key="v"
              >
                {{ v }}
              </option>
            </select></label
          >
          <label
            >状态<select v-model="status">
              <option value="">全部状态</option>
              <option v-for="v in ['可用', '处理中', '异常']" :key="v">
                {{ v }}
              </option>
            </select></label
          >
          <button class="plain tool" @click="status = format = ''">
            重置筛选
          </button>
        </div></el-popover
      >
      <el-dropdown
        trigger="click"
        placement="bottom-start"
        @command="(v: string) => (sort = v)"
      >
        <button class="plain tool">
          <Glyph name="sort" :size="16" />{{ sort }}
        </button>
        <template #dropdown
          ><el-dropdown-menu
            ><el-dropdown-item v-for="v in sortOptions" :key="v" :command="v"
              >{{ v }} {{ sort === v ? "✓" : "" }}</el-dropdown-item
            ></el-dropdown-menu
          ></template
        ></el-dropdown
      >
      <button
        class="plain doc-refresh"
        :disabled="busy"
        @click="emit('refresh')"
        aria-label="刷新状态"
        title="刷新状态"
      >
        <Glyph name="refresh" :size="16" /><span>刷新状态</span>
      </button>
    </div>
    <div class="doc-notice" v-if="failed">资料同步失败，请刷新状态重试。</div>
    <div class="doc-body" :class="{ inspecting: current }">
      <div class="doc-scroll" ref="scroll">
        <div class="doc-grid doc-heading">
          <span>名称</span><span class="doc-kind">类型</span><span>状态</span
          ><span class="doc-size">大小</span
          ><span class="doc-time">上传时间</span
          ><span class="doc-act">操作</span>
        </div>
        <article
          v-for="d in visible"
          :key="d.doc_id"
          class="doc-row doc-grid"
          :class="{ chosen: active === d.doc_id }"
          @click="open(d)"
        >
          <button
            class="plain doc-name"
            :title="d.filename"
            @click.stop="open(d)"
          >
            <Glyph :name="icon(d)" :size="20" :class="icon(d)" /><span
              class="cut"
              >{{ d.filename }}</span
            >
          </button>
          <span class="doc-kind"
            ><span :class="icon(d)">{{ kind(d) }}</span></span
          >
          <span
            class="doc-state"
            :data-state="category(d)"
            :title="d.error_message || labels[d.status]"
            ><i />{{ labels[d.status] }}</span
          >
          <span class="doc-size">{{ size(d.size_bytes) }}</span>
          <span class="doc-time">{{ displayTime(d.created_at) }}</span>
          <div class="doc-act" @click.stop>
            <button
              v-if="d.status === 'ready'"
              class="plain run-doc"
              :disabled="busy"
              @click="analyze(d)"
            >
              {{ source(d) ? "聊天摘要" : "分析" }}
            </button>
            <button
              v-else-if="d.status === 'failed'"
              class="plain run-doc"
              :disabled="busy"
              @click="emit('retry', d)"
            >
              重试
            </button>
            <el-dropdown trigger="click" placement="bottom-end"
              ><button class="plain more" aria-label="更多操作">
                <Glyph name="more" />
              </button>
              <template #dropdown
                ><el-dropdown-menu>
                  <el-dropdown-item @click="open(d)">查看详情</el-dropdown-item>
                  <el-dropdown-item
                    :disabled="busy || d.status === 'deleting'"
                    @click="emit('remove', d)"
                    >删除</el-dropdown-item
                  >
                </el-dropdown-menu></template
              ></el-dropdown
            >
          </div>
        </article>
        <div v-if="!visible.length" class="doc-empty">
          <Glyph name="folder" :size="32" />
          <template v-if="!docs.length"
            >{{
              failed
                ? "暂时无法获取资料"
                : busy
                  ? "正在加载资料…"
                  : "此知识库暂无资料"
            }}<button
              v-if="!busy && !failed"
              class="plain tool"
              @click="picker?.click()"
            >
              选择文件
            </button></template
          >
          <template v-else
            ><span>没有匹配的资料</span
            ><button class="plain tool" @click="clear">
              清空筛选
            </button></template
          >
        </div>
        <div v-else class="doc-tally">
          {{ visible.length }} 项<span>{{ total }}</span>
        </div>
      </div>
      <section
        v-if="current"
        :key="current.doc_id"
        class="doc-detail"
        aria-label="资料详情"
      >
        <div class="doc-title">
          <strong>资料详情</strong
          ><button
            class="plain more"
            aria-label="关闭资料详情"
            @click="active = ''"
          >
            <Glyph name="close" />
          </button>
        </div>
        <div class="doc-content">
          <h3>
            <Glyph :name="icon(current)" :class="icon(current)" :size="23" />{{
              current.filename
            }}
          </h3>
          <dl>
            <dt>类型</dt>
            <dd>{{ kind(current) }}</dd>
            <template v-if="source(current)"
              ><dt>所属会话</dt>
              <dd>{{ source(current)?.name }}</dd></template
            >
            <dt>处理状态</dt>
            <dd>
              {{ labels[current.status]
              }}{{
                tracking.includes(current.doc_id) &&
                category(current) === "处理中"
                  ? " · 自动更新"
                  : ""
              }}
            </dd>
            <dt>文件大小</dt>
            <dd>{{ size(current.size_bytes) }}</dd>
            <dt>上传时间</dt>
            <dd>{{ displayTime(current.created_at) }}</dd>
            <dt>更新时间</dt>
            <dd>{{ displayTime(current.updated_at) }}</dd>
          </dl>
          <p v-if="current.error_message" class="error-text">
            {{ current.error_message }}
          </p>
          <p v-if="source(current)">聊天摘要覆盖所属会话中的全部已导入消息。</p>
          <div class="doc-buttons">
            <button
              class="plain tool"
              v-if="current.status === 'ready'"
              :disabled="busy"
              @click="analyze(current)"
            >
              {{
                pending === current.doc_id
                  ? "分析中…"
                  : source(current)
                    ? "生成聊天摘要"
                    : result
                      ? "重新分析"
                      : "分析文档"
              }}
            </button>
            <button
              class="plain tool"
              v-if="current.status === 'failed'"
              :disabled="busy"
              @click="emit('retry', current)"
            >
              重试
            </button>
            <button
              class="plain"
              :disabled="busy || current.status === 'deleting'"
              @click="emit('remove', current)"
            >
              <Glyph name="trash" :size="15" />删除
            </button>
          </div>
          <div class="analysis-result" v-if="result">
            <strong>摘要</strong>
            <p>{{ result.summary }}</p>
            <template v-if="result.keywords.length"
              ><strong>关键词</strong>
              <div class="doc-keys">
                <span v-for="word in result.keywords" :key="word">{{
                  word
                }}</span>
              </div></template
            >
            <template v-if="result.key_points.length"
              ><strong>要点</strong>
              <ul>
                <li v-for="(point, i) in result.key_points" :key="i">
                  {{ point }}
                </li>
              </ul></template
            >
          </div>
        </div>
      </section>
    </div>
    <div class="doc-note">
      <Glyph name="upload" :size="15" />可拖入 TXT、Markdown 或 PDF
      文件，单份不超过 20 MiB
    </div>
    <div v-if="dragging" class="doc-drop" @dragleave="dragging = false">
      松开以上传到当前知识库
    </div>
  </section>
</template>
<style>
#document-actions {
  margin-left: auto;
}
.workbody.docspace:not(.taskspace) {
  display: flex;
  flex-direction: column;
  padding: 0;
}
.docspace > .inbox > .panel,
.docspace .panel.notice {
  border-radius: 0;
  margin: 0;
  padding: 6px 18px;
  font-size: 13px;
  border-bottom: 1px solid var(--line);
}
.doc-library {
  position: relative;
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 335px;
  font-size: 14px;
}
.doc-library .doc-tabs {
  font-size: 15px;
  flex: none;
}
.doc-tools,
.doc-query,
.doc-refresh,
.doc-act,
.doc-title,
.doc-buttons,
.doc-content h3,
.doc-note,
.doc-tally,
.doc-state {
  display: flex;
  align-items: center;
  gap: 10px;
}
.doc-tools {
  min-height: 63px;
  padding: 0 var(--gutter);
  border-bottom: 1px solid var(--line);
}
.doc-tools .el-dropdown {
  color: var(--ink);
  font-size: 14px;
}
.doc-query {
  height: 34px;
  width: clamp(180px, 23vw, 320px);
  padding: 0 10px;
  gap: 7px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  color: var(--muted);
}
.doc-query:focus-within {
  border-color: var(--accent);
}
.doc-query input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: 0;
  color: var(--ink);
}
.doc-refresh {
  margin-left: auto;
  padding: 6px 4px;
  color: var(--muted);
  gap: 6px;
}
.doc-filter label {
  margin: 0 0 12px;
}
.doc-filter select {
  display: block;
  margin-top: 6px;
  padding: 5px;
  background: white;
  border: 1px solid var(--line);
  border-radius: 5px;
  width: 100%;
}
.doc-body {
  display: flex;
  flex: 1;
  min-height: 0;
  position: relative;
}
.doc-scroll,
.doc-content {
  min-width: 0;
  flex: 1;
  overflow: auto;
  scrollbar-width: thin;
}
.doc-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 13% 13% 11% 18% 100px;
  gap: 6px;
  padding: 0 var(--gutter);
  align-items: center;
}
.doc-heading {
  position: sticky;
  top: 0;
  z-index: 1;
  height: 40px;
  background: var(--soft);
  font-size: 13px;
  color: var(--muted);
  border-bottom: 1px solid var(--line);
}
.doc-act {
  justify-content: flex-end;
  gap: 5px;
}
.doc-heading .doc-act {
  padding-right: 8px;
}
.doc-row {
  height: 51px;
  border: 0;
  border-bottom: 1px solid #ededf1;
  margin: 0;
  cursor: pointer;
}
.doc-row:hover {
  background: #fafafb;
}
.doc-row.chosen {
  background: #f2f2f8;
  border-left: 3px solid var(--accent);
  padding-left: calc(var(--gutter) - 3px);
}
.doc-row .doc-name {
  gap: 10px;
  justify-content: flex-start;
  min-width: 0;
  text-align: left;
  height: 100%;
  font-weight: 500;
}
.doc-row .doc-name:hover:not(:disabled) {
  background: transparent;
}
.doc-size,
.doc-time,
.doc-act,
.doc-tally,
.doc-note {
  color: var(--muted);
  font-size: 13px;
  font-weight: 400;
}
.doc-library .pdf {
  color: #b05048;
}
.doc-library .markdown {
  color: #506a9f;
}
.doc-library .chat {
  color: #71679a;
}
.doc-library .file {
  color: #666978;
}
.doc-kind span,
.doc-keys span {
  display: inline-block;
  border-radius: 4px;
  font-size: 12px;
  background: #f3f3f5;
  padding: 2px 7px;
}
.doc-kind .pdf {
  background: #fcf0ef;
}
.doc-kind .markdown {
  background: #eef3fa;
}
.doc-kind .chat {
  background: #f2eff9;
}
.doc-state {
  gap: 7px;
  font-size: 13px;
}
.doc-state i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #d29845;
}
.doc-state[data-state="可用"] i {
  background: var(--green);
}
.doc-state[data-state="异常"] i {
  background: var(--red);
}
.doc-state[data-state="异常"],
.doc-content .error-text,
.doc-notice {
  color: var(--red);
}
.doc-act .run-doc {
  padding: 4px 7px;
}
.doc-act .more {
  color: var(--muted);
}
.doc-tally {
  padding: 14px var(--gutter);
  font-size: 13px;
}
.doc-tally span {
  border-left: 1px solid var(--line);
  padding-left: 10px;
}
.doc-note,
.doc-notice {
  padding: 9px var(--gutter);
  font-size: 12px;
}
.doc-note {
  border-top: 1px solid var(--line);
}
.doc-drop,
.doc-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--muted);
  flex-direction: column;
  gap: 14px;
}
.doc-drop {
  position: absolute;
  inset: 4px;
  z-index: 5;
  border: 1px dashed var(--accent);
  background: #fafafded;
  font-size: 16px;
}
.doc-empty {
  height: calc(100% - 40px);
}
.doc-detail {
  width: 35%;
  min-width: 340px;
  border-left: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  background: white;
}
.doc-title {
  justify-content: space-between;
  padding: 0 16px;
  height: 40px;
  border-bottom: 1px solid var(--line);
}
.doc-content {
  padding: 20px;
  overflow-wrap: anywhere;
}
.doc-content h3 {
  margin: 0 0 18px;
  font-size: 16px;
}
.doc-content dl {
  display: grid;
  grid-template-columns: 80px 1fr;
  gap: 10px;
  margin: 0 0 20px;
  font-size: 13px;
}
.doc-content dt,
.doc-buttons .plain:last-child {
  color: var(--muted);
}
.doc-content dd {
  margin: 0;
}
.doc-buttons {
  justify-content: space-between;
}
.doc-buttons .plain:last-child:hover {
  color: var(--red);
}
.doc-content .analysis-result {
  border-top: 1px solid var(--line);
  padding-top: 17px;
  margin-top: 20px;
}
.doc-content p,
.doc-keys,
.doc-content ul {
  margin: 7px 0 16px;
}
.doc-content ul {
  padding-left: 18px;
  line-height: 1.8;
}
.doc-content p {
  white-space: pre-wrap;
}
.doc-keys {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.inspecting .doc-size,
.inspecting .doc-time {
  display: none;
}
.inspecting .doc-grid {
  grid-template-columns: minmax(0, 1fr) 100px 90px 100px;
}
@media (max-width: 1190px) {
  .doc-grid {
    grid-template-columns: minmax(0, 1fr) 90px 84px 74px 135px 92px;
  }
  .inspecting .doc-kind,
  .inspecting .doc-act {
    display: none;
  }
  .inspecting .doc-grid {
    grid-template-columns: minmax(0, 1fr) 74px;
  }
}
@media (max-width: 990px) {
  .doc-grid {
    grid-template-columns: minmax(0, 1fr) 95px 80px 96px;
  }
  .doc-size,
  .doc-time {
    display: none;
  }
  .doc-detail {
    min-width: 0;
    position: absolute;
    right: 0;
    inset-block: 0;
    z-index: 2;
    width: 56%;
  }
  .inspecting .doc-scroll {
    max-width: 44%;
  }
  .inspecting .doc-state {
    display: none;
  }
  .inspecting .doc-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 690px) {
  .doc-query {
    min-width: 0;
    flex: 1;
  }
  .doc-tools {
    gap: 6px;
  }
  .doc-tools .tool {
    padding: 0 6px;
    min-width: 0;
    font-size: 13px;
  }
  .doc-tools .tool svg,
  .doc-refresh span,
  .doc-kind {
    display: none;
  }
  .doc-grid {
    grid-template-columns: minmax(0, 1fr) 70px 28px;
  }
  .doc-act .run-doc,
  .doc-heading .doc-act,
  .inspecting .doc-scroll {
    display: none;
  }
  .doc-detail {
    width: 100%;
    min-width: 0;
    border: 0;
  }
  .doc-library .doc-tabs {
    font-size: 14px;
  }
  .doc-note {
    font-size: 11px;
  }
  .doc-row .doc-name {
    gap: 6px;
  }
  #document-actions button {
    padding: 0 7px;
    font-size: 13px;
  }
}
@media (min-width: 691px) and (max-height: 700px) {
  .doc-row {
    height: 48px;
  }
}
</style>
