export type TaskActivity = { conversation_id: string; job_id: string; status: string; source_paths: string[] };
export type TaskCompletion = { conversation_id: string; job_id: string; status: string; finished_at: string };
export type ActivityReceipt = { watched: Record<string, string>; unread: string[]; readAt: Record<string, number> };
export const emptyActivityReceipt = (): ActivityReceipt => ({watched: {}, unread: [], readAt: {}});

export function parseActivity(value: unknown): {tasks: TaskActivity[]; completed: TaskCompletion[]} {
  const object = (item: unknown): item is Record<string, unknown> => !!item && typeof item === "object" && !Array.isArray(item);
  const identity = (item: unknown): item is Record<string, unknown> => object(item)
    && typeof item.conversation_id === "string" && typeof item.job_id === "string" && typeof item.status === "string";
  if (!object(value) || !Array.isArray(value.tasks) || !Array.isArray(value.completed)
    || !value.tasks.every(item => identity(item) && Array.isArray(item.source_paths) && item.source_paths.every(path => typeof path === "string"))
    || !value.completed.every(item => identity(item) && typeof item.finished_at === "string" && Number.isFinite(Date.parse(item.finished_at)))) {
    throw new Error("Activity response unavailable");
  }
  return value as {tasks: TaskActivity[]; completed: TaskCompletion[]};
}

export function readTask(receipt: ActivityReceipt, id: string, now: number): ActivityReceipt {
  return {...receipt, unread: receipt.unread.filter(value => value !== id), readAt: {...receipt.readAt, [id]: now}};
}

export function observeActivity(receipt: ActivityReceipt, tasks: TaskActivity[], completed: TaskCompletion[], selected: string | null): ActivityReceipt {
  const watched = {...receipt.watched};
  const unread = new Set(receipt.unread);
  for (const task of tasks) watched[task.job_id] = task.conversation_id;
  for (const task of completed) {
    if (watched[task.job_id] !== task.conversation_id) continue;
    delete watched[task.job_id];
    if (task.conversation_id !== selected && Date.parse(task.finished_at) > (receipt.readAt[task.conversation_id] || 0)) unread.add(task.conversation_id);
  }
  if (selected) unread.delete(selected);
  return {...receipt, watched, unread: [...unread]};
}
