import { useCallback, useEffect, useRef, useState } from "react";
import { emptyActivityReceipt, observeActivity, parseActivity, readTask, type ActivityReceipt, type TaskActivity } from "./taskActivityState";
const STORAGE_KEY = "liquid-agent.task-activity.v1";

function loadReceipt(): ActivityReceipt {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    if (saved && Array.isArray(saved.unread) && saved.watched && saved.readAt) return saved;
  } catch { /* Storage can be disabled. */ }
  return emptyActivityReceipt();
}

export function useTaskActivity(activeConversationId: string | null) {
  const [tasks, setTasks] = useState<TaskActivity[]>([]);
  const [receipt, setReceipt] = useState(loadReceipt);
  const selected = useRef(activeConversationId);
  selected.current = activeConversationId;
  const markRead = useCallback((id: string) => setReceipt(current => readTask(current, id, Date.now())), []);
  const watchTask = useCallback((id: string, jobId: string) => setReceipt(current => ({...current, watched: {...current.watched, [jobId]: id}})), []);
  useEffect(() => {
    if (!activeConversationId) return;
    markRead(activeConversationId);
    // A completion seen while this conversation was open is already read,
    // even if its status reaches the next poll after the user navigates away.
    return () => markRead(activeConversationId);
  }, [activeConversationId, markRead]);
  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(receipt)); } catch { /* In-memory badges still work. */ }
  }, [receipt]);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        const response = await fetch("/api/activity", {signal: controller.signal, cache: "no-store"});
        if (!response.ok) throw new Error("Activity unavailable");
        // Validate before enqueuing React state callbacks: exceptions thrown
        // inside those callbacks escape this async catch and blank the UI.
        const payload = parseActivity(await response.json());
        if (!controller.signal.aborted) {
          setTasks(current => JSON.stringify(current) === JSON.stringify(payload.tasks) ? current : payload.tasks);
          setReceipt(current => {
            const next = observeActivity(current, payload.tasks, payload.completed || [], selected.current);
            return JSON.stringify(current) === JSON.stringify(next) ? current : next;
          });
        }
      } catch {
        // A lost connection is not proof of completion: preserve the receipts.
        if (!controller.signal.aborted) setTasks(current => current.length ? [] : current);
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 1500);
      }
    };
    void refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);
  return {tasks, unreadConversationIds: receipt.unread, watchTask, markRead};
}
