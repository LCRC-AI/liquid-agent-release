// Real Chromium interactions with a source-mounted component and a declared
// synthetic mock API. Backend numerical/ownership proof is a separate suite.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { createServer as createNetServer } from 'node:net';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import react from '@vitejs/plugin-react';
import { chromium } from 'playwright';

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repo = resolve(frontend, '..');
const evidence = resolve(process.env.LIQUID_AGENT_DDPCR_UI_EVIDENCE_DIR || join(repo, '.design-drafts/upgrade-ddpcr-web-review-20261003/frontend'));
await mkdir(evidence, { recursive: true });
const qa = await mkdtemp(join(tmpdir(), 'liquid-ddpcr-review-ui-'));
const hash = value => createHash('sha256').update(typeof value === 'string' || Buffer.isBuffer(value) ? value : JSON.stringify(value)).digest('hex');
const ids = ['artifact:1111111111111111', 'artifact:2222222222222222', 'artifact:3333333333333333'];
const original = ids.map((id, index) => ({ id, targets: ['FAM', 'HEX'], well_id: 'synthetic-sample',
  partition_volume_nl: index === 2 ? null : .85, dilution_factor: index === 2 ? null : 2,
  calibrated: index === 0,
  rows: Array.from({ length: index === 0 ? 51 : 4 }, (_, position) => ({ event_id: position + 1,
    amplitude: [position % 4 * 1700 + 100, position % 3 * 1400 + 90],
    status: index === 0 ? position < 24 ? 'core' : position % 2 ? 'rain' : 'ambiguous' : 'unresolved',
    suggested_mask: index === 0 ? position % 4 : -1,
    suggested_targets: index === 0 ? ['FAM', 'HEX'].filter((_, bit) => position % 4 & (1 << bit)) : [] })) }));
