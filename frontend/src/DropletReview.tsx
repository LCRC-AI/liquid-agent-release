import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { t } from './i18n';
import './DropletReview.css';

type Status = 'all' | 'core' | 'rain' | 'ambiguous' | 'rejected' | 'unresolved';
type Decision = 'accept' | 'exclude';
type Override = { well_id: string; event_id: number; decision: Decision; targets: string[]; reason: string };
type Row = { event_id: number; amplitude: [number, number]; status: Exclude<Status, 'all'>; suggested_targets: string[]; suggested_mask: number };
type Well = { index: number; well_id: string; sample_id: string; total_events: number; status_counts: Record<string, number>;
  partition_volume_nl: number | null; dilution_factor: number | null; plot_url?: string | null };
type Review = { revision: number; reviewer: string; label_evidence: string; default_decision: 'exclude' | 'accept_core_suggestions'; overrides: Override[] };
type ReviewPage = { classification_sha256: string; classification_file_sha256: string; targets: string[]; wells: Well[];
  well_index: number; rows: Row[]; filtered_total: number; total_events: number; calibration: { ready: boolean; reason?: string };
  quantitative_ready: boolean; quantitative_reason?: string; latest_review: null | { review_sha256: string; review: Review } };
export type DropletReviewSaved = { revision: number; review_sha256: string;
  counts: Array<{ target: string; positive_partitions: number; total_partitions: number }>;
  quantification: unknown; artifacts: Array<{ name?: string; path?: string; id?: string }> | string[]; report_artifact_id?: string };
type Props = { sessionId: string; artifactId: string; onClose: () => void; onSaved: (result: DropletReviewSaved) => void | Promise<void> };

const PAGE_SIZE = 25;
const STATUSES: Status[] = ['all', 'core', 'rain', 'ambiguous', 'rejected', 'unresolved'];
const statusLabels: Record<Status, string> = { all: 'All droplets', core: 'Core', rain: 'Rain', ambiguous: 'Ambiguous', rejected: 'Rejected', unresolved: 'Unresolved' };
const keyFor = (well: string, event: number) => JSON.stringify([well, event]);
function numberText(value: number | null | undefined) { return value == null ? t('Unknown') : String(value); }
function localPlot(value?: string | null) {
  if (!value) return undefined;
  try { const parsed = new URL(value, window.location.origin); return parsed.origin === window.location.origin && parsed.pathname.startsWith('/api/session/') ? parsed.pathname + parsed.search : undefined; }
  catch { return undefined; }
}
async function responseJSON(response: Response) {
  const value = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof value?.detail === 'string' ? value.detail.slice(0, 800) : t('The droplet review could not be completed.'));
  return value;
}

