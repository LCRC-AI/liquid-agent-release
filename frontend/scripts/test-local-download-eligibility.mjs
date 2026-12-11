// Production download eligibility on a low-memory Mac, with disposable bytes.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { resolve } from 'node:path';
import { mkdir, mkdtemp, rm, stat } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { chromium, expect } from '@playwright/test';

const root = resolve(import.meta.dirname, '../..');
async function freePort() {
  const socket = createServer();
  await new Promise(done => socket.listen(0, '127.0.0.1', done));
  const port = socket.address().port;
  await new Promise(done => socket.close(done));
  return port;
}
const webPort = await freePort(), modelPort = await freePort();
const qaRoot = await mkdtemp(resolve(tmpdir(), 'liquid-download-eligibility-ui-'));
const server = spawn(process.env.LIQUID_AGENT_PYTHON || 'python', [
  resolve(root, 'tests/support/local_ui_server.py'), '--port', String(webPort), '--model-port', String(modelPort),
], { cwd: root, env: { ...process.env, PYTHONPATH: resolve(root, 'src'),
  LIQUID_LOCAL_UI_ROOT: qaRoot, LIQUID_AGENT_LOCAL_MODEL_TEST_MODE: '1',
  LIQUID_LOCAL_UI_REAL_DOWNLOAD_ELIGIBILITY: '1',
  LIQUID_AGENT_LOCAL_MODEL_TEST_BYTES: String(32 * 1024 * 1024) }, stdio: ['ignore', 'pipe', 'pipe'] });