const originalHash = hash(original);
const histories = new Map(ids.map(id => [id, []]));
const posts = [];
let server, browser, port;
const checks = [];
const requests = [];
const errors = [];
const sourcePaths = ['src/DropletReview.tsx', 'src/DropletReview.css', 'scripts/test-ddpcr-review.mjs'];
const sourceHashes = Object.fromEntries(await Promise.all(sourcePaths.map(async path => [path, hash(await readFile(join(frontend, path)))])));
const fixture = id => original.find(item => item.id === id);
function resultPage(url) {
  const item = fixture(url.searchParams.get('artifact_id'));
  if (!item) throw new Error('Unknown fixture artifact');
  const status = url.searchParams.get('status');
  const offset = Number(url.searchParams.get('offset'));
  const limit = Number(url.searchParams.get('limit'));
  const rows = item.rows.filter(row => status === 'all' || row.status === status);
  const records = histories.get(item.id);
  const counts = Object.fromEntries(['core', 'rain', 'ambiguous', 'rejected', 'unresolved'].map(key => [key, item.rows.filter(row => row.status === key).length]));
  return { classification_sha256: hash(item), classification_file_sha256: hash(JSON.stringify(item, null, 2)),
    targets: item.targets, wells: [{ index: 0, well_id: item.well_id, sample_id: 'synthetic-source', total_events: item.rows.length,
      status_counts: counts, partition_volume_nl: item.partition_volume_nl, dilution_factor: item.dilution_factor,
      plot_url: '/api/session/fixture/amplitude.png' }], well_index: 0,
    rows: rows.slice(offset, offset + limit), filtered_total: rows.length, total_events: item.rows.length,
    calibration: { ready: item.calibrated, reason: item.calibrated ? 'Declared synthetic controls' : 'Controls unknown' },
    quantitative_ready: item.partition_volume_nl !== null,
    latest_review: records.length ? { review_sha256: records.at(-1).review_sha256, review: records.at(-1).review } : null };
}
function accept(body) {
  const item = fixture(body.artifact_id), records = histories.get(body.artifact_id);
  assert(item && body.confirmed === true);
  assert.equal(body.classification_sha256, hash(item));
  assert.equal(body.classification_file_sha256, hash(JSON.stringify(item, null, 2)));
  assert.equal(body.previous_review_sha256, records.at(-1)?.review_sha256 ?? null);
  assert.equal(body.revision, records.length + 1);
  assert(item.partition_volume_nl && item.dilution_factor);
  assert(body.reviewer.trim() && body.label_evidence.trim());
  assert(item.calibrated || body.default_decision === 'exclude');
  const overrides = new Map(body.overrides.map(row => [row.event_id, row]));
  const targetCounts = Object.fromEntries(item.targets.map(target => [target, 0]));
  let accepted = 0;
  for (const event of item.rows) {
    const edit = overrides.get(event.event_id);
    if (edit) { assert.equal(edit.well_id, item.well_id); assert(edit.reason.trim()); assert(edit.targets.every(target => item.targets.includes(target))); }
    const targets = edit ? edit.decision === 'accept' ? edit.targets : null : body.default_decision === 'accept_core_suggestions' && event.status === 'core' ? event.suggested_targets : null;
    if (targets !== null) { accepted++; for (const target of targets) targetCounts[target]++; }
  }
  assert(accepted > 0);
  const counts = item.targets.map(target => ({ target, positive_partitions: targetCounts[target], total_partitions: accepted }));
  const review = { revision: body.revision, reviewer: body.reviewer, label_evidence: body.label_evidence,
    default_decision: body.default_decision, overrides: structuredClone(body.overrides) };
  const review_sha256 = hash({ review, source: body.classification_sha256, previous: body.previous_review_sha256 });
  const result = { revision: body.revision, review_sha256, counts,
    quantification: counts.map(row => ({ ...row, estimate: row.positive_partitions === accepted ? null : -Math.log(1 - row.positive_partitions / accepted),
      qc_flag: row.positive_partitions === accepted ? 'saturated' : row.positive_partitions === 0 ? 'zero_positive' : 'finite' })),
    artifacts: ['review.json', 'reviewed_partitions.csv', 'quantification.csv', 'report.md'], report_artifact_id: 'artifact:9999999999999999' };
  records.push({ review_sha256, review }); posts.push(structuredClone(body));
  return result;
}

