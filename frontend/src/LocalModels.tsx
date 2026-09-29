import { CSSProperties, KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { t } from "./i18n";

type CatalogModel = {
  id: string; model: string; display_name: string; weights_gib?: number; working_gib?: number;
  context_tokens: number; vision: boolean; status: string; installed: boolean; eligible: boolean;
  reason: string; completed_bytes: number; total_bytes: number; progress: number; message: string;
  completion_unread: boolean;
};
export type LocalCatalog = { models: CatalogModel[]; models_directory: string; multiple_downloads: boolean };

export function parseLocalCatalog(value: unknown): LocalCatalog {
  const catalog = value as LocalCatalog | null;
  if (!catalog || !Array.isArray(catalog.models)
    || typeof catalog.models_directory !== "string"
    || typeof catalog.multiple_downloads !== "boolean"
    || catalog.models.some(model => !model || typeof model.id !== "string"
      || typeof model.display_name !== "string" || typeof model.status !== "string")) {
    throw new Error(t("Local request failed."));
  }
  return catalog;
}

const activeStatuses = new Set(["preparing", "downloading", "paused", "finalizing", "cancelling"]);
const pollingStatuses = new Set(["preparing", "downloading", "finalizing", "cancelling"]);

export function localModelIcon(kind: "install" | "pause" | "resume" | "abandon" | "done" | "working") {
  if (kind === "install") return <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3v9m0 0 3-3m-3 3L7 9M4 15.5h12" /></svg>;
  if (kind === "pause") return <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M7 6v8M13 6v8" /></svg>;
  if (kind === "resume") return <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m8 6 6 4-6 4Z" /></svg>;
  if (kind === "abandon") return <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m7 7 6 6m0-6-6 6" /></svg>;
  if (kind === "done") return <svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7" /><path d="m7 10 2 2 4-4" /></svg>;
  return <span className="local-model-spinner" aria-hidden="true" />;
}

export function localModelStatus(model: CatalogModel, compact = false): string {
  if (model.status === "installed") return t(compact ? "Local" : "Installed · select to use");
  if (model.status === "paused") return t(compact ? "Paused" : "Paused · the downloaded part is kept");
  if (model.status === "finalizing") return t("Checking the local model…");
  if (model.status === "preparing") return t("Preparing download…");
  if (model.status === "cancelling") return t("Removing partial files…");
  if (model.status === "failed") return compact ? t("Download failed") : model.message || t("Download failed");
  if (model.status === "downloading") return `${Math.max(0, Math.min(100, Math.round(model.progress * 100)))}%`;
  return model.eligible ? t("Not installed") : t("Not available on this hardware");
}

export function LocalModels({ api, onClose, onChange, onCatalogChange, onSelect }: {
  api: (path: string, init?: RequestInit) => Promise<Response>;
  onClose: () => void;
  onChange: () => Promise<unknown>;
  onCatalogChange?: (catalog: LocalCatalog) => void;
  onSelect: (model: CatalogModel) => Promise<void>;
}) {
  const [catalog, setCatalog] = useState<LocalCatalog | null>(null);
  const [acting, setActing] = useState<Set<string>>(new Set());
  const [notice, setNotice] = useState("");
  const [failed, setFailed] = useState(false);
  const dialogRef = useRef<HTMLElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const hasActive = useMemo(() => catalog?.models.some(model => pollingStatuses.has(model.status)) ?? false, [catalog]);

  async function request(path: string, init?: RequestInit) {
    const response = await api(path, init);
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || t("Local request failed."));
    return data;
  }
  async function reload() {
    const catalogPayload = parseLocalCatalog(await request("/api/llm/local/catalog"));
    setCatalog(catalogPayload); onCatalogChange?.(catalogPayload);
    return catalogPayload;
  }
  async function runModelAction(identifier: string, path: string, method: string) {
    setActing(previous => new Set(previous).add(identifier)); setNotice(""); setFailed(false);
    try {
      const payload = parseLocalCatalog(await request(path, { method }));
      setCatalog(payload); onCatalogChange?.(payload);
      if (payload.models.some(model => model.status === "installed")) await onChange();
    } catch (error) { setFailed(true); setNotice(String(error instanceof Error ? error.message : error)); }
    finally { setActing(previous => { const next = new Set(previous); next.delete(identifier); return next; }); }
  }
  async function runAction(work: () => Promise<void>) {
    setNotice(""); setFailed(false);
    try { await work(); } catch (error) { setFailed(true); setNotice(String(error instanceof Error ? error.message : error)); }
  }

  useEffect(() => { void runAction(async () => { await reload(); }); }, []);
  useEffect(() => {
    if (!hasActive) return undefined;
    const timer = window.setInterval(() => { void reload().catch(error => { setFailed(true); setNotice(String(error)); }); }, 700);
    return () => window.clearInterval(timer);
  }, [hasActive]);
  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeRef.current?.focus({ preventScroll:true });
    return () => previous?.focus({ preventScroll:true });
  }, []);

  const handleDialogKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === "Escape") { event.preventDefault(); onClose(); return; }
    if (event.key !== "Tab") return;
    const focusable = Array.from(dialogRef.current?.querySelectorAll<HTMLElement>("button:not(:disabled),input:not(:disabled),select:not(:disabled),summary") || []);
    if (!focusable.length) return;
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  };

  return <div className="modal-backdrop" onMouseDown={onClose}>
    <section ref={dialogRef} className="local-models-dialog" role="dialog" aria-modal="true" aria-labelledby="local-models-title" onKeyDown={handleDialogKeyDown} onMouseDown={event => event.stopPropagation()}>
      <header>
        <span><strong id="local-models-title">{t("Local model library")}</strong><small>{t("Models are stored in your private Liquid Agent folder.")}</small></span>
        <button ref={closeRef} className="local-model-close" aria-label={t("Close local models")} onClick={onClose}>×</button>
      </header>
      <div className="local-catalog-list" aria-live="polite">
        {!catalog && !failed && <p role="status">{t("Loading…")}</p>}
        {catalog?.models.map(model => {
          const progressStyle = { "--local-progress": `${Math.max(0, Math.min(100, model.progress * 100))}%` } as CSSProperties;
          const working = acting.has(model.id);
          return <div key={model.id} className={`local-catalog-row is-${model.status}${model.installed ? " is-installed" : ""}${!model.eligible ? " is-unavailable" : ""}`} style={progressStyle}>
            <button type="button" className="local-model-copy" disabled={!model.installed || working}
              aria-label={t("Use {0}", {0:model.display_name})}
              onClick={() => void runAction(async () => { await onSelect(model); })}>
              <strong>{model.display_name}</strong>
              <small className="local-model-state">{localModelStatus(model)}</small>
            </button>
            <span className="local-model-row-actions">
              {working && localModelIcon("working")}
              {!working && ["not_installed", "failed"].includes(model.status) && <button type="button" title={model.eligible ? t("Install {0}", {0:model.display_name}) : model.reason} aria-label={t("Install {0}", {0:model.display_name})} onClick={() => { if (!model.eligible) { setFailed(true); setNotice(`${model.display_name}: ${model.reason}`); return; } void runModelAction(model.id, `/api/llm/local/catalog/${encodeURIComponent(model.id)}/install`, "POST"); }}>{localModelIcon("install")}</button>}
              {!working && ["preparing", "downloading"].includes(model.status) && <button type="button" aria-label={t("Pause {0}", {0:model.display_name})} onClick={() => void runModelAction(model.id, `/api/llm/local/catalog/${encodeURIComponent(model.id)}/pause`, "POST")}>{localModelIcon("pause")}</button>}
              {!working && model.status === "paused" && <>
                <button type="button" aria-label={t("Continue {0}", {0:model.display_name})} onClick={() => void runModelAction(model.id, `/api/llm/local/catalog/${encodeURIComponent(model.id)}/resume`, "POST")}>{localModelIcon("resume")}</button>
                <button type="button" className="local-model-abandon" aria-label={t("Abandon {0}", {0:model.display_name})} onClick={() => void runModelAction(model.id, `/api/llm/local/catalog/${encodeURIComponent(model.id)}/download`, "DELETE")}>{localModelIcon("abandon")}</button>
              </>}
              {!working && model.status === "finalizing" && localModelIcon("working")}
              {!working && model.status === "installed" && model.completion_unread && <span className={`local-model-complete${model.completion_unread ? " is-new" : ""}`} title={model.completion_unread ? t("Installation complete · select this model to clear") : t("Installed")}>{localModelIcon("done")}</span>}
            </span>
            {(activeStatuses.has(model.status) || model.status === "installed") && <span className="local-model-progress" aria-hidden="true"><span /></span>}
          </div>;
        })}
      </div>
      {notice && <p className={failed ? "local-model-error" : ""} role={failed ? "alert" : "status"}>{notice}</p>}


    </section>
  </div>;
}