const serverExited = new Promise(done => server.once('exit', done));
let logs = '', browser, page;
server.stderr.on('data', data => { logs += data.toString(); });
const base = `http://127.0.0.1:${webPort}`;
const catalog = async () => {
  const response = await fetch(base + '/api/llm/local/catalog');
  assert.ok(response.ok);
  return response.json();
};
const rowFor = async id => (await catalog()).models.find(model => model.id === id);
async function waitFor(check, description) {
  for (let attempt = 0; attempt < 120; attempt++) {
    const result = await check();
    if (result) return result;
    await new Promise(done => setTimeout(done, 50));
  }
  throw new Error(`Timed out: ${description}`);
}
async function exists(path) {
  try { return await stat(path); } catch (error) {
    if (error.code === 'ENOENT') return null;
    throw error;
  }
}
async function capture(name) {
  if (!process.env.LIQUID_LOCAL_SCREENSHOTS) return;
  await mkdir(process.env.LIQUID_LOCAL_SCREENSHOTS, { recursive: true });
  await page.screenshot({ path: resolve(process.env.LIQUID_LOCAL_SCREENSHOTS, name) });
}
try {
  for (let attempt = 0; attempt < 160; attempt++) {
    try { if ((await fetch(base + '/api/llm/config')).ok) break; } catch {}
    if (attempt === 159) throw new Error(logs);
    await new Promise(done => setTimeout(done, 200));
  }
  const initial = await catalog();
  for (const tag of ['qwen3.5:4b', 'qwen3.5:9b', 'qwen3.8:27b', 'muse-glimmer:30b-q4_K_M']) {
    assert.ok(initial.models.some(model => model.model === tag), tag);
  }
  const ministral = initial.models.find(model => model.id === 'local-ministral3-3b');
  assert.ok(ministral, 'The compact Ministral preset must be present.');
  assert.ok(initial.models.every(model => model.eligible && model.status === 'not_installed'));
  assert.ok(initial.models.every(model => model.reason !== 'Test download mode.'));
  const receipts = await (await fetch(`http://127.0.0.1:${modelPort}/qa/receipts`)).json();
  const proof = receipts.download_eligibility;
  assert.equal(proof.hardware.memory_gib, 16);
  assert.equal(proof.hardware.available_gib, 3);
  assert.equal(proof.hardware.system, 'Darwin');
  assert.equal(proof.disk_free_gib, 200);
  assert.equal(proof.inference_plan.models.length, 3);
  assert.ok(proof.inference_plan.models.every(model => !model.eligible && /working memory/.test(model.reason)),
    'The ordinary inference planner must still reject these three models on this hardware.');

  browser = await chromium.launch({ headless: true });
  page = await browser.newPage({ viewport: { width: 1440, height: 1200 }, locale: 'zh-CN' });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base + '/#/agent');
  await page.getByRole('button', { name: 'Select LLM', exact: true }).click();
  await page.getByRole('menuitem', { name: 'Manage local models' }).click();
  const library = page.getByRole('dialog', { name: 'Local model library' });
  for (const model of initial.models) {
    const download = library.getByRole('button', { name: `Install ${model.display_name}`, exact: true });
    await expect(download).toBeEnabled();
    assert.equal(await download.locator('svg').count(), 1);
  }
  assert.equal(await library.locator('.is-unavailable').count(), 0);
  await capture('01-all-downloads-enabled-low-memory.png');

  for (const name of ['Qwen 3.5 9B', 'Qwen 3.8 27B', 'Muse Glimmer 30B', ministral.display_name]) {
    const model = initial.models.find(value => value.display_name === name);
    const stage = resolve(initial.models_directory, '.downloads', model.id);
    const partial = resolve(stage, 'model.part');
    await library.getByRole('button', { name: `Install ${name}`, exact: true }).click();
    await waitFor(async () => (await rowFor(model.id)).completed_bytes >= 256 * 1024,
      `${name} actually writes disposable download bytes`);
    await library.getByRole('button', { name: `Pause ${name}`, exact: true }).click();
    await expect(library.getByRole('button', { name: `Continue ${name}`, exact: true })).toBeEnabled();
    const paused = await rowFor(model.id);
    assert.equal(paused.status, 'paused');
    const kept = await exists(partial);
    assert.ok(kept && kept.size >= 256 * 1024, `${name} pause must keep its partial download`);
    await capture(`02-${model.id}-paused.png`);
    await library.getByRole('button', { name: `Continue ${name}`, exact: true }).click();
    await waitFor(async () => (await rowFor(model.id)).completed_bytes > kept.size,
      `${name} continues from the retained download`);
    await library.getByRole('button', { name: `Pause ${name}`, exact: true }).click();
    await library.getByRole('button', { name: `Abandon ${name}`, exact: true }).click();
    await expect(library.getByRole('button', { name: `Install ${name}`, exact: true })).toBeEnabled();
    await waitFor(async () => !await exists(stage), `${name} abandoned download removes only its own staging files`);
    assert.equal((await rowFor(model.id)).status, 'not_installed');
    assert.equal((await rowFor(model.id)).completed_bytes, 0);
  }

  for (const model of initial.models) {
    await expect(library.getByRole('button', { name: `Install ${model.display_name}`, exact: true })).toBeEnabled();
  }
  const final = await catalog();
  assert.ok(final.models.every(model => model.status === 'not_installed' && model.eligible));
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 1200 });
    const box = await library.boundingBox();
    assert.ok(box.x >= 0 && box.x + box.width <= width + 1);
    assert.ok(await library.evaluate(element => element.scrollWidth <= element.clientWidth));
    await capture(width === 1440 ? '03-restored-download-library.png' : '04-restored-download-library-mobile.png');
  }
  assert.deepEqual(errors, []);
  console.log(`Production download eligibility on a 16 GiB Mac with 3 GiB available: all ${initial.models.length} download buttons enabled; Qwen 9B, Qwen 27B, Muse 30B and ${ministral.display_name} download/pause/resume/abandon pass; ordinary inference memory rejection remains intact; desktop/mobile layouts pass. Only disposable synthetic bytes were downloaded.`);
} catch (error) {
  console.error('Eligibility QA backend:', logs.slice(-2000));
  if (page) console.error('Eligibility QA UI:', await page.locator('body').innerText().catch(() => ''));
  throw error;
} finally {
  await browser?.close();
  const isRunning = () => server.exitCode === null && server.signalCode === null;
  if (isRunning()) server.kill('SIGTERM');
  let stopTimeout;
  await Promise.race([serverExited, new Promise(done => { stopTimeout = setTimeout(done, 3000); })]);
  clearTimeout(stopTimeout);
  if (isRunning()) {
    server.kill('SIGKILL');
    await serverExited;
  }
  await rm(qaRoot, { recursive: true, force: true });
}
