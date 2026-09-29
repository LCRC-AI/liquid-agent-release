export const UI_STATE_KEY = "liquidbiopsy.web.uiState.v1";

let currentInstallationId: string | null = null;

export function getInstallationId(): string | null {
  return currentInstallationId;
}

export async function syncInstallationUiState(): Promise<void> {
  try {
    const response = await fetch("/api/system/install-identity", { cache: "no-store" });
    if (!response.ok) return;
    const payload = await response.json() as { installation_id?: unknown };
    if (typeof payload.installation_id !== "string" || !payload.installation_id) return;
    currentInstallationId = payload.installation_id;
    const raw = window.localStorage.getItem(UI_STATE_KEY);
    if (!raw) return;
    const previous = JSON.parse(raw) as { installationId?: unknown };
    if (typeof previous.installationId === "string" && previous.installationId !== currentInstallationId) {
      window.localStorage.removeItem(UI_STATE_KEY);
    }
  } catch {
    // An unavailable backend should not block the UI.
  }
}
