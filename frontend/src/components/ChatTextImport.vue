<script setup lang="ts">
import { computed, ref, onBeforeUnmount } from "vue";
import { ElMessageBox } from "element-plus";
import { api, authorizeCloud, cloudRag, notify } from "../api";
import Glyph from "./Glyph.vue";
import type { operations } from "../api/schema";

type Rows =
  operations["previewChat"]["responses"][200]["content"]["application/json"]["data"];
const text = defineModel<string>({ required: true });
const props = defineProps<{ busy: boolean }>();
const emit = defineEmits<{
  save: [file: File];
  reviewing: [active: boolean];
}>();
const rows = ref<Rows>([]),
  pending = ref(false),
  offset = ref(0);
const bulkDate = ref(""),
  bulkTime = ref(""),
  bulkName = ref("");
const pageSize = 4;
const visible = computed(() =>
  rows.value.slice(offset.value, offset.value + pageSize),
);
const controller = new AbortController();
onBeforeUnmount(() => controller.abort());
const locked = computed(() => props.busy || pending.value);
const limit = 2 * 1024 * 1024;
function fileFrom(value: string) {
  return new File([value], "chat.txt", { type: "text/plain;charset=utf-8" });
}
function reset() {
  rows.value = [];
  offset.value = 0;
  bulkDate.value = bulkTime.value = bulkName.value = "";
  emit("reviewing", false);
}
async function preview(file: File, quick = false, assist = false) {
  if (locked.value) return;
  pending.value = true;
  emit("reviewing", true);
  try {
    if (file.size > limit) throw Error("聊天文本最多 2 MiB，请分批导入。");
    if (quick && /\.txt$/i.test(file.name)) {
      const raw = await file.text();
      // Preserve strict records and their continuation lines, including Markdown tables.
      if (
        /^\s*\d{4}-\d\d-\d\d \d\d:\d\d\s*\|/.test(raw) &&
        !controller.signal.aborted
      ) {
        emit("save", file);
        return;
      }
    }
    if (assist) {
      if (text.value.length > 4000)
        throw Error("AI 辅助每次最多 4000 个字符，请分段粘贴。");
      await ElMessageBox.confirm(
        "本次将把粘贴的聊天原文发给云端大模型，可能产生费用。请确认内容已脱敏并获授权。",
        "AI 辅助识别",
        { confirmButtonText: "同意发送", cancelButtonText: "取消" },
      );
      if (controller.signal.aborted) return;
      await authorizeCloud();
    }
    if (controller.signal.aborted) return;
    const form = new FormData();
    form.append("file", file);
    if (assist) form.append("assist", "yes");
    rows.value = await api<Rows>("/chat-preview", "POST", form, {
      signal: controller.signal,
    });
  } catch (e) {
    if (e !== "cancel" && e !== "close" && !controller.signal.aborted)
      notify(e);
  } finally {
    pending.value = false;
    if (!rows.value.length && !controller.signal.aborted)
      emit("reviewing", false);
  }
}
function pick(event: Event) {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0];
  input.value = "";
  if (file) void preview(file, true);
}
function fill() {
  for (const r of rows.value) {
    r.date ||= bulkDate.value;
    r.time ||= bulkTime.value;
    r.sender ||= bulkName.value.trim();
  }
}
function merge(index: number) {
  const row = rows.value[index],
    prev = rows.value[index - 1];
  prev.body += "\n" + (row.sender ? row.sender + "：" : "") + row.body;
  rows.value.splice(index, 1);
  if (offset.value >= rows.value.length) offset.value -= pageSize;
}
function confirm() {
  const records: string[] = [];
  for (const [i, r] of rows.value.entries()) {
    const sender = r.sender.trim(),
      body = r.body.trim();
    let problem = "";
    if (!sender || !body || !r.date || !r.time)
      problem = "请补齐发送人、日期、时间和正文";
    else if (/[|\r\n]/.test(sender) || sender.length > 255)
      problem = "请检查发送人长度和竖线";
    else if (
      /[\v\f\x1c-\x1e\x85\u2028\u2029]|\n[ \t]*\d{4}-\d\d-\d\d \d\d:\d\d[ \t]*\|/.test(
        body,
      )
    )
      problem = "正文含另一条记录或特殊换行，请分开导入";
    if (problem) {
      offset.value = Math.floor(i / pageSize) * pageSize;
      notify(Error("第 " + (i + 1) + " 条：" + problem));
      return;
    }
    records.push(r.date + " " + r.time + " | " + sender + " | " + body);
  }
  emit("save", fileFrom(records.join("\n")));
}
</script>