try {
  await writeFile(join(qa, 'main.tsx'), `import React from 'react';
import {createRoot} from 'react-dom/client';
import {DropletReview} from '/@fs/${frontend}/src/DropletReview.tsx';
import '/@fs/${frontend}/src/styles.css';
import '/@fs/${frontend}/src/theme.css';
function Harness(){const [id,setId]=React.useState(null);return <><main><h1>Synthetic component acceptance</h1>${ids.map((id, index) => `<button onClick={()=>setId('${id}')}>Open fixture ${index + 1}</button>`).join('')}<pre id="saved-result"/></main>{id&&<DropletReview sessionId="fixture" artifactId={id} onClose={()=>setId(null)} onSaved={result=>{document.querySelector('#saved-result').textContent=JSON.stringify(result)}}/>}</>};
createRoot(document.getElementById('root')).render(<Harness/>);`);
  const mockPlugin = { name: 'isolated-ddpcr-ui-fixture', configureServer(dev) {
    dev.middlewares.use(async (request, response, next) => {
    const url = new URL(request.url, 'http://127.0.0.1');
    if (url.pathname === '/') {
      const html = await dev.transformIndexHtml('/', `<html><head><meta name="viewport" content="width=device-width,initial-scale=1"/><style>body{margin:0}main{padding:12px}#saved-result{white-space:pre-wrap;overflow-wrap:anywhere}</style></head><body><div id="root"></div><script type="module" src="/@fs/${qa}/main.tsx"></script></body></html>`);
      response.setHeader('Content-Type', 'text/html'); response.end(html); return;
    }
    if (url.pathname === '/api/session/fixture/amplitude.png') {
      // The 1px image is a declared UI fixture, never a scientific plot oracle.
      response.setHeader('Content-Type', 'image/png'); response.end(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=', 'base64')); return;
    }
    if (url.pathname !== '/api/session/fixture/ddpcr-review') { next(); return; }
    try {
      response.setHeader('Content-Type', 'application/json');
      if (request.method === 'GET') response.end(JSON.stringify(resultPage(url)));
      else { let raw = ''; for await (const chunk of request) raw += chunk; response.end(JSON.stringify(accept(JSON.parse(raw)))); }
    } catch (error) { response.statusCode = 409; response.end(JSON.stringify({ detail: String(error) })); }
    });
  } };
  const allocator = createNetServer();
  await new Promise((done, fail) => { allocator.once('error', fail); allocator.listen(0, '127.0.0.1', done); });
  const testPort = allocator.address().port;
  await new Promise(done => allocator.close(done));
  server = await createServer({ root: frontend, configFile: false, plugins: [react(), mockPlugin],
    resolve: { alias: { react: join(frontend, 'node_modules/react'), 'react-dom': join(frontend, 'node_modules/react-dom') } },
    server: { host: '127.0.0.1', port: testPort, strictPort: true, fs: { allow: [frontend, qa] } } });
  await server.listen(); port = server.httpServer.address().port;
  assert.notEqual(port, 8765);
  browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(String(error)));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  page.on('request', request => requests.push({ method: request.method(), origin: new URL(request.url()).origin, path: new URL(request.url()).pathname }));
  await page.goto(`http://127.0.0.1:${port}`);
  const dialog = page.getByRole('dialog', { name: 'Review droplets', exact: true });
  const save = dialog.getByRole('button', { name: 'Save review and quantify', exact: true });
  async function confirmationBounds(label) {
    const confirmation = dialog.getByLabel('Confirm human droplet review', { exact: true });
    await confirmation.scrollIntoViewIfNeeded();
    const geometry = await confirmation.evaluate(input => {
      const box = input.getBoundingClientRect(), row = input.parentElement.getBoundingClientRect(), text = input.parentElement.querySelector('span').getBoundingClientRect();
      return { inputWidth: box.width, inputHeight: box.height, labelWidth: row.width, labelHeight: row.height, labelRight: row.right,
        textLeft: text.left, textRight: text.right, textWidth: text.width, inputRight: box.right };
    });
    assert(geometry.inputWidth >= 12 && geometry.inputWidth <= 14 && geometry.inputHeight >= 12 && geometry.inputHeight <= 14, JSON.stringify(geometry));
    assert(geometry.textLeft >= geometry.inputRight && geometry.textRight <= geometry.labelRight + 1 && geometry.textWidth >= geometry.labelWidth * .8, JSON.stringify(geometry));
    assert(geometry.labelHeight <= 100, JSON.stringify(geometry));
    await confirmation.locator('..').screenshot({ path: join(evidence, `confirmation-${label}.png`) });
    return geometry;
  }
  async function loaded() { await dialog.waitFor(); await dialog.locator('.droplet-review-table-wrap tr').nth(1).waitFor(); await page.waitForFunction(() => document.querySelector('.droplet-review')?.getAttribute('aria-busy') === 'false'); }
  async function selectEvent(id) { await dialog.getByRole('button', { name: `Review droplet ${id}`, exact: true }).click(); }
  async function manual(id, target, reason) {
    await selectEvent(id); await dialog.getByLabel('Manual decision', { exact: true }).selectOption('accept');
    const group = dialog.getByRole('group', { name: 'Accepted targets', exact: true });
    for (const label of ['FAM', 'HEX']) await group.getByLabel(label, { exact: true }).setChecked(label === target);
    await dialog.getByLabel('Reason for this decision', { exact: true }).fill(reason);
  }
  await page.getByRole('button', { name: 'Open fixture 1', exact: true }).click(); await loaded();
  assert.equal(posts.length, 0); assert(await save.isDisabled());
  assert.equal(await dialog.getByLabel('Unedited droplets', { exact: true }).inputValue(), 'exclude');
  assert.equal(await dialog.getByLabel('Confirm human droplet review', { exact: true }).isChecked(), false);
  await dialog.getByLabel('Unedited droplets', { exact: true }).selectOption('accept_core_suggestions');
  await dialog.getByRole('button', { name: 'Next', exact: true }).click(); await loaded();
  await manual(26, 'FAM', 'Synthetic manual amplitude inspection');
  await dialog.getByRole('button', { name: 'Previous', exact: true }).click(); await loaded();
  await dialog.getByLabel('Show droplets', { exact: true }).selectOption('rain'); await loaded();
  await selectEvent(26); assert.equal(await dialog.getByLabel('Reason for this decision', { exact: true }).inputValue(), 'Synthetic manual amplitude inspection');
  assert.equal(await dialog.getByRole('group', { name: 'Accepted targets', exact: true }).getByLabel('FAM').isChecked(), true);
  checks.push('draft survives pages and status filters; no automatic acceptance or POST');
  await dialog.getByLabel('Reviewer', { exact: true }).fill('Synthetic operator');
  await dialog.getByLabel('Label evidence', { exact: true }).fill('Engineering fixture review only; no expert physical calibration');
  const desktopConfirmation = await confirmationBounds('desktop');
  assert(await save.isDisabled()); await dialog.getByLabel('Confirm human droplet review', { exact: true }).check(); await save.click();
  await dialog.getByText('Review 1 saved', { exact: true }).waitFor(); await page.waitForFunction(() => JSON.parse(document.querySelector('#saved-result').textContent).revision === 1);
  assert.equal(posts.length, 1); assert.equal(posts[0].overrides.length, 1); assert.equal(posts[0].overrides[0].event_id, 26);
  assert.equal(posts[0].classification_file_sha256, hash(JSON.stringify(original[0], null, 2)));
  const firstReviewHash = hash(histories.get(ids[0])[0]);
  await dialog.getByRole('button', { name: 'Close droplet review', exact: true }).click();
  await page.getByRole('button', { name: 'Open fixture 1', exact: true }).click(); await loaded();
  assert(await save.isDisabled()); assert.equal(await dialog.getByLabel('Confirm human droplet review', { exact: true }).isChecked(), false);
  await manual(1, 'HEX', 'Synthetic corrected event label');
  await dialog.getByLabel('Confirm human droplet review', { exact: true }).check(); await save.click();
  await dialog.getByText('Review 2 saved', { exact: true }).waitFor();
  assert.equal(posts[1].revision, 2); assert.equal(posts[1].previous_review_sha256, histories.get(ids[0])[0].review_sha256);
  assert.equal(hash(histories.get(ids[0])[0]), firstReviewHash);
  assert.equal(hash(original), originalHash);
  checks.push('explicit confirm, exact content/file/prior hashes, immutable revision and correction');
  await dialog.getByRole('button', { name: 'Close droplet review', exact: true }).click();
  await page.getByRole('button', { name: 'Open fixture 2', exact: true }).click(); await loaded();
  assert.equal(await dialog.getByLabel('Reviewer', { exact: true }).inputValue(), '');
  const unavailableCore = dialog.getByLabel('Unedited droplets', { exact: true }).locator('option[value="accept_core_suggestions"]');
  // Playwright's element-disabled matcher does not model a native option's
  // own selection flag; inspect the actual HTML option disabling boundary.
  assert.equal(await unavailableCore.evaluate(option => option.disabled), true);
  await dialog.getByLabel('Reviewer', { exact: true }).fill('Synthetic operator');
  await dialog.getByLabel('Label evidence', { exact: true }).fill('Explicit manual synthetic labels; controls unknown');
  for (const id of [1, 2, 3, 4]) await manual(id, 'FAM', 'Manually reviewed synthetic event');
  await page.setViewportSize({ width: 390, height: 844 });
  const bounds = await dialog.evaluate(element => ({ width: element.getBoundingClientRect().width, scroll: element.scrollWidth, client: element.clientWidth, body: document.documentElement.scrollWidth, viewport: innerWidth }));
  assert(bounds.scroll <= bounds.client + 1 && bounds.body <= bounds.viewport + 1, JSON.stringify(bounds));
  await dialog.screenshot({ path: join(evidence, 'manual-review-390.png') });
  const narrowConfirmation = await confirmationBounds('390');
  await dialog.getByLabel('Confirm human droplet review', { exact: true }).check(); await save.click();
  await dialog.getByText('Review 1 saved', { exact: true }).waitFor();
  const actualMock = JSON.parse(await page.locator('#saved-result').textContent());
  assert.deepEqual(actualMock.counts.map(row => row.positive_partitions), [4, 0]);
  assert.deepEqual(actualMock.quantification.map(row => row.qc_flag), ['saturated', 'zero_positive']);
  checks.push('unknown-control manual labels; isolated artifact draft; 390px layout; mock zero/saturation payload');
  await dialog.getByRole('button', { name: 'Close droplet review', exact: true }).click();
  await page.getByRole('button', { name: 'Open fixture 3', exact: true }).click(); await loaded();
  assert(await save.isDisabled());
  assert(await dialog.getByText(/Quantification needs actual partition volume/).isVisible());
  assert.equal(await dialog.getByLabel('Reviewer', { exact: true }).inputValue(), '');
  await page.keyboard.press('Escape'); assert.equal(await dialog.count(), 0);
  assert.equal(posts.length, 3); assert.deepEqual(errors, []);
  assert(requests.every(item => item.origin === `http://127.0.0.1:${port}`), 'Reviews stay on the local service');
  const apiPaths = [...new Set(requests.map(item => item.path).filter(path => path.startsWith('/api/')))].sort();
  assert.deepEqual(apiPaths, ['/api/session/fixture/amplitude.png', '/api/session/fixture/ddpcr-review']);
  checks.push('missing volume gate, clean scope reset, Escape close, no model routes or browser errors');
  const sourceAfter = Object.fromEntries(await Promise.all(sourcePaths.map(async path => [path, hash(await readFile(join(frontend, path)))])));
  assert.deepEqual(sourceAfter, sourceHashes);
  await writeFile(join(evidence, 'receipt.json'), JSON.stringify({ passed: true, evidence_kind: 'real Chromium source component with synthetic mock API',
    not_claimed: ['real backend numerical validation', 'expert reviewed physical droplets', 'clinical calibration'], checks,
    source_sha256: sourceHashes, mock_classification_sha256_before: originalHash, mock_classification_sha256_after: hash(original),
    immutable_first_review_sha256: firstReviewHash, explicit_posts: posts.length, mock_results: actualMock,
    qa, pid: process.pid, vite_port: port, external_model_requests: 0, browser_errors: errors,
    app_global_styles_included: true, confirmation_bounds: { desktop: desktopConfirmation, narrow390: narrowConfirmation } }, null, 2));
  console.log(JSON.stringify({ passed: true, checks, evidence, vite_port: port, explicit_posts: posts.length }, null, 2));
} catch (error) {
  await writeFile(join(evidence, `failure-${Date.now()}.json`), JSON.stringify({ error: String(error), stack: error.stack, qa, pid: process.pid, port, posts, errors, requests }, null, 2));
  throw error;
} finally {
  await browser?.close(); await server?.close(); await rm(qa, { recursive: true, force: true });
  await writeFile(join(evidence, 'cleanup.json'), JSON.stringify({ qa, removed: true, vite_port: port, vite_server_closed: true, browser_closed: true, reserved_port_8765_used: false }, null, 2));
}
