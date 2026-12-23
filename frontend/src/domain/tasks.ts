import {
  displayTime,
  fromShanghaiInput,
  toShanghaiInput,
  type ChatRow,
  type Reminder,
  type Suggestion,
} from "../api/inbox.ts";

export interface TaskForm {
  title: string;
  assignee: string;
  location: string;
  due: string;
  remind: string;
}

export interface TaskDraft {
  key: string;
  requestId: string;
  suggestion: Suggestion;
  evidence: ChatRow[];
  missingEvidenceIds: string[];
  form: TaskForm;
  targetId: string;
}

export interface TaskFields {
  title: string;
  assignee: string;
  location: string;
  due_at: string;
  remind_at: string;
}

export interface FieldDiff {
  field: keyof TaskFields;
  label: string;
  before: string;
  after: string;
}

const newId = () => crypto.randomUUID();

export function suggestionForm(suggestion: Suggestion): TaskForm {
  return {
    title: suggestion.title,
    assignee: suggestion.assignee,
    location: suggestion.location,
    due: toShanghaiInput(suggestion.due_at),
    remind: toShanghaiInput(suggestion.remind_at),
  };
}

export function reminderForm(reminder: Reminder): TaskForm {
  return {
    title: reminder.title,
    assignee: reminder.assignee,
    location: reminder.location,
    due: toShanghaiInput(reminder.due_at),
    remind: toShanghaiInput(reminder.remind_at),
  };
}

/** Match only message IDs returned by the current API response. */
export function createTaskDraft(
  suggestion: Suggestion,
  rows: ChatRow[],
  makeId: () => string = newId,
): TaskDraft {
  const byId = new Map(rows.map((row) => [row.msg_id, row]));
  const evidence: ChatRow[] = [];
  const missingEvidenceIds: string[] = [];
  for (const id of suggestion.evidence_ids) {
    const row = byId.get(id);
    if (row) evidence.push(row);
    else missingEvidenceIds.push(id);
  }
  return {
    key: makeId(),
    requestId: makeId(),
    suggestion,
    evidence,
    missingEvidenceIds,
    form: suggestionForm(suggestion),
    targetId: "",
  };
}

/**
 * When updating an existing task, non-empty model fields replace its values;
 * Never restore a stale deadline when the new notice has no reliable time.
 */
export function formForExisting(
  suggestion: Suggestion,
  reminder: Reminder,
): TaskForm {
  return {
    title: suggestion.title || reminder.title,
    assignee: suggestion.assignee || reminder.assignee,
    location: suggestion.location || reminder.location,
    due: toShanghaiInput(suggestion.due_at),
    remind: suggestion.remind_at
      ? toShanghaiInput(suggestion.remind_at)
      : toShanghaiInput(reminder.remind_at),
  };
}

export function taskWarnings(
  form: TaskForm,
  tasks: Reminder[],
  targetId = "",
  evidence: string[] = [],
) {
  const warnings: string[] = [];
  for (const task of tasks) {
    if (task.status !== "pending" || task.reminder_id === targetId) continue;
    if (evidence.some((id) => task.evidence_ids.includes(id))) {
      warnings.push(`「${task.title}」已引用相同消息，截止于 ${displayTime(task.due_at)}。若为改期，请选择更新已有待办。`);
    } else if (form.due && form.due === toShanghaiInput(task.due_at)) {
      warnings.push(`「${task.title}」也在这个时间截止，请核对安排。`);
    }
  }
  return warnings;
}

export function validateTaskForm(form: TaskForm) {
  const errors: string[] = [];
  const title = form.title.trim();
  if (!title) errors.push("请填写任务标题");
  if (!form.due) errors.push("请补填截止时间，不会自动猜测缺失或歧义日期");
  if (!form.remind) errors.push("请补填提醒时间");
  let dueAt = "";
  let remindAt = "";
  if (form.due) {
    try {
      dueAt = fromShanghaiInput(form.due);
    } catch (error) {
      errors.push((error as Error).message);
    }
  }
  if (form.remind) {
    try {
      remindAt = fromShanghaiInput(form.remind);
    } catch (error) {
      errors.push((error as Error).message);
    }
  }
  if (dueAt && remindAt && Date.parse(remindAt) > Date.parse(dueAt))
    errors.push("提醒时间不能晚于截止时间");
  return {
    errors: [...new Set(errors)],
    fields:
      errors.length === 0
        ? ({
            title,
            assignee: form.assignee.trim(),
            location: form.location.trim(),
            due_at: dueAt,
            remind_at: remindAt,
          } satisfies TaskFields)
        : undefined,
  };
}

export function diffReminder(reminder: Reminder, form: TaskForm): FieldDiff[] {
  const fields = validateTaskForm(form).fields;
  if (!fields) return [];
  const result: FieldDiff[] = [];
  const add = (
    field: keyof TaskFields,
    label: string,
    before: string,
    after: string,
  ) => {
    if (before !== after) result.push({ field, label, before, after });
  };
  add("title", "标题", reminder.title, fields.title);
  add("assignee", "负责人", reminder.assignee, fields.assignee);
  add("location", "地点或提交渠道", reminder.location, fields.location);
  if (Date.parse(reminder.due_at) !== Date.parse(fields.due_at))
    add(
      "due_at",
      "截止时间",
      displayTime(reminder.due_at),
      displayTime(fields.due_at),
    );
  if (Date.parse(reminder.remind_at) !== Date.parse(fields.remind_at))
    add(
      "remind_at",
      "提醒时间",
      displayTime(reminder.remind_at),
      displayTime(fields.remind_at),
    );
  return result;
}

export function patchFromDiff(reminder: Reminder, form: TaskForm) {
  const fields = validateTaskForm(form).fields;
  if (!fields) return undefined;
  const patch: Record<string, string | number | boolean> = {
    version: reminder.version,
  };
  const differences = diffReminder(reminder, form);
  for (const difference of differences)
    patch[difference.field] = fields[difference.field];
  if (!differences.length) return undefined;
  return patch;
}
