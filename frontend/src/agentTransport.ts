// Transport only: scientific intent and tool decisions remain on the server.
export async function runAgentTurn<T>(options: {
  sessionId: string;
  conversationId: string;
  message: string;
  imagePaths?: string[];
  attachmentIds?: string[];
  resumeJobId?: string;
  onTerminal?: () => void;
  signal: AbortSignal;
  onProgress: (text: string) => void;
  onJob: (id: string | null) => void;
  onReady: (ready: boolean) => void;
}): Promise<T> {
  const { signal } = options;
  options.onReady(false);
  let jobId=options.resumeJobId;
  if (!jobId) {
    // Do not abort creation: retain its id so Stop can cancel a racing start.
    const started = await fetch(`/api/session/${options.sessionId}/message/job`, {
      method: "POST", headers: {"Content-Type":"application/json"},
      body: JSON.stringify({message:options.message,thread_id:options.conversationId,image_paths:options.imagePaths||[],attachment_ids:options.attachmentIds||[]}),
    });
    if(!started.ok)throw new Error(await started.text());
    jobId=(await started.json()).job_id;
  }
  if(!jobId)throw new Error("The service did not return a task identifier.");
  options.onJob(jobId);
  const stop = async () => {
    await fetch(`/api/jobs/${jobId}/cancel?force=true`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    });
  };
  if (signal.aborted) {
    await stop();
    options.onJob(null);
    throw new DOMException("Turn stopped", "AbortError");
  }
  const events = new EventSource(`/api/jobs/${jobId}/events`);
  let itemId = "";
  let preview = "";
  try {
    await new Promise<void>((resolve, reject) => {
      const abort = () => {
        void stop().catch(() => undefined);
        reject(new DOMException("Turn stopped", "AbortError"));
      };
      signal.addEventListener("abort", abort, { once: true });
      const finish = () => {
        signal.removeEventListener("abort", abort);
        resolve();
      };
      events.onmessage = ({ data }) => {
        const event = JSON.parse(data);
        if (event.kind === "agent_turn_started") {
          options.onReady(true);
        } else if (event.kind === "agent_text_delta") {
          if (itemId !== event.item_id) { itemId = event.item_id; preview = ""; }
          preview = (preview + event.delta).slice(-1400);
          options.onProgress(preview);
        } else if (event.kind === "agent_step" || event.kind === "task_started" || event.kind === "task_completed") {
          options.onProgress(event.message || `${event.kind === "task_started" ? "Running" : "Completed"}: ${event.title || event.task_key}`);
        } else if (event.kind === "local_tool_error" || event.kind === "task_failed") {
          options.onProgress(event.message || "A local step failed; reviewing the available results.");
        } else if (event.kind === "progress" && event.payload?.message) {
          options.onProgress(event.payload.message);
        }
        if (event.kind === "done") finish();
      };
      // EventSource reconnects automatically; inspect status after a disconnect
      // in case the terminal event arrived while the stream was unavailable.
      events.onerror = () => {
        void fetch(`/api/jobs/${jobId}`).then(r => r.json()).then(job => {
          if (!["queued", "running", "cancelling", "force_stopping"].includes(job.status)) finish();
        }).catch(() => {
          signal.removeEventListener("abort", abort);
          reject(new Error("The local service disconnected. Reconnect before retrying this turn."));
        });
      };
    });
    const response = await fetch(`/api/jobs/${jobId}`, { signal });
    if (!response.ok) {
      if (response.status === 404) {
        options.onTerminal?.();
        throw new Error("This running task is no longer available from the local service. Completed files are retained. Ask to continue the unfinished work; nothing was automatically rerun.");
      }
      throw new Error(await response.text());
    }
    const job = await response.json();
    options.onTerminal?.();
    if (job.status === "failed") throw new Error(job.error || "The agent turn failed.");
    if (job.status === "cancelled" && !job.result) throw new DOMException("Turn stopped", "AbortError");
    return job.result as T;
  } finally {
    events.close();
    options.onReady(false);
    options.onJob(null);
  }
}
