import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  createTaskDraft,
  diffReminder,
  formForExisting,
  taskWarnings,
  patchFromDiff,
  validateTaskForm,
} from "../src/domain/tasks.ts";

test("冲突改期不会回填旧截止，提示重复证据和同刻待办", () => {
  const item = {
    reminder_id: "t1", title: "报告", status: "pending", evidence_ids: ["m1"],
    due_at: "2026-12-25T09:00:00Z", remind_at: "2026-12-25T08:00:00Z",
  };
  const form = formForExisting({ title: "报告", due_at: null }, item);
  assert.equal(form.due, "");
  assert.match(taskWarnings(form, [item], "", ["m1"])[0], /更新已有待办/);
  form.due = "2026-12-25T17:00";
  assert.match(taskWarnings(form, [item])[0], /这个时间截止/);
  assert.deepEqual(taskWarnings(form, [item], "t1"), []);
  assert.deepEqual(taskWarnings(form, [{ ...item, status: "cancelled" }]), []);
});
import {
  displayTime,
  fromShanghaiInput,
  toShanghaiInput,
} from "../src/api/inbox.ts";

const handoff = new URL("./fixtures/", import.meta.url);
const sample = (name) =>
  JSON.parse(readFileSync(new URL(name, handoff), "utf8"));
const suggestions = sample("multi-suggestions.json").data;
const rows = sample("multi-messages.json").data;

test("多建议逐条建立草稿并只匹配各自 evidence_ids", () => {
  let id = 0;
  const drafts = suggestions.map((item) =>
    createTaskDraft(item, rows, () => `id-${++id}`),
  );
  assert.equal(drafts.length, 2);
  assert.deepEqual(
    drafts.map((draft) => draft.evidence.map((row) => row.seq)),
    [[1], [2]],
  );
  assert.ok(drafts.every((draft) => draft.missingEvidenceIds.length === 0));
  assert.equal(new Set(drafts.map((draft) => draft.requestId)).size, 2);
  assert.equal(drafts[0].form.due, "2026-12-25T17:00");
  assert.equal(drafts[0].form.remind, "");
  assert.equal(drafts[1].form.due, "2026-12-26T12:00");
});

test("北京时间转换保留模型时刻且空值不猜测", () => {
  assert.equal(toShanghaiInput("2026-12-25T09:00:00Z"), "2026-12-25T17:00");
  assert.equal(toShanghaiInput(null), "");
  assert.equal(
    fromShanghaiInput("2026-12-25T17:00"),
    "2026-12-25T17:00:00+08:00",
  );
  assert.equal(displayTime("2026-12-25T09:00:00Z"), "2026-12-25 17:00");
  assert.throws(() => fromShanghaiInput("2026-02-30T10:00"), /无效/);
  assert.throws(() => fromShanghaiInput("2026-12-25 17:00"), /完整/);
});

test("缺失或歧义日期禁止提交，提醒不能晚于截止", () => {
  const draft = createTaskDraft(suggestions[0], rows, () => "fixed");
  assert.equal(draft.form.remind, "");
  assert.match(
    validateTaskForm(draft.form).errors.join("；"),
    /补填提醒时间/,
  );
  const invalid = validateTaskForm({
    title: "任务",
    assignee: "",
    location: "",
    due: "2026-12-25T17:00",
    remind: "2026-12-25T18:00",
  });
  assert.ok(invalid.fields === undefined);
  assert.match(invalid.errors.join("；"), /不能晚于/);
  const unknownDate = validateTaskForm({
    title: "改期任务",
    assignee: "",
    location: "",
    due: "",
    remind: "",
  });
  assert.match(unknownDate.errors.join("；"), /不会自动猜测/);
});

test("改期草稿展示差异且只 PATCH 同一记录的变化字段", () => {
  const reminder = {
    ...suggestions[0],
    kb_id: "kb",
    request_id: "request",
    reminder_id: "same-id",
    due_at: "2026-12-25T17:00:00+08:00",
    remind_at: "2026-12-25T16:00:00+08:00",
    version: 3,
    status: "cancelled",
    read_at: null,
    is_due: false,
    overdue: false,
    source_missing: false,
  };
  const rescheduled = {
    ...suggestions[0],
    title: reminder.title,
    assignee: reminder.assignee,
    location: "",
    due_at: "2026-12-28T18:00:00+08:00",
    remind_at: null,
  };
  const form = formForExisting(rescheduled, reminder);
  assert.equal(form.location, reminder.location);
  assert.equal(form.remind, "2026-12-25T16:00");
  assert.deepEqual(
    diffReminder(reminder, form).map((item) => item.field),
    ["due_at"],
  );
  assert.deepEqual(patchFromDiff(reminder, form), {
    version: 3,
    due_at: "2026-12-28T18:00:00+08:00",
  });
});