<template>
  <section v-if="!rows.length">
    <p>
      可直接粘贴微信、QQ聊天记录，点击导入后先校对。请仅使用已获授权的脱敏内容。
    </p>
    <el-input
      type="textarea"
      v-model="text"
      :disabled="locked"
      :rows="6"
      placeholder="张老师 2026年12月21日 上午10:00&#10;请提交项目报告。&#10;小王：收到"
    />
    <p>
      标准格式可直接导入，也可先预览<br />2026-12-21 10:00 | 张老师 |
      请提交项目报告。
    </p>
    <div class="row import-actions">
      <label class="plain file-trigger">
        <Glyph name="upload" :size="15" /> 选择文件
        <input
          aria-label="上传聊天记录"
          type="file"
          accept=".txt,.csv,.json,.xlsx"
          :disabled="locked || !!text"
          @change="pick"
        />
      </label>
      <el-button
        :disabled="locked || !text.trim()"
        @click="preview(fileFrom(text))"
        >预览校对</el-button
      >
      <el-button
        v-if="cloudRag"
        :disabled="locked || !text.trim()"
        @click="preview(fileFrom(text), false, true)"
        >AI 辅助</el-button
      >
      <el-button
        type="primary"
        :loading="pending"
        :disabled="locked || !text.trim()"
        @click="preview(fileFrom(text), true)"
        >导入文本</el-button
      >
    </div>
    <p class="hint">
      TXT、CSV、JSON 请使用 UTF-8，Excel 请用单工作表 XLSX。表头或 JSON
      字段可用“时间、发送人、正文”。文件和转换后的文本各限 2 MiB。
    </p>
  </section>
  <section v-else class="review">
    <strong>预览校对 · 共 {{ rows.length }} 条</strong>
    <p>
      请核对分条和北京时间，精确到分钟。相对日期按今天推算，缺年份按今年处理。空缺项可统一补齐。
    </p>
    <fieldset :disabled="locked">
      <div class="fields">
        <input
          aria-label="统一发送人"
          placeholder="缺失发送人"
          v-model="bulkName"
        />
        <input aria-label="统一日期" type="date" v-model="bulkDate" />
        <input aria-label="统一时间" type="time" v-model="bulkTime" />
        <button class="plain" @click="fill">补齐空项</button>
      </div>
      <div class="scroll" :key="offset">
        <article v-for="(row, i) in visible" :key="offset + i">
          <div class="row">
            <b>第 {{ offset + i + 1 }} 条</b
            ><small>{{ row.original || "原文未标时间" }}</small>
            <button v-if="offset + i" class="plain" @click="merge(offset + i)">
              并入上一条
            </button>
          </div>
          <div class="fields">
            <input
              aria-label="发送人"
              placeholder="发送人"
              v-model="row.sender"
            />
            <input aria-label="日期" type="date" v-model="row.date" />
            <input aria-label="时间" type="time" v-model="row.time" />
          </div>
          <textarea
            aria-label="消息正文"
            placeholder="消息正文"
            rows="2"
            v-model="row.body"
          ></textarea>
        </article>
      </div>
    </fieldset>
    <div class="row">
      <el-button :disabled="locked" @click="reset">返回</el-button>
      <template v-if="rows.length > pageSize">
        <button
          class="plain"
          :disabled="locked || !offset"
          @click="offset -= pageSize"
        >
          上一页
        </button>
        <span
          >{{ offset / pageSize + 1 }} /
          {{ Math.ceil(rows.length / pageSize) }}</span
        >
        <button
          class="plain"
          :disabled="locked || offset + pageSize >= rows.length"
          @click="offset += pageSize"
        >
          下一页
        </button>
      </template>
      <el-button type="primary" :disabled="locked" @click="confirm"
        >确认导入</el-button
      >
    </div>
  </section>
</template>
<style scoped>
.hint,
small {
  font-size: 13px;
  color: var(--muted);
  line-height: 1.6;
}
fieldset {
  padding: 0;
  margin: 0;
  border: none;
  min-width: 0;
}
.fields {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin: 8px 0;
}
.fields input,
textarea {
  box-sizing: border-box;
  border: 1px solid var(--line);
  border-radius: 5px;
  padding: 6px;
  font: inherit;
  color: inherit;
  background: white;
  min-width: 0;
}
.fields input:first-child {
  flex: 1;
  min-width: 90px;
  width: 100px;
}
textarea {
  width: 100%;
  resize: vertical;
}
.scroll {
  max-height: 39vh;
  overflow: auto;
  margin: 10px 0;
}
article {
  border-top: 1px solid var(--line);
  padding: 10px 3px;
}
.row button:last-child {
  margin-left: auto;
}
</style>
