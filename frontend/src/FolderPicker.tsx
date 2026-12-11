import { useEffect, useRef, useState } from "react";
import { t } from "./i18n";
import "./folder-picker.css";

type Listing = { root: string; path: string; parent: string | null; entries: { name: string; path: string }[]; truncated: boolean };

export function FolderPicker({ onChoose, onClose }: { onChoose: (path: string) => void; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [path, setPath] = useState("");
  const [listing, setListing] = useState<Listing | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [manualPath, setManualPath] = useState("");
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError("");
    fetch(`/api/system/directories${path ? `?path=${encodeURIComponent(path)}` : ""}`, { signal: controller.signal })
      .then(async response => { if (!response.ok) throw new Error(t("Could not read this folder.")); return response.json() as Promise<Listing>; })
      .then(value => { setListing(value); setLoading(false); })
      .catch(reason => { if (!controller.signal.aborted) { setListing(null); setError(String(reason.message)); setLoading(false); } });
    return () => controller.abort();
  }, [path]);
  const names = listing ? listing.path.slice(listing.root.length).split(/[\\/]/).filter(Boolean) : [];
  const separator = listing?.root.includes("\\") ? "\\" : "/";
  return <dialog ref={dialog} className="folder-picker" aria-labelledby="folder-picker-title" onCancel={onClose}>
    <header><div><small>{t("DATA WORKSPACE")}</small><h2 id="folder-picker-title">{t("Choose a dataset folder")}</h2></div><button type="button" className="folder-picker-close" onClick={onClose} aria-label={t("Close folder picker")}>×</button></header>
    <nav aria-label={t("Folder location")}>
      <button type="button" disabled={!listing?.parent || loading} onClick={() => setPath(listing!.parent!)} aria-label={t("Parent folder")}>↑</button>
      <button type="button" disabled={loading} onClick={() => setPath("")}>{t("Locations")}</button>
      {names.map((name, index) => <span key={index}><i aria-hidden="true">/</i><button type="button" disabled={loading} onClick={() => setPath(`${listing!.root}${listing!.root.endsWith(separator) ? "" : separator}${names.slice(0, index + 1).join(separator)}`)}>{name}</button></span>)}
    </nav>
    <div className="folder-picker-list" role="listbox" aria-label={t("Folders")} aria-busy={loading}>
      {loading ? <p>{t("Loading folders...")}</p> : !error && listing?.entries.length === 0 ? <p>{t("No subfolders. Use this folder for its data.")}</p> : listing?.entries.map(entry => <div role="option" aria-selected={false} key={entry.path} tabIndex={0}
        onClick={() => setPath(entry.path)}
        onKeyDown={event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); setPath(entry.path); } }}>
        <svg viewBox="0 0 28 24" aria-hidden="true"><path d="M2 6a2 2 0 0 1 2-2h6l3 3h11a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2Z" /></svg>
        <span>{t(entry.name)}</span><button type="button" aria-label={t("Browse {0}", { 0: entry.name })} onClick={event => { event.stopPropagation(); setPath(entry.path); }}>›</button>
      </div>)}
    </div>
    {error && <p className="folder-picker-error" role="alert">{error}</p>}
    {listing?.truncated && <p className="folder-picker-error">{t("Only the first 500 folders are shown. Enter a path below for more.")}</p>}
    <form className="folder-picker-manual" onSubmit={event => { event.preventDefault(); if (manualPath.trim()) onChoose(manualPath.trim()); }}>
      <label htmlFor="folder-picker-path">{t("Or enter a dataset folder path")}</label>
      <div><input id="folder-picker-path" type="text" value={manualPath} onChange={event => setManualPath(event.target.value)} placeholder="/Volumes/..." autoComplete="off" />
        <button type="submit" disabled={!manualPath.trim()}>{t("Use path")}</button></div>
    </form>
    <footer><div><button type="button" onClick={onClose}>{t("Cancel")}</button><button type="button" className="folder-picker-open" disabled={loading || Boolean(error) || !listing || listing.path === "/"} onClick={() => listing && onChoose(listing.path)}>{t("Use this folder")}</button></div></footer>
  </dialog>;
}
