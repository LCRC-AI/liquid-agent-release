import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { mkdtemp, mkdir, cp } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const root = fileURLToPath(new URL('../../', import.meta.url));
const temp = await mkdtemp(join(tmpdir(), 'liquid-docs-acceptance-'));
const python = process.env.PYTHON || process.env.LIQUID_AGENT_PYTHON || 'python';
async function freePort() {
  const socket = createServer();
  await new Promise(resolve => socket.listen(0, '127.0.0.1', resolve));
  const port = socket.address().port;
  await new Promise(resolve => socket.close(resolve));
  return port;
}
const port = await freePort();
let log = '';
const service = spawn(process.execPath, [join(root, 'frontend/bin/liquid-agent.mjs'), 'web', '--no-open', '--port', String(port)], {
  cwd: root,
  env: { ...process.env, LIQUID_AGENT_PYTHON: python, PYTHONPATH: join(root, 'src'), LIQUID_BIOPSY_DATA_ROOT: join(temp, 'data'),
    LIQUIDBIOPSY_CONFIG_DIR: join(temp, 'config'), LIQUIDBIOPSY_LLM_PROVIDER: 'none', OPENAI_API_KEY: '',
    LIQUID_AGENT_EXIT_ON_PAGE_CLOSE: '1', LIQUID_AGENT_KILL_PROCESS_GROUP: '0' },
  stdio: ['ignore', 'pipe', 'pipe'],
});
service.stdout.on('data', data => log += data);
service.stderr.on('data', data => log += data);
const base = `http://127.0.0.1:${port}`;
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ locale: "zh-CN" });
const errors = [];
const page = await context.newPage();
page.on('pageerror', error => errors.push(error.message));
const screenshots = process.env.LIQUID_AGENT_DOCS_SCREENSHOTS || join(temp, 'screenshots');
await mkdir(screenshots, { recursive: true });
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function ready(url) {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(url)).ok) return; } catch {}
    await wait(100);
  }
  throw new Error(`Service did not start: ${log}`);
}
async function layout(label) {
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: page overflow`);
  for (const item of await page.locator('.docs-languages a').all()) {
    const box = await item.boundingBox();
    assert.ok(box && box.x >= 0 && box.x + box.width <= page.viewportSize().width, `${label}: language control clipped`);
  }
}
async function search(query, targetPath) {
  if (!await page.locator('.md-search__input').isVisible()) {
    await page.locator('label[for="__search"]:visible').first().click();
  }
  await page.locator('.md-search__input').fill(query);
  const result = page.locator(`.md-search-result__link[href*="${targetPath}"]`).first();
  await result.waitFor();
  await result.click();
  await page.locator('article').waitFor();
}
let staticService;
try {
  await ready(`${base}/api/system/health`);
  await page.setViewportSize({ width: 1440, height: 1000 });
  // No stored choice: the language-neutral Docs entry must default to English,
  // independent of Accept-Language and navigator.language.
  await page.goto(`${base}/docs/`);
  await page.waitForURL('**/docs/en/');
  assert.equal(await page.locator('html').getAttribute('lang'), 'en');
  for (let i = 0; i < 50 && !log.includes('browser auto-open disabled; open'); i++) await wait(100);
  const launchUrl = log.match(/browser auto-open disabled; open (\S+)/)?.[1];
  assert.ok(launchUrl?.endsWith('#/agent'), `web must open the workspace: ${log}`);
  await page.goto(launchUrl);
  await page.locator('.app-shell').waitFor();
  assert.equal(await page.locator('html').getAttribute('lang'), 'en');
  assert.equal(await page.locator('.portal-hero').count(), 0);
  // A CLI wiki request reuses this server, opens the homepage, then returns.
  const wikiOutput = await new Promise((resolve, reject) => {
    const wiki = spawn(process.execPath, [join(root, 'frontend/bin/liquid-agent.mjs'), 'wiki', '--no-open', '--port', String(port)], {
      cwd: root,
      env: { ...process.env, LIQUID_AGENT_PYTHON: python, LIQUID_AGENT_RETURN_AFTER_OPEN: '1' },
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    let output = '';
    wiki.stdout.on('data', data => output += data);
    wiki.stderr.on('data', data => output += data);
    const timeout = setTimeout(() => { wiki.kill(); reject(new Error(`wiki did not return: ${output}`)); }, 15000);
    wiki.on('error', error => { clearTimeout(timeout); reject(error); });
    wiki.on('exit', code => {
      clearTimeout(timeout);
      if (code === 0) resolve(output);
      else reject(new Error(`wiki failed (${code}): ${output}`));
    });
  });
  const wikiUrl = wikiOutput.match(/browser auto-open disabled; open (\S+)/)?.[1];
  assert.ok(wikiUrl?.startsWith(`${base}/?fresh=`) && !wikiUrl.includes('#'), `wiki must open the homepage: ${wikiOutput}`);
  await page.goto(wikiUrl);
  await page.locator('.portal-hero').waitFor();
  assert.equal(await page.locator('.app-shell').count(), 0);
  await page.locator('.portal-nav-cta').click();
  await page.waitForURL(`${base}/#/agent`);
  await page.locator('.app-shell').waitFor();
  await page.locator('.portal-return-button').click();
  await page.locator('.portal-tags').getByRole('link', { name: 'Docs', exact: true }).click();
  await page.waitForURL('**/docs/en/');
  assert.ok((await page.locator('h1').innerText()).startsWith('Introduction'));
  await page.locator('article a').filter({ hasText: 'Download and install' }).click();
  await page.waitForURL('**/getting-started/installation/');
  await page.locator('.docs-languages a[lang="zh"]').click();
  await page.waitForURL('**/zh/getting-started/installation/');
  assert.ok((await page.locator('article').innerText()).includes('先下载并解压项目代码'));
  assert.ok(!(await page.locator('article').innerText()).includes('Download the Repository First'));
  await page.reload();
  assert.equal(await page.locator('html').getAttribute('lang'), 'zh');
  await search('第一次分析', 'getting-started/quickstart/');
  await page.waitForURL(url => url.pathname.endsWith('/quickstart/'));
  await page.screenshot({ path: join(screenshots, 'docs-zh-desktop.png') });
  for (const width of [320, 390, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: width < 768 ? 844 : 1000 });
    for (const locale of ['en', 'zh']) {
      await page.locator(`.docs-languages a[lang="${locale}"]`).click();
      await layout(`${locale}/${width}`);
      if (width < 1220) {
        await page.locator('.md-header label[for="__drawer"]').click();
        const navigation = page.locator('.md-sidebar--primary');
        const next = page.url().includes('/installation/') ? 'quickstart' : 'installation';
        const name = next === 'installation' ? (locale === 'en' ? 'Installation' : '下载安装')
          : (locale === 'en' ? 'Your First Analysis' : '第一次分析');
        await navigation.getByRole('link', { name, exact: true }).click();
        await page.waitForURL(url => url.pathname.endsWith(`/${next}/`));
        assert.equal(await page.locator('#__drawer').isChecked(), false);
      }
    }
    if (width === 390) await page.screenshot({ path: join(screenshots, 'docs-zh-mobile.png') });
  }
  await page.locator('.docs-languages a[lang="en"]').click();
  await search('digital PCR', 'getting-started/tested-workflows/');
  await page.waitForURL('**/tested-workflows/**');
  const numericalFigures = ['digital-pcr-quantification.png', 'rna-differential-expression.png', 'protein-distributions.png'];
  for (const name of numericalFigures) {
    const figure = page.locator(`article img[src$="${name}"]`);
    await figure.evaluate(image => image.decode());
    assert.ok(await figure.evaluate(image => image.naturalWidth > 0), name);
  }
  // The current workspace walkthrough has its own real-study screenshots;
  // fixture screenshots must not stand in for the documented interactions.
  for (const locale of ['en', 'zh']) {
    await page.goto(`${base}/docs/${locale}/getting-started/workspace-walkthrough/`);
    for (const name of ['19-pca-region-question.png', '24-two-regions-joint-question.png', '27-review-reporting-diff.png', '35-uploaded-images-and-answer.png']) {
      const figure = page.locator(`article img[src$="${name}"]`);
      await figure.evaluate(image => image.decode());
      assert.equal(await figure.evaluate(image => image.naturalWidth), 1680, name);
      assert.equal(await figure.locator('..').getAttribute('href'), await figure.getAttribute('src'), `${name}: full-size link`);
    }
    await layout(`${locale}/real-study`);
  }
  await page.locator('.docs-languages a[lang="zh"]').click();
  await page.locator('.docs-home').click();
  await page.waitForURL(`${base}/#/`);
  assert.equal(await page.locator('html').getAttribute('lang'), 'zh-CN');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '打开导航菜单' }).click();
  await page.getByRole('menuitem', { name: '文档', exact: true }).click();
  await page.waitForURL('**/docs/zh/');
  await wait(6000);
  assert.equal((await fetch(`${base}/api/system/health`)).status, 200, 'Docs reading must keep local service alive');
  await page.close();
  for (let i = 0; i < 150 && service.exitCode === null && service.signalCode === null; i++) await wait(100);
  assert.ok(service.exitCode !== null || service.signalCode !== null, 'Closing last docs page must still release local service');

  // Replay nested-path hosting like GitHub project Pages, without a backend.
  await cp(join(root, 'frontend/dist'), join(temp, 'public/liquidbiopsy_agent'), { recursive: true });
  const publicPort = await freePort();
  staticService = spawn(python, ['-m', 'http.server', String(publicPort), '--bind', '127.0.0.1', '--directory', join(temp, 'public')], { stdio: 'ignore' });
  const publicBase = `http://127.0.0.1:${publicPort}/liquidbiopsy_agent/`;
  await ready(publicBase);
  const publicPage = await context.newPage();
  publicPage.on('pageerror', error => errors.push(error.message));
  // Keep a public browser origin while serving the built files locally.
  const hostedBase = 'https://liquid-agent.example/liquidbiopsy_agent/';
  const publicApiRequests = [];
  const localHealthProbes = [];
  await publicPage.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (['http://127.0.0.1:8765', 'http://localhost:8765'].includes(url.origin)
        && url.pathname === '/api/system/health') {
      localHealthProbes.push(url.href);
      return route.abort(); // A public visitor without a reachable local runtime.
    }
    if (url.pathname.includes('/api/')) {
      publicApiRequests.push(url.href);
      return route.abort();
    }
    if (url.origin === 'https://liquid-agent.example') {
      return route.fulfill({ response: await route.fetch({ url: `http://127.0.0.1:${publicPort}${url.pathname}${url.search}` }) });
    }
    return route.abort();
  });
  await publicPage.goto(hostedBase);
  assert.deepEqual(localHealthProbes, [], 'Opening the homepage must not discover local services');
  await publicPage.locator('.portal-tags').getByRole('link', { name: 'Docs', exact: true }).click();
  await publicPage.waitForURL('**/liquidbiopsy_agent/docs/en/');
  await publicPage.locator('.docs-languages a[lang="zh"]').click();
  await publicPage.locator('.docs-home').click();
  await publicPage.waitForURL(`${hostedBase}#/`);
  for (const language of ['en', 'zh-CN']) {
    await publicPage.getByRole('button', { name: /^(Interface language|界面语言)$/, exact: true }).click();
    await publicPage.getByRole('menuitemradio', { name: language === 'en' ? 'English' : '中文', exact: true }).click();
    const locale = language === 'en' ? 'en' : 'zh';
    const label = language === 'en' ? 'Try it' : '开始使用';
    const destination = `${hostedBase}docs/${locale}/getting-started/installation/`;
    for (const width of [390, 1440]) {
      await publicPage.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      for (const hash of ['#/', '#/gallery', '#/guides', '#/guides/setup', '#/about']) {
        await publicPage.goto(`${hostedBase}${hash}`);
        const links = publicPage.getByRole('link', { name: label, exact: true });
        const count = await links.count();
        assert.ok(count >= 2, `${hash}: missing Try it links`);
        for (let index = 0; index < count; index++) {
          assert.equal(await links.nth(index).evaluate(link => link.href), `${destination}?launch=1`);
          await links.nth(index).click();
          await publicPage.waitForURL(destination);
          await publicPage.locator('.workspace-handoff-status').filter({ hasText: locale === 'en' ? 'No local workspace' : '暂时无法连接' }).waitFor();
          assert.equal(await publicPage.locator('html').getAttribute('lang'), locale);
          assert.ok(await publicPage.locator('article a[href="https://github.com/LCRC-AI/liquid-agent-release"]').count());
          await publicPage.goBack();
          await publicPage.locator('.portal-nav').waitFor();
        }
      }
    }
  }
  assert.deepEqual(publicApiRequests, [], 'Only explicit Try it health probes are allowed; no analysis API calls');
  assert.ok(localHealthProbes.length > 0, 'Explicit Try it clicks must check local health before staying on installation');
  assert.deepEqual(errors, []);
  console.log(`PASS: Web/wiki routes; local Try it returns to the workspace; public Try it checks health and falls back to installation across 5 routes / 2 languages / 2 widths without analysis API calls; ordinary homepage never probes; Docs search / 5 widths / images / language persistence / last-page shutdown; nested static hosting. Screenshots: ${screenshots}`);
} finally {
  await browser.close();
  service.kill('SIGTERM');
  staticService?.kill('SIGTERM');
}
