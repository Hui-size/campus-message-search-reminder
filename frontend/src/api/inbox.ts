import type { Model } from "./index";
export type Source = Model["MessageSource"];
export type ChatRow = Model["ChatMessage"];
export type Suggestion = Model["Suggestion"];
export type Reminder = Model["Reminder"];

const parts = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
export function displayTime(iso: string) {
  return parts.format(new Date(iso));
}
export const shanghai = (stamp: string) => stamp + ":00+08:00";