/** Local operator interaction only. This component never calls the agent or a model. */
export function DropletReview({ sessionId, artifactId, onClose, onSaved }: Props) {
  return <DropletReviewContent key={JSON.stringify([sessionId, artifactId])} sessionId={sessionId} artifactId={artifactId} onClose={onClose} onSaved={onSaved} />;
}
function DropletReviewContent({ sessionId, artifactId, onClose, onSaved }: Props) {
  const [page, setPage] = useState<ReviewPage | null>(null);
  const [wellIndex, setWellIndex] = useState(0);
  const [status, setStatus] = useState<Status>('all');
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [draft, setDraft] = useState<Record<string, Override>>({});
  const [reviewer, setReviewer] = useState('');
  const [evidence, setEvidence] = useState('');
  const [policy, setPolicy] = useState<Review['default_decision']>('exclude');
  const [confirmed, setConfirmed] = useState(false);
  const [selected, setSelected] = useState<Row | null>(null);
  const [saved, setSaved] = useState<DropletReviewSaved | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [plotFailed, setPlotFailed] = useState(false);
  const dialog = useRef<HTMLDivElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const alive = useRef(true);
  const busyRef = useRef(false);
  const loadVersion = useRef(0);
  const initialized = useRef(false);
  const identity = useRef<{ content: string; file: string; previous: string | null; revision: number } | null>(null);
  const submitAbort = useRef<AbortController | null>(null);
  const onCloseRef = useRef(onClose); onCloseRef.current = onClose;
  const endpoint = `/api/session/${encodeURIComponent(sessionId)}/ddpcr-review`;

  useEffect(() => {
    alive.current = true;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    closeButton.current?.focus();
    const keyboard = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busyRef.current) { event.preventDefault(); onCloseRef.current(); }
      if (event.key !== 'Tab' || !dialog.current) return;
      const items = [...dialog.current.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),[tabindex="0"]')].filter(item => item.getClientRects().length);
      const first = items[0], last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener('keydown', keyboard);
    return () => { alive.current = false; ++loadVersion.current; submitAbort.current?.abort(); document.body.style.overflow = overflow; document.removeEventListener('keydown', keyboard); if (previous?.isConnected) previous.focus(); };
  }, []);

  useEffect(() => {
    const version = ++loadVersion.current;
    const controller = new AbortController();
    setLoading(true); setError(''); setSelected(null); setPlotFailed(false);
    const query = new URLSearchParams({ artifact_id: artifactId, well_index: String(wellIndex), status, offset: String(offset), limit: String(PAGE_SIZE) });
    void fetch(`${endpoint}?${query}`, { signal: controller.signal, cache: 'no-store' }).then(responseJSON).then((data: ReviewPage) => {
      if (!alive.current || version !== loadVersion.current) return;
      if (!data || !Array.isArray(data.rows) || !Array.isArray(data.wells) || !Array.isArray(data.targets) || !/^[a-f0-9]{64}$/.test(data.classification_sha256) || !/^[a-f0-9]{64}$/.test(data.classification_file_sha256)) throw new Error(t('The review response is incomplete. Reload the owned result.'));
      const current = identity.current;
      const previous = data.latest_review?.review_sha256 ?? null;
      if (current && (current.content !== data.classification_sha256 || current.file !== data.classification_file_sha256 || current.previous !== previous)) throw new Error(t('This result or its review changed. Close and reopen the review before continuing.'));
      if (!initialized.current) {
        const old = data.latest_review?.review;
        identity.current = { content: data.classification_sha256, file: data.classification_file_sha256, previous, revision: (old?.revision ?? 0) + 1 };
        if (old) { setReviewer(old.reviewer); setEvidence(old.label_evidence); setPolicy(old.default_decision); setDraft(Object.fromEntries(old.overrides.map(item => [keyFor(item.well_id, item.event_id), item]))); }
        initialized.current = true;
      }
      setPage(data);
    }).catch((reason: unknown) => {
      if (alive.current && version === loadVersion.current && !controller.signal.aborted) { setError(reason instanceof Error ? reason.message : t('The droplet review could not be loaded.')); setPage(null); }
    }).finally(() => { if (alive.current && version === loadVersion.current) setLoading(false); });
    return () => controller.abort();
  }, [endpoint, artifactId, wellIndex, status, offset, refresh]);

  const well = page?.wells.find(item => item.index === wellIndex) ?? page?.wells[wellIndex];
  const edit = selected && well ? draft[keyFor(well.well_id, selected.event_id)] : undefined;
  const changeDecision = (value: string) => {
    if (!selected || !well) return;
    const key = keyFor(well.well_id, selected.event_id);
    setConfirmed(false); setSaved(null);
    setDraft(current => {
      const next = { ...current };
      if (value === 'default') delete next[key];
      else next[key] = { well_id: well.well_id, event_id: selected.event_id, decision: value as Decision, targets: value === 'accept' ? current[key]?.targets ?? [] : [], reason: current[key]?.reason ?? '' };
      return next;
    });
  };
  const changeOverride = (update: Partial<Override>) => {
    if (!selected || !well || !edit) return;
    const key = keyFor(well.well_id, selected.event_id);
    setConfirmed(false); setSaved(null);
    setDraft(current => ({ ...current, [key]: { ...current[key], ...update } }));
  };
  const overrides = Object.values(draft);
  const accepted = overrides.some(item => item.decision === 'accept') || policy === 'accept_core_suggestions';
  const validReasons = overrides.every(item => item.reason.trim());
  const validControls = policy !== 'accept_core_suggestions' || page?.calibration.ready === true;
  const canSave = !loading && !busy && !!page?.quantitative_ready && !!identity.current && !!reviewer.trim() && !!evidence.trim() && accepted && validReasons && validControls && confirmed;
  const submit = async () => {
    if (!canSave || busyRef.current || !identity.current) return;
    busyRef.current = true; setBusy(true); setError('');
    const controller = new AbortController(); submitAbort.current = controller;
    const bound = identity.current;
    try {
      const result = await fetch(endpoint, { method: 'POST', signal: controller.signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
        artifact_id: artifactId, classification_sha256: bound.content, classification_file_sha256: bound.file,
        previous_review_sha256: bound.previous, revision: bound.revision, reviewer: reviewer.trim(), label_evidence: evidence.trim(),
        default_decision: policy, overrides: overrides.map(item => ({ ...item, reason: item.reason.trim() })), confirmed: true,
      }) }).then(responseJSON) as DropletReviewSaved;
      if (!alive.current) return;
      setSaved(result); setConfirmed(false);
      identity.current = { ...bound, previous: result.review_sha256, revision: result.revision + 1 };
      setRefresh(value => value + 1);
      try { await onSaved(result); }
      catch { if (alive.current) setError(t('Review saved. Refresh Results to see the new files.')); }
    } catch (reason) { if (alive.current && !controller.signal.aborted) setError(reason instanceof Error ? reason.message : t('The droplet review could not be completed.')); }
    finally { busyRef.current = false; if (alive.current) setBusy(false); }
  };
  const plot = localPlot(well?.plot_url);

  return createPortal(<div className="droplet-review-backdrop">
    <div ref={dialog} className="droplet-review" role="dialog" aria-modal="true" aria-label={t('Review droplets')} aria-busy={loading || busy}>
      <header className="droplet-review-header"><h2>{t('Review droplets')}</h2><button ref={closeButton} type="button" disabled={busy} aria-label={t('Close droplet review')} onClick={onClose}>×</button></header>
      <p className="droplet-review-note">{t('Local research review. Suggestions are not accepted counts or clinical evidence.')}</p>
      {identity.current && <p className="droplet-review-note">{t('Review revision {revision}. Earlier records remain unchanged.', { revision: identity.current.revision })}</p>}
      {error && <p role="alert" className="droplet-review-error">{error}</p>}
      {loading && <p role="status" className="droplet-review-note">{t('Loading owned droplet results...')}</p>}
      {page && <>
        <div className="droplet-review-toolbar">
          <label className="droplet-review-field"><span>{t('Well')}</span><select aria-label={t('Well')} disabled={loading || busy} value={wellIndex} onChange={event => { setWellIndex(Number(event.target.value)); setOffset(0); }}>
            {page.wells.map(item => <option key={item.index} value={item.index}>{item.well_id}</option>)}
          </select></label>
          <label className="droplet-review-field"><span>{t('Show droplets')}</span><select aria-label={t('Show droplets')} disabled={loading || busy} value={status} onChange={event => { setStatus(event.target.value as Status); setOffset(0); }}>
            {STATUSES.map(item => <option key={item} value={item}>{t(statusLabels[item])}</option>)}
          </select></label>
          <label className="droplet-review-field"><span>{t('Unedited droplets')}</span><select aria-label={t('Unedited droplets')} disabled={busy || loading} value={policy} onChange={event => { setPolicy(event.target.value as Review['default_decision']); setConfirmed(false); setSaved(null); }}>
            <option value="exclude">{t('Exclude from accepted counts')}</option>
            <option value="accept_core_suggestions" disabled={!page.calibration.ready}>{t('Accept calibrated core suggestions')}</option>
          </select></label>
        </div>
        <p className="droplet-review-note">{page.calibration.ready ? t('Core suggestions can be accepted explicitly. Rain and other uncertain droplets still need manual decisions.') : t('Controls are unresolved. Automatic target labels cannot be accepted; explicit manual event decisions require your own evidence.')}</p>
        {well && <>
          <div className="droplet-review-counts"><span>{t('{count} total droplets', { count: well.total_events })}</span>
            {STATUSES.filter(item => item !== 'all').map(item => <span key={item}>{t(statusLabels[item])}: {well.status_counts[item] ?? 0}</span>)}
          </div>
          <p className="droplet-review-note">{t('Recorded partition volume (nL)')}: {numberText(well.partition_volume_nl)} · {t('Recorded dilution factor')}: {numberText(well.dilution_factor)}</p>
          {!page.quantitative_ready && <p className="droplet-review-error" role="status">{t('Quantification needs actual partition volume and dilution for every sample well. Supply them in a fresh clustering contract; existing results stay unchanged.')}</p>}
          <div className="droplet-review-data">
            <div className="droplet-review-plot"><figure>{plot && !plotFailed ? <img src={plot} alt={t('Actual amplitude plot for the selected well')} onError={() => setPlotFailed(true)} /> : <p className="droplet-review-note">{t('The amplitude plot is unavailable. Actual amplitude values remain in the table.')}</p>}
              <figcaption className="droplet-review-note">{t('Initial classifications. Manual decisions preserve the original amplitudes and labels.')}</figcaption>
            </figure></div>
            <div className="droplet-review-list">
              <div className="droplet-review-table-wrap"><table><thead><tr><th>{t('Droplet')}</th><th>{t('Channel 1')}</th><th>{t('Channel 2')}</th><th>{t('Initial status')}</th><th>{t('Decision')}</th></tr></thead><tbody>
                {page.rows.map(row => { const decision = draft[keyFor(well.well_id, row.event_id)]; return <tr key={row.event_id} data-selected={selected?.event_id === row.event_id}>
                  <td><button type="button" disabled={busy || loading} aria-label={t('Review droplet {id}', { id: row.event_id })} onClick={() => setSelected(row)}>{row.event_id}</button></td>
                  <td>{row.amplitude[0]}</td><td>{row.amplitude[1]}</td><td>{t(statusLabels[row.status])}</td>
                  <td>{decision ? t(decision.decision === 'accept' ? 'Manually accepted' : 'Excluded') : t('Default policy')}</td>
                </tr>; })}
              </tbody></table>{page.rows.length === 0 && <p className="droplet-review-note">{t('No droplets match this filter.')}</p>}</div>
              <div className="droplet-review-pagination"><button type="button" disabled={loading || busy || offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>{t('Previous')}</button>
                <span>{t('{start}–{end} of {count}', { start: page.filtered_total ? offset + 1 : 0, end: Math.min(offset + page.rows.length, page.filtered_total), count: page.filtered_total })}</span>
                <button type="button" disabled={loading || busy || offset + page.rows.length >= page.filtered_total} onClick={() => setOffset(offset + PAGE_SIZE)}>{t('Next')}</button>
              </div>
            </div>
          </div>
          {selected && <section className="droplet-review-editor" aria-label={t('Manual droplet decision')}>
            <header><h3>{t('Droplet {id}', { id: selected.event_id })}</h3><span>{t('Initial suggestion')}: {selected.suggested_mask < 0 ? t('Unresolved') : selected.suggested_targets.length ? selected.suggested_targets.join(', ') : t('Negative')}</span></header>
            <label className="droplet-review-field"><span>{t('Manual decision')}</span><select aria-label={t('Manual decision')} disabled={busy} value={edit?.decision ?? 'default'} onChange={event => changeDecision(event.target.value)}>
              <option value="default">{t('Use default policy')}</option><option value="accept">{t('Accept with my target labels')}</option><option value="exclude">{t('Exclude this droplet')}</option>
            </select></label>
            {edit?.decision === 'accept' && <div className="droplet-review-targets" role="group" aria-label={t('Accepted targets')}>
              {page.targets.map(target => <label key={target} className="droplet-review-check"><input type="checkbox" disabled={busy} checked={edit.targets.includes(target)} onChange={event => changeOverride({ targets: event.target.checked ? [...edit.targets, target] : edit.targets.filter(item => item !== target) })} />{target}</label>)}
              <span className="droplet-review-note">{t('No selected targets means a manually accepted negative droplet.')}</span>
            </div>}
            {edit && <label className="droplet-review-field"><span>{t('Reason for this decision')}</span><input aria-label={t('Reason for this decision')} maxLength={300} value={edit.reason} disabled={busy} onChange={event => changeOverride({ reason: event.target.value })} /></label>}
            <p className="droplet-review-note">{t('Manual decisions stay in this draft when you change pages, wells or filters.')}</p>
          </section>}
        </>}
        <section className="droplet-review-reviewer">
          <label className="droplet-review-field"><span>{t('Reviewer')}</span><input aria-label={t('Reviewer')} autoComplete="off" maxLength={300} value={reviewer} disabled={busy} onChange={event => { setReviewer(event.target.value); setConfirmed(false); }} /></label>
          <label className="droplet-review-field"><span>{t('Label evidence')}</span><textarea aria-label={t('Label evidence')} maxLength={300} value={evidence} disabled={busy} onChange={event => { setEvidence(event.target.value); setConfirmed(false); }} /></label>
          <p className="droplet-review-note">{t('{count} manual decisions in this draft.', { count: overrides.length })} {t('Only accepted partitions enter the denominator. Exclusions and false-positive uncertainty remain recorded.')}</p>
          <label className="droplet-review-check"><input type="checkbox" aria-label={t('Confirm human droplet review')} disabled={busy || loading} checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
            <span>{t('I have reviewed these decisions and their supporting evidence. Save my review and quantify only the accepted partitions.')}</span>
          </label>
        </section>
      </>}
      {saved && <section className="droplet-review-saved" role="status"><strong>{t('Review {revision} saved', { revision: saved.revision })}</strong><p>{t('Reviewed counts and the quantitative report are now in Results. Earlier reviews remain unchanged.')}</p>
        <ul>{saved.counts.map((item, index) => <li key={index}>{item.target}: {item.positive_partitions} / {item.total_partitions} {t('accepted partitions')}</li>)}</ul>
      </section>}
      <footer className="droplet-review-footer"><span className="droplet-review-note">{t('No clinical threshold or MRD conclusion is assigned.')}</span><button type="button" className="droplet-review-primary" disabled={!canSave} onClick={() => void submit()}>{busy ? t('Saving review...') : t('Save review and quantify')}</button></footer>
    </div>
  </div>, document.body);
}
