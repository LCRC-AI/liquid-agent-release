// Real local application and native local protocol, with synthetic content only.
import assert from 'node:assert/strict';
import {spawn, execFileSync} from 'node:child_process';
import {createServer} from 'node:net';
import {mkdir, mkdtemp, readFile, writeFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
import {chromium} from 'playwright';

const repo = resolve(import.meta.dirname, '../..');
const python = process.env.LIQUID_AGENT_TEST_PYTHON || 'python3';
const qa = await mkdtemp(join(tmpdir(), 'liquid-behavior-ui-'));
const evidence = resolve(process.env.LIQUID_AGENT_LEARNING_SCREENSHOTS ||
  join(qa, 'screenshots'));
await mkdir(evidence, {recursive: true});
async function availablePort() {
  const reserved = createServer();
  await new Promise(resolveReady => reserved.listen(0, '127.0.0.1', resolveReady));
  const selected = reserved.address().port;
  await new Promise(resolveClosed => reserved.close(resolveClosed));
  assert.notEqual(selected, 8765, 'Reserve the normal user service port');
  return selected;
}
const webPort = await availablePort(), modelPort = await availablePort();
const base = `http://127.0.0.1:${webPort}`;
const env = {...process.env, PYTHONPATH: join(repo, 'src'), LIQUID_LOCAL_UI_ROOT: qa,
  LIQUIDBIOPSY_CONFIG_DIR: join(qa, 'config'), LIQUID_AGENT_USER_MEMORY_ROOT: join(qa, 'memory'),
  LIQUID_BIOPSY_TASK_STATE_ROOT: join(qa, 'state'), LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT: join(qa, 'outputs'),
  LIQUID_BIOPSY_SKILLS_ROOT: join(qa, 'skills'), LIQUID_BIOPSY_DATA_ROOT: join(qa, 'data'),
  LIQUID_AGENT_USER_DATA_DIR: '', LIQUID_AGENT_INSTALLED_USER_DATA: '',
  LIQUIDBIOPSY_LLM_PROVIDER: 'none', OPENAI_API_KEY: '', GEMINI_API_KEY: '', GOOGLE_API_KEY: '',
  LIQUIDBIOPSY_LLM_API_KEY: '', LIQUID_AGENT_INHERITED_OPENAI_API_KEY: '',
  LIQUID_AGENT_CONTROLLER: 'codex',
  LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR: '1', LIQUID_AGENT_DISABLE_HARD_EXIT: '1'};
env.LIQUID_AGENT_VAULT_KEY = execFileSync(python,
  ['-c', 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'], {encoding: 'utf8'}).trim();
await mkdir(env.LIQUID_BIOPSY_DATA_ROOT, {recursive: true});
const seed = `import json
from liquidbiopsy_agent.agent.behavior_learning import BehaviorLearningStore
from liquidbiopsy_agent.agent.task_memory import remember_user, write_summary
from liquidbiopsy_agent.agent.conversations import ConversationStore
ConversationStore().ensure('behavior-qa')
write_summary('behavior-qa', {'goal':'Retain synthetic research context','findings':['Existing task evidence remains available.'],'completed_steps':[],'limitations':['Synthetic acceptance fixture only.']})
note='For future tasks, keep explanations concise.'
remember_user('qa-reporting','Keep explanations concise.',note,note,kind='reporting',disclosure='local_only',source_task_id='behavior-qa')
store=BehaviorLearningStore()
episode=store.record_episode({'source_id':'synthetic-learning-source','event_id':'synthetic-correction','trigger':'user_correction','explicit_correction':True,'conditions':{'assay_type':'cfrna','stage':'interpretation'}})
rows=store.store_candidates(episode['id'],[{'issue':'duplicate_work','action':'inspect_existing_results'}])
package=store.refresh_package()
print(json.dumps({'experience_id':rows[0]['id'],'package':package}))`;
const seeded = JSON.parse(execFileSync(python, ['-c', seed], {cwd: repo, env, encoding: 'utf8'}));
const server = spawn(python, [join(repo, 'tests/support/local_ui_server.py'), '--port', String(webPort),
  '--model-port', String(modelPort)], {cwd: repo, env, stdio: ['ignore', 'pipe', 'pipe']});
let logs = '', browser, page;
server.stdout.on('data', chunk => logs += chunk);
server.stderr.on('data', chunk => logs += chunk);
const errors = [], receipts = [];
function localState() {
  return JSON.parse(execFileSync(python, ['-c', `import json
from liquidbiopsy_agent.agent.behavior_learning import status
from liquidbiopsy_agent.agent.task_memory import user_memories
from liquidbiopsy_agent.agent.task_storage import runtime_state_dir
from liquidbiopsy_agent.agent.conversations import identity
path=runtime_state_dir('codex-runtime')/'threads'/identity('behavior-qa')/'state.json'
runtime=json.loads(path.read_text()) if path.is_file() else {}
print(json.dumps({'learning':status(),'memory':user_memories(provider='local'),'model_history':runtime.get('model_history',[])}))`], {cwd: repo, env, encoding: 'utf8'}));
}
try {
  for (let attempt = 0; attempt < 150; attempt++) {
    try { if ((await fetch(base + '/api/system/health')).ok) break; } catch {}
    if (attempt === 149) throw Error('Temporary backend did not start: ' + logs.slice(-2000));
    await new Promise(resolveWait => setTimeout(resolveWait, 200));
  }
  const profile = {id: 'behavior-synthetic', display_name: 'Synthetic local QA', model: 'behavior-synthetic',
    base_url: `http://127.0.0.1:${modelPort}/v1`, runtime: 'compatible', context_tokens: 32768};
  assert.equal((await fetch(base + '/api/llm/local', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(profile)})).status, 200);
  assert.equal((await (await fetch(base + '/api/llm/local/profile/behavior-synthetic/probe', {method: 'POST'})).json()).tools_verified, true);
  browser = await chromium.launch({headless: true});
  const context = await browser.newContext({viewport: {width: 1600, height: 1000}, deviceScaleFactor: 1,
    locale: 'zh-CN'});
  await context.addInitScript(() => {
    if (!localStorage.getItem('liquidbiopsy.web.uiState.v1')) localStorage.setItem('liquidbiopsy.web.uiState.v1', JSON.stringify({
      conversations: [{id: 'behavior-qa', title: 'Research continuity', messages: [
        {role: 'user', body: 'Keep the completed synthetic task evidence.'},
        {role: 'agent', body: 'Existing task evidence remains available.'}], workspaceId: null, runState: null}],
      activeConversationId: 'behavior-qa', workspaces: [], trashedConversations: [], sourcesOpen: false}));
  });
  page = await context.newPage();
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base + '/#/agent');
  const input = page.locator('.composer textarea');
  await input.waitFor();
  assert.equal(await page.getByRole('textbox', {name: 'Message LiquidBiopsy', exact: true}).count(), 1);
  assert.equal(await page.evaluate(() => document.documentElement.lang), 'en', 'Fresh Chinese browser starts in English');
  assert.equal(await page.locator('.learning-panel,[data-learning-panel],.behavior-learning-panel').count(), 0);
  assert.equal(await page.getByRole('button', {name: /^(Behavior learning|行为学习)$/}).count(), 0, 'No added control panel button');
  await page.getByRole('button', {name: 'Select LLM', exact: true}).click();
  await page.getByRole('menuitem').filter({hasText: 'Synthetic local QA'}).click();
  async function send(label, text) {
    const before = await page.locator('.message.agent:not(.pending-message)').count();
    await input.fill(text);
    await page.locator('.composer button[type=submit]').click();
    await page.waitForFunction(count => document.querySelectorAll('.message.agent:not(.pending-message)').length > count &&
      !document.querySelector('.pending-message'), before, {timeout: 30000});
    const body = await page.locator('.message.agent:not(.pending-message)').last().locator('.markdown-body').innerText();
    assert.ok(!body.includes('Turn failed'), body);
    receipts.push({label, prompt: text, body});
    return body;
  }
  const ordinary = await send('ordinary-local-chat', 'Which skill can inspect data locally? Do not run an analysis.');
  assert.match(ordinary, /Synthetic local server/);
  await page.screenshot({path: join(evidence, '01-existing-workbench.png')});
  const beforeControls = await (await fetch(`http://127.0.0.1:${modelPort}/qa/receipts`)).json();
  assert.match(await send('status', '/learning status'), /Behavior learning is enabled/);
  const shown = await send('show', '/learning show');
  assert.ok(shown.includes(seeded.experience_id));
  assert.match(shown, /Inspect relevant existing results/);
  assert.match(await send('package', '/learning package'), /not sent automatically/);
  const link = page.locator('.message.agent').last().locator('a[href^="/api/learning/exports/"]');
  await link.waitFor();
  assert.match(await link.getAttribute('href'), /^\/api\/learning\/exports\/[a-f0-9]{32}$/);
  const downloadPromise = page.waitForEvent('download');
  await link.click();
  const download = await downloadPromise;
  assert.equal(download.suggestedFilename(), 'latest-contribution.zip');
  const bytes = await readFile(await download.path());
  assert.deepEqual(bytes, await readFile(seeded.package.path));
  await page.screenshot({path: join(evidence, '02-local-package.png')});
  const afterControls = await (await fetch(`http://127.0.0.1:${modelPort}/qa/receipts`)).json();
  assert.equal(afterControls.completion_requests, beforeControls.completion_requests, 'Local controls never invoke a model');
  assert.match(await send('ordinary-after-controls', 'Continue from the existing local evidence without running analysis.'), /Synthetic local server/);
  const modelHistory = JSON.stringify(localState().model_history);
  assert.ok(!modelHistory.includes('/learning'), 'Local control commands do not become model context');
  assert.ok(!modelHistory.includes(seeded.experience_id), 'Private control output does not become model context');
  assert.ok(!modelHistory.includes('latest-contribution.zip'), 'Package location does not become model context');
  const language = page.locator('.language-picker select');
  if (!await language.isVisible()) await page.getByTestId('workspace-rail-brand-toggle').click();
  await language.selectOption('zh-CN');
  await page.waitForFunction(() => document.documentElement.lang === 'zh-CN');
  assert.ok((await page.locator('.message.agent .markdown-body').allInnerTexts()).includes(ordinary), 'Locale does not rewrite scientific history');
  assert.match(await send('chinese-status', '查看行为学习状态'), /行为学习已开启/);
  await page.screenshot({path: join(evidence, '03-chinese-control.png')});
  assert.match(await send('pause', '暂停行为学习'), /行为学习已暂停/);
  assert.equal(localState().learning.enabled, false);
  const offlineCreated = await (await fetch(base + '/api/session', {method: 'POST',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify({conversation_id: 'behavior-offline'})})).json();
  assert.equal((await fetch(base + '/api/session/' + offlineCreated.session_id, {method: 'PATCH',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify({llm_provider: 'none'})})).status, 200);
  const offlineResponse = await fetch(base + '/api/session/' + offlineCreated.session_id + '/message', {method: 'POST',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify({message: '/learning package', thread_id: 'behavior-offline'})});
  assert.equal(offlineResponse.status, 200);
  const offlineBody = await offlineResponse.json();
  assert.equal(offlineBody.runtime, 'local_control');
  assert.match(offlineBody.reply, /local contribution package/i);
  assert.match(await send('resume', '/learning resume'), /Behavior learning is enabled/);
  assert.match(await send('forget', '/learning forget ' + seeded.experience_id), /no longer used/);
  assert.equal(localState().learning.active_count, 0);
  assert.match(await send('clear', '清除行为学习记录'), /已清除/);
  const final = localState();
  assert.equal(final.learning.episode_count, 0);
  assert.equal(final.memory.find(row => row.key === 'qa-reporting')?.value, 'Keep explanations concise.');
  const task = await (await fetch(base + '/api/conversations/behavior-qa/memory')).json();
  assert.equal(task.summary.goal, 'Retain synthetic research context');
  assert.equal((await fetch(base + '/api/learning/exports/' + seeded.package.export_id)).status, 404);
  const help = await send('existing-help', '/help');
  assert.match(help, /Available local commands/);
  await page.reload();
  await input.waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.lang), 'zh-CN');
  assert.ok((await page.locator('.message.agent').allTextContents()).some(text => text.includes('Existing task evidence remains available.')));
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  assert.equal(await page.locator('.learning-panel,[data-learning-panel],.behavior-learning-panel').count(), 0);
  await page.screenshot({path: join(evidence, '04-memory-retained.png')});
  assert.deepEqual(errors, []);
  await writeFile(join(evidence, 'acceptance.json'), JSON.stringify({passed: true, synthetic_only: true,
    provider: 'synthetic loopback local protocol', checks: ['zero new UI', 'English default', 'ordinary local chat',
      'local controls without inference', 'real download', 'pause/resume/forget/clear', 'memory preservation',
      'optional Chinese', 'history continuity', 'reload', 'no page overflow'], receipts}, null, 2));
  await rm(join(evidence, 'failure.png'), {force: true});
  await rm(join(evidence, 'failure-state.txt'), {force: true});
  console.log(JSON.stringify({passed: true, screenshots: evidence, qa}, null, 2));
} catch (error) {
  if (page) {
    await page.screenshot({path: join(evidence, 'failure.png')}).catch(() => {});
    await writeFile(join(evidence, 'failure-state.txt'), await page.locator('body').innerText().catch(() => ''));
  }
  console.error(logs.slice(-2500));
  throw error;
} finally {
  await browser?.close();
  server.kill('SIGTERM');
  await Promise.race([new Promise(resolveExit => server.exitCode !== null || server.signalCode !== null ? resolveExit() : server.once('exit', resolveExit)),
    new Promise(resolveWait => setTimeout(resolveWait, 3000))]);
  if (server.exitCode === null && server.signalCode === null) {
    server.kill('SIGKILL');
    await new Promise(resolveExit => server.once('exit', resolveExit));
  }
  for (const released of [webPort, modelPort]) {
    const check = createServer();
    await new Promise((resolveReady, reject) => { check.once('error', reject); check.listen(released, '127.0.0.1', resolveReady); });
    await new Promise(resolveClosed => check.close(resolveClosed));
  }
  await writeFile(join(evidence, 'server.log'), logs);
}
