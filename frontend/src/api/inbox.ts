import type { Model } from "./index";
export type Source = Model["MessageSource"];
export type ChatRow = Model["ChatMessage"];
export type Suggestion = Model["Suggestion"];
export type Reminder = Model["Reminder"];

export function sourceLabel(source: Source, sources: Source[]) {
  const matches = sources.filter((s) => s.name === source.name);
  const index = matches.findIndex((s) => s.source_id === source.source_id);
  return matches.length > 1 && index >= 0
    ? source.name + "（" + (index + 1) + "）"
    : source.name;
}

const parts = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const fields = (date: Date) =>
  Object.fromEntries(
    parts
      .formatToParts(date)
      .filter((part) => part.type !== "literal")
      .map((part) => [part.type, part.value]),
  );

/** Format an instant in Asia/Shanghai. Invalid or missing values stay explicit. */
export function displayTime(value: string | Date | null | undefined) {
  if (!value) return "未提供";
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "时间无效";
  const p = fields(date);
  return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`;
}

/**
 * Convert an API instant to the wall-clock value used by datetime-local.
 * This is intentionally independent from the browser's local timezone.
 */
export function toShanghaiInput(value: string | null | undefined) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const p = fields(date);
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}

/**
 * Interpret datetime-local as Beijing wall-clock time and return an ISO instant
 * with an explicit +08:00 offset. Invalid calendar values are rejected.
 */
export function fromShanghaiInput(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(
    value,
  );
  if (!match) throw Error("请输入完整的北京时间");
  const [year, month, day, hour, minute, second = 0] = match
    .slice(1)
    .map((part) => Number(part || 0));
  const local = new Date(Date.UTC(year, month - 1, day, hour, minute, second));
  if (
    local.getUTCFullYear() !== year ||
    local.getUTCMonth() !== month - 1 ||
    local.getUTCDate() !== day ||
    local.getUTCHours() !== hour ||
    local.getUTCMinutes() !== minute ||
    local.getUTCSeconds() !== second
  )
    throw Error("北京时间无效");
  return `${match[1]}-${match[2]}-${match[3]}T${match[4]}:${match[5]}:${String(second).padStart(2, "0")}+08:00`;
}

/** Backwards-compatible name used by existing views. */
export const shanghai = fromShanghaiInput;
