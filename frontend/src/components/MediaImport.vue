<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import { api } from "../api";
import Glyph from "./Glyph.vue";

defineProps<{ busy: boolean; hasDraft: boolean }>();
defineEmits<{ append: [string]; save: [string] }>();

const formats = {
  图片: ["png", "jpg", "jpeg", "webp"],
  语音: ["mp3", "wav", "m4a", "aac", "amr", "flac", "ogg", "opus"],
  视频: ["mp4", "mov", "webm", "mkv"],
};
const accept = Object.values(formats)
  .flat()
  .map((ext) => "." + ext)
  .join(",");
const filename = ref(""),
  kind = ref(""),
  body = ref(""),
  sender = ref(""),
  sent = ref("");
const loading = ref(false),
  error = ref("");
let request: AbortController | undefined;
onBeforeUnmount(() => request?.abort());

const record = computed(() => {
  if (
    !body.value.trim() ||
    !sender.value.trim() ||
    sender.value.includes("|") ||
    !sent.value ||
    !/^[1-9]\d{3}-/.test(sent.value)
  )
    return "";
  // A screenshot may itself contain a chat log. Keep it inside this one message.
  const content = body.value.trim().replace(/[\r\n]+/g, " ");
  return (
    sent.value.replace("T", " ") +
    " | " +
    sender.value.trim() +
    " | [" +
    kind.value +
    "] " +
    content
  );
});
async function pick(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file || loading.value) return;
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  const type = Object.entries(formats).find(([, items]) => items.includes(ext));
  if (!type || !file.size || file.size > 20 * 1024 * 1024) {
    error.value = !type
      ? "请选择支持的图片、语音或视频文件"
      : "文件不能为空或超过 20 MiB";
    return;
  }
  error.value = "";
  filename.value = file.name;
  kind.value = type[0];
  body.value = "";
  sent.value = "";
  sender.value = "";
  loading.value = true;
  request = new AbortController();
  try {
    const result = await api<{ text: string }>(
      "/media-preview?ext=" + ext,
      "POST",
      file.slice(0, file.size, "application/octet-stream"),
      { signal: request.signal },
    );
    body.value = result.text;
  } catch (e) {
    error.value = e instanceof Error ? e.message : "识别失败，请重试";
    filename.value = "";
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <section class="media-import">
    <p>
      请仅上传有权使用的文件。服务器识别后不保存原件。图片提取文字，音视频转写普通话人声。
    </p>
    <label class="file-trigger media-select">
      <Glyph name="upload" :size="16" />
      {{
        loading
          ? "正在识别…"
          : filename
            ? "重新选择文件"
            : "选择图片、语音或视频"
      }}
      <input
        type="file"
        aria-label="选择图片、语音或视频"
        :accept="accept"
        :disabled="busy || loading"
        @change="pick"
      />
    </label>
    <span v-if="filename" class="media-name" :title="filename">{{
      filename
    }}</span>
    <p v-if="!filename">
      PNG、JPG、WebP · MP3、WAV、M4A、AAC、AMR、FLAC、OGG、Opus ·
      MP4、MOV、WebM、MKV<br />每次一个文件，最大 20 MiB，音轨最长 5 分钟。
    </p>
    <p v-if="error" role="alert" class="error-text">{{ error }}</p>
    <p v-if="loading" role="status">正在处理{{ kind }}，长录音可能需要稍等。</p>
    <template v-else-if="filename">
      <div class="media-fields">
        <label
          >发送人<input
            v-model="sender"
            maxlength="255"
            placeholder="填写原发送人"
            :disabled="busy"
        /></label>
        <label
          >发送时间（北京时间）<input
            v-model="sent"
            type="datetime-local"
            aria-label="发送时间（北京时间）"
            :disabled="busy"
        /></label>
      </div>
      <label
        >识别正文 · 请核对并脱敏
        <el-input
          type="textarea"
          v-model="body"
          :rows="4"
          placeholder="校对识别文字"
          :disabled="busy"
        />
      </label>
      <p role="status">
        {{
          sender.includes("|")
            ? "发送人不能包含竖线"
            : !record
              ? "请填写发送人、发送时间和正文"
              : "将作为一条[" +
                kind +
                "]消息导入。多条消息可加入文本后分行编辑。"
        }}
      </p>
      <div class="row media-actions">
        <el-button :disabled="!record || busy" @click="$emit('append', record)"
          >加入文本一起编辑</el-button
        >
        <el-button
          v-if="!hasDraft"
          type="primary"
          :disabled="!record || busy"
          @click="$emit('save', record)"
          >导入消息</el-button
        >
      </div>
    </template>
  </section>
</template>

<style scoped>
.media-import {
  font-size: 13px;
  line-height: 1.65;
}
.media-import p:not(.error-text) {
  color: var(--muted);
  margin: 10px 0;
}
.media-select {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  vertical-align: middle;
  border-radius: 5px;
}
.media-select:hover {
  background: var(--hover);
}
.media-name {
  display: inline-block;
  vertical-align: middle;
  margin-left: 12px;
  max-width: 55%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.media-fields {
  display: grid;
  grid-template-columns: 2fr 3fr;
  gap: 12px;
  margin: 15px 0 10px;
}
.media-fields input {
  display: block;
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--line);
  border-radius: 5px;
  padding: 6px 9px;
  height: 34px;
  margin-top: 4px;
  font: inherit;
  color: inherit;
}
.media-import .el-textarea {
  margin-top: 5px;
}
.media-actions {
  justify-content: flex-end;
  margin-top: 14px;
}
</style>
