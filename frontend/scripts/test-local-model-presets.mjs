// Real workbench controls with disposable synthetic downloads/inference.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { resolve } from 'node:path';
import { mkdir, mkdtemp, rm, readFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { chromium, expect } from '@playwright/test';

const root = resolve(import.meta.dirname, '../..');
async function freePort() {
  const server = createServer();
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  const port = server.address().port;
  await new Promise(done => server.close(done));
  return port;
}
const webPort = await freePort(), modelPort = await freePort();
const qaRoot = await mkdtemp(resolve(tmpdir(), 'liquid-managed-presets-ui-'));
const server = spawn(process.env.LIQUID_AGENT_PYTHON || 'python', [
  resolve(root, 'tests/support/local_ui_server.py'), '--port', String(webPort), '--model-port', String(modelPort),
], { cwd: root, env: { ...process.env, PYTHONPATH: resolve(root, 'src'),
  LIQUID_LOCAL_UI_ROOT: qaRoot, LIQUID_AGENT_LOCAL_MODEL_TEST_MODE: '1',
  LIQUID_AGENT_LOCAL_MODEL_TEST_BYTES: String(32 * 1024 * 1024) }, stdio: ['ignore', 'pipe', 'pipe'] });
let logs = '', browser, page;
server.stderr.on('data', data => { logs += data.toString(); });
const base = `http://127.0.0.1:${webPort}`, endpoint = `http://127.0.0.1:${modelPort}/v1`;
const json = async path => (await fetch(base + path)).json();
const capture = async name => {
  if (!process.env.LIQUID_LOCAL_SCREENSHOTS) return;
  await mkdir(process.env.LIQUID_LOCAL_SCREENSHOTS, { recursive: true });
  await page.screenshot({ path: resolve(process.env.LIQUID_LOCAL_SCREENSHOTS, name) });
};
try {
  for (let i = 0; i < 160; i++) {
    try { if ((await fetch(base + '/api/llm/config')).ok) break; } catch {}
    if (i === 159) throw Error(logs);
    await new Promise(done => setTimeout(done, 200));
  }
  const initial = await json('/api/llm/config');
  const catalog = await json('/api/llm/local/catalog');
  const originalTags = ['qwen3.5:4b', 'qwen3.5:9b', 'qwen3.8:27b', 'muse-glimmer:30b-q4_K_M'];
  const presets = catalog.models.filter(model => !originalTags.includes(model.model));
  for (const tag of originalTags) assert.ok(catalog.models.some(model => model.model === tag), tag);
  for (const id of [
    'local-gemma4-e2b', 'local-gemma4-e4b', 'local-gemma4-12b', 'local-gemma4-26b-a4b',
    'local-gemma4-31b', 'local-qwen36-35b-a3b', 'local-nemotron3-nano-omni',
    'local-ministral3-3b', 'local-ministral3-8b', 'local-ministral3-14b',
    'local-mimo-v26-distill-9b', 'local-inkling2-mini', 'local-lfm3-omni-2b',
    'local-bonsai2-4b', 'local-bonsai2-9b',
  ]) assert.ok(presets.some(model => model.id === id), id);
  assert.equal(new Set(catalog.models.map(model => model.id)).size, catalog.models.length);
  assert.ok(catalog.models.every(model => model.setup_mode === 'install' && model.status === 'not_installed'));
  assert.ok(!catalog.models.some(model => ['local-glm46v-flash-9b', 'local-ministral3-reasoning-8b',
    'local-ministral3-reasoning-14b', 'local-step3-vl-10b'].includes(model.id)));
  assert.deepEqual(catalog.models.map(model => model.parameters_b),
    catalog.models.map(model => model.parameters_b).sort((a, b) => a - b));
  browser = await chromium.launch({ headless: true });
  page = await browser.newPage({ viewport: { width: 1440, height: 1100 }, locale: 'zh-CN' });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (/same key/i.test(message.text())) errors.push(message.text()); });
  await page.goto(base + '/#/agent');
  const selector = page.getByRole('button', { name: 'Select LLM', exact: true });
  const openLibrary = async () => {
    if (!await page.getByRole('menu').isVisible()) await selector.click();
    await page.getByRole('menuitem', { name: 'Manage local models' }).click();
    return page.getByRole('dialog', { name: 'Local model library' });
  };
  let library = await openLibrary();
  await library.getByRole('button', { name: 'Install Gemma 4 E2B', exact: true }).waitFor();
  assert.deepEqual(await library.locator('.local-model-copy strong').allTextContents(), catalog.models.map(model => model.display_name));
  assert.equal(await library.locator('form,input,select,details').count(), 0);
  assert.equal(await library.getByText('Not connected', { exact: true }).count(), 0);
  assert.equal(await library.locator('button[aria-label^="Connect "]').count(), 0);
  await capture('01-unified-download-library.png');

  // Exercise the same installation controls for every expanded preset with disposable bytes.
  const gemma = presets.find(model => model.id === 'local-gemma4-e2b');
  const abandoned = presets.find(model => model.id === 'local-gemma4-e4b');
  await library.getByRole('button', { name: `Install ${gemma.display_name}`, exact: true }).click();
  await library.getByRole('button', { name: `Pause ${gemma.display_name}`, exact: true }).click();
  await library.getByRole('button', { name: `Continue ${gemma.display_name}`, exact: true }).waitFor();
  await library.getByRole('button', { name: `Install ${abandoned.display_name}`, exact: true }).click();
  await library.getByRole('button', { name: `Pause ${abandoned.display_name}`, exact: true }).click();
  await library.getByRole('button', { name: `Abandon ${abandoned.display_name}`, exact: true }).click();
  await library.getByRole('button', { name: `Install ${abandoned.display_name}`, exact: true }).waitFor();
  for (const preset of presets.filter(model => model !== gemma && model !== abandoned)) {
    await library.getByRole('button', { name: `Install ${preset.display_name}`, exact: true }).click();
  }
  await capture('02-parallel-downloads-paused.png');
  await library.getByRole('button', { name: `Continue ${gemma.display_name}`, exact: true }).click();
  await library.getByRole('button', { name: `Install ${abandoned.display_name}`, exact: true }).click();
  for (const preset of presets) {
    await expect(library.getByRole('button', { name: `Use ${preset.display_name}`, exact: true })).toBeEnabled({ timeout: 30000 });
  }
  const installed = await json('/api/llm/local/catalog');
  assert.ok(installed.models.filter(model => presets.some(preset => preset.id === model.id)).every(model => model.status === 'installed' && model.completion_unread));
  assert.equal((await json('/api/llm/config')).active_provider, initial.active_provider);

  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({ width, height: 1000 });
    const box = await library.boundingBox();
    assert.ok(box.x >= 0 && box.x + box.width <= width + 1);
    assert.ok(await library.evaluate(element => element.scrollWidth <= element.clientWidth));
    const title = library.locator('.local-model-copy strong').filter({ hasText: 'Nemotron 3 Nano Omni' });
    assert.ok(await title.evaluate(element => element.scrollWidth <= element.clientWidth));
    if (width === 390) await capture('03-installed-mobile.png');
  }
  await page.setViewportSize({ width: 1440, height: 1100 });
  await capture('04-installed-library.png');
  await library.getByRole('button', { name: 'Close local models', exact: true }).click();

  // Attach synthetic inference to old and new installed IDs via the preserved API.
  const ministral = presets.find(model => model.id === 'local-ministral3-3b');
  for (const id of ['local-gemma4-e2b', 'local-qwen36-35b-a3b', ministral.id]) {
    const result = await fetch(base + `/api/llm/local/catalog/${id}/connect`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ base_url: endpoint }),
    });
    assert.equal(result.status, 200);
  }
  await page.reload();
  library = await openLibrary();
  const activationFailure = 'Synthetic GPU memory limit: installed files and the previous model were kept.';
  const failureRoute = async route => {
    if (route.request().method() === 'POST') await route.fulfill({status: 400,
      contentType: 'application/json', body: JSON.stringify({detail: activationFailure})});
    else await route.continue();
  };
  await page.route(base + '/api/llm/config', failureRoute);
  await library.getByRole('button', { name: 'Use Gemma 4 E2B', exact: true }).click();
  await library.getByRole('alert').filter({hasText: activationFailure}).waitFor();
  await expect(library.getByRole('button', { name: 'Use Gemma 4 E2B', exact: true })).toBeEnabled();
  assert.equal((await json('/api/llm/config')).active_provider, initial.active_provider);
  await page.unroute(base + '/api/llm/config', failureRoute);
  // A real runtime can need minutes to prepare/load. Keep the existing row
  // compact, visibly busy and protected against duplicate selection clicks.
  let releaseSelection;
  const selectionGate = new Promise(done => { releaseSelection = done; });
  const selectionRoute = async route => {
    if (route.request().method() === 'POST') await selectionGate;
    await route.continue();
  };
  await page.route(base + '/api/llm/config', selectionRoute);
  await library.getByRole('button', { name: 'Use Gemma 4 E2B', exact: true }).click();
  await library.getByRole('status').getByText('Preparing the local model for use…', { exact: true }).waitFor();
  await expect(library.getByRole('button', { name: 'Use Gemma 4 E2B', exact: true })).toBeDisabled();
  assert.equal(await library.locator('.local-model-spinner').count(), 1);
  await page.setViewportSize({width: 390, height: 1100});
  assert.ok(await library.evaluate(element => element.scrollWidth <= element.clientWidth));
  await capture('10-model-preparation.png');
  await page.setViewportSize({width: 1440, height: 1100});
  releaseSelection();
  await library.waitFor({ state: 'hidden' });
  await page.unroute(base + '/api/llm/config', selectionRoute);
  await selector.filter({ hasText: 'Gemma 4 E2B' }).waitFor();
  const prompt = 'Inspect the available privacy skill. Keep the study label ORIGIN-42 in this conversation; do not run an analysis.';
  await page.getByRole('textbox', { name: 'Message LiquidBiopsy', exact: true }).fill(prompt);
  await page.getByRole('button', { name: 'Send message', exact: true }).click();
  await page.getByText('Synthetic local server: the privacy skill guides local inspection. No scientific analysis was run.', { exact: true }).waitFor({ timeout: 30000 });
  await selector.click();
  await page.locator('.llm-local-select').filter({ hasText: 'Qwen 3.6 35B-A3B' }).click();
  await selector.filter({ hasText: 'Qwen 3.6 35B-A3B' }).waitFor();
  await selector.click();
  await page.locator('.llm-local-select').filter({ hasText: ministral.display_name }).click();
  await selector.filter({ hasText: ministral.display_name }).waitFor();
  await page.reload();
  await selector.filter({ hasText: ministral.display_name }).waitFor();
  await page.getByText(prompt, { exact: true }).waitFor();
  await capture('05-model-switch-conversation.png');

  await page.locator('.language-picker select').selectOption('zh-CN');
  const zh = JSON.parse(await readFile(resolve(root, 'frontend/src/locales/zh-CN.json'), 'utf8'));
  await page.getByRole('button', { name: zh['Select LLM'], exact: true }).click();
  await page.getByRole('menuitem', { name: '管理本地模型' }).click();
  const chinese = page.getByRole('dialog', { name: '本地模型库' });
  await page.setViewportSize({ width: 390, height: 1100 });
  await chinese.getByRole('button', { name: '安装 Qwen 3.5 4B', exact: true }).waitFor();
  assert.equal(await chinese.locator('form,input,select,details').count(), 0);
  assert.ok(await chinese.evaluate(element => element.scrollWidth <= element.clientWidth));
  await capture('06-chinese-library-mobile.png');
  await page.keyboard.press('Escape');
  await chinese.waitFor({ state: 'hidden' });
  await page.getByText(prompt, { exact: true }).waitFor();
  assert.deepEqual(errors, []);
  const receipts = await (await fetch(`http://127.0.0.1:${modelPort}/qa/receipts`)).json();
  assert.ok(receipts.verified_skills_receipts > 0);
  console.log(`All ${presets.length} expanded managed UI installs, parallel downloads, pause/resume/abandon, sorted ${catalog.models.length}-model library, original download icons/status, model-switch/reload continuity and EN/ZH 320/390/1440px layouts passed (synthetic weights/inference).`);
} catch (error) {
  console.error('Synthetic server:', logs.slice(-2000));
  if (page) console.error('UI state:', await page.locator('body').innerText().catch(() => ''));
  throw error;
} finally {
  await browser?.close();
  server.kill('SIGTERM');
  if (server.exitCode === null) await Promise.race([
    new Promise(done => server.once('exit', done)), new Promise(done => setTimeout(done, 3000)),
  ]);
  await rm(qaRoot, { recursive: true, force: true });
}
