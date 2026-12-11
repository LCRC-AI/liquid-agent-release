import { useEffect, useState } from "react";
import { t } from "./i18n";
import { getInstallationId } from "./installIdentity";
import "./update-control.css";

type UpdateStatus = {
  current_version: string;
  latest_version: string | null;
  available: boolean;
  release_url: string | null;
  status: "available" | "current" | "no_release" | "unavailable" | "repository_unavailable" | "unsupported" | "manual_install";
};

const DISMISSED_VERSION_KEY = "liquid-agent-update-dismissed-version";

export function UpdateControl() {
  const [status, setStatus] = useState<UpdateStatus | null>(null);
  const [open, setOpen] = useState(false);
  const [checking, setChecking] = useState(false);
  const [copied, setCopied] = useState(false);

  const check = async (manual: boolean, signal?: AbortSignal) => {
    setChecking(true);
    if (manual) setOpen(true);
    try {
      const response = await fetch("/api/system/update", { cache: "no-store", signal });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const next = (await response.json()) as UpdateStatus;
      if (signal?.aborted) return;
      setStatus(next);
      if (next.available && !manual) {
        try {
          setOpen(localStorage.getItem(DISMISSED_VERSION_KEY) !== `${getInstallationId() || "browser"}:${next.latest_version}`);
        } catch {
          setOpen(true);
        }
      }
    } catch {
      if (!signal?.aborted) {
        setStatus({ current_version: "", latest_version: null, available: false,
          release_url: null, status: "unavailable" });
      }
    } finally {
      if (!signal?.aborted) setChecking(false);
    }
  };

  useEffect(() => {
    const controller = new AbortController();
    void check(false, controller.signal);
    return () => controller.abort();
  }, []);

  const dismiss = () => {
    if (status?.available && status.latest_version) {
      try { localStorage.setItem(DISMISSED_VERSION_KEY, `${getInstallationId() || "browser"}:${status.latest_version}`); } catch { /* Storage can be unavailable. */ }
    }
    setOpen(false);
  };

  const copyCommand = async () => {
    try {
      await navigator.clipboard.writeText("liquid-agent update");
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="update-control">
      <button type="button" className="update-check-button" onClick={() => void check(true)} disabled={checking}>
        {checking ? t("Checking updates...") : t("Check for updates")}
      </button>
      {open && (
        <div className="update-popover" role="dialog" aria-label={t("Application updates")}>
          <button type="button" className="update-close" aria-label={t("Dismiss update notice")} onClick={dismiss}>×</button>
          <strong>{status?.available ? t("Update available") : t("Application updates")}</strong>
          {checking ? <p>{status?.status === "manual_install" ? t("Checking installed package...") : t("Checking GitHub for a stable release...")}</p> : status?.status === "manual_install" ? (
            <p>{t("Packaged version {0}. Install a new application package to upgrade; your research data is kept separately. Online update checks are not enabled for this early-access build.", { 0: status.current_version })}</p>
          ) : status?.available ? (
            <>
              <p>{t("Liquid Agent {0} is available. You can keep using version {1} and update whenever you choose.",
                { 0: status.latest_version, 1: status.current_version })}</p>
              <code>liquid-agent update</code>
              <div className="update-actions">
                <button type="button" onClick={() => void copyCommand()}>{copied ? t("Copied") : t("Copy update command")}</button>
                {status.release_url && <a href={status.release_url} target="_blank" rel="noreferrer">{t("Release notes")}</a>}
              </div>
            </>
          ) : (
            <p>{status?.status === "no_release" ? t("No stable release has been published yet.")
              : status?.status === "unsupported" ? t("Updates are not available on this platform yet.")
              : status?.status === "repository_unavailable" ? t("The release repository is not public yet. Updates will be available after the publisher opens it.")
              : status?.status === "unavailable" ? t("Could not check for updates. Try again later.")
              : t("You are using the latest stable version.")}</p>
          )}
        </div>
      )}
    </div>
  );
}
