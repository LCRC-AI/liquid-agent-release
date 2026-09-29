#!/usr/bin/env node
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { preview } from "vite";
import { auditVisualStates } from "./visual-state-checks.mjs";

// UI-only fixtures: this test never contacts an LLM or reads a research dataset.
const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const catalog = {
  ...JSON.parse(await readFile(join(root, "src/locales/zh-CN.json"), "utf8")),
  ...JSON.parse(await readFile(join(root, "src/locales/portal.zh-CN.json"), "utf8")),
};
const server = await preview({ root, preview: { host: "127.0.0.1", port: 0, open: false } });
const base = `http://127.0.0.1:${server.httpServer.address().port}`;
const browser = await chromium.launch({ headless: true });
const errors = [];
const requests = [];
const screenshots = process.env.LIQUID_AGENT_LANGUAGE_SCREENSHOTS;
if (screenshots) await mkdir(screenshots, { recursive: true });
// The customer default stays English even when the browser prefers Chinese.
const context = await browser.newContext({ locale: "zh-CN" });
await context.route("**/api/**", async route => {
  const request = route.request();
  const path = new URL(request.url()).pathname;
  requests.push({ path, method: request.method(), body: request.postData() });
  let payload = {};
  if (path === "/api/skills") payload = { skills: [
    { skill_id: "root", source: "default", title: "Liquid Biopsy Analysis Skill" },
    { skill_id: "routing", source: "default", title: "Assay and Format Routing" },
    { skill_id: "specialist", source: "default", title: "Cohort Design and Statistical Validation" },
  ], notes: [], default_count: 3, user_count: 0, catalog: [
    { key: "default:root", title: "Liquid Biopsy Analysis Skill", parent: null, tier: "orchestrator", source: "default" },
    { key: "default:routing", title: "Assay and Format Routing", parent: "default:root", tier: "routing", source: "default" },
    { key: "default:specialist", title: "Cohort Design and Statistical Validation", parent: "default:routing", tier: "specialist", source: "default" },
  ] };
  if (path.startsWith("/api/skills/") && path.endsWith("/load")) {
    const key = decodeURIComponent(path.split("/")[3]);
    const reference = new URL(request.url()).searchParams.get("reference");
    payload = reference ? { content: `## Reference fixture\n\nCurrent document: ${reference}\n\nReference evidence, not executable instructions.` }
      : { skills: [{ key, instructions: `## Guidance fixture\n\nSelected: ${key}`, references: key === "default:root" ? [] : key === "default:specialist" ? ["references/evidence.md", "references/methods.md"] : ["references/evidence.md"] }] };
  }
  if (path === "/api/llm/config") payload = { providers: {}, status: { api_key_configured: false } };
  if (path === "/api/session") payload = { session_id: "language-ui-fixture", data_root: "/ui-fixture", data_sources: [] };
  if (path.endsWith("/message/job")) payload = { job_id: "skill-discussion-fixture" };
  if (path === "/api/jobs/skill-discussion-fixture") payload = { status: "completed", result: { runtime: "codex", reply: "Skill discussion fixture response." } };
  if (path === "/api/jobs/skill-discussion-fixture/events") {
    await route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"kind":"done"}\n\n' });
    return;
  }
  if (path === "/api/conversations/trash") payload = { conversations: [] };
  if (path.endsWith("/skill-proposals")) payload = { proposals: [] };
  await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payload) });
});
context.on("page", page => page.on("pageerror", error => errors.push(error.stack || error.message)));
const page = await context.newPage();
const copy = (key, language) => language === "en" ? key : catalog[key];
const languageSelect = target => target.locator(".language-picker select");
async function checkLayout(label) {
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: horizontal page overflow`);
  for (const selector of [".language-picker select", ".theme-picker select", "[role=dialog]"]) {
    for (const element of await page.locator(selector).all()) {
      if (!await element.isVisible()) continue;
      const box = await element.boundingBox();
      const width = page.viewportSize().width;
      assert.ok(box && box.width > 20 && box.x >= -1 && box.x + box.width <= width + 1, `${label}: clipped ${selector}`);
    }
  }
}
async function screenshot(name) {
  if (screenshots) await page.screenshot({ path: join(screenshots, `${name}.png`), fullPage: false });
}

async function checkEvidenceImages(label) {
  const images = page.locator(".portal-evidence-strip img");
  assert.equal(await images.count(), 2, `${label}: both evidence screenshots must exist`);
  for (const image of await images.all()) {
    await image.scrollIntoViewIfNeeded();
    await image.evaluate(element => element.decode());
    const size = await image.evaluate(element => {
      const box = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return {
        width: box.width - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth),
        height: box.height - parseFloat(style.borderTopWidth) - parseFloat(style.borderBottomWidth),
        naturalWidth: element.naturalWidth, naturalHeight: element.naturalHeight,
        declaredWidth: Number(element.getAttribute("width")),
        declaredHeight: Number(element.getAttribute("height")),
      };
    });
    const expectedHeight = size.width * size.naturalHeight / size.naturalWidth;
    assert.ok(Math.abs(size.height - expectedHeight) < 1,
      `${label}: screenshot must keep its intrinsic ratio, got ${size.width} x ${size.height}, expected height ${expectedHeight}`);
    assert.equal(size.declaredWidth / size.declaredHeight, size.naturalWidth / size.naturalHeight,
      `${label}: reserve the correct image ratio before lazy loading`);
  }
}

try {
  await page.goto(base);
  assert.equal(await page.locator("html").getAttribute("lang"), "en");
  for (const language of ["en", "zh-CN"]) {
    await page.getByRole("button", { name: /^(Interface language|界面语言)$/, exact: true }).click();
    await page.getByRole("menuitemradio", { name: language === "en" ? "English" : "中文", exact: true }).click();
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: width < 768 ? 844 : 1000 });
      for (const hash of ["#/", "#/gallery", "#/guides", "#/guides/setup", "#/about"]) {
        await page.goto(`${base}/${hash}`);
        await page.locator(".portal-nav").waitFor();
        assert.equal(await page.locator("html").getAttribute("lang"), language);
        assert.equal(await page.locator(".portal-choice-trigger").first().getAttribute("aria-label"), copy("Interface language", language));
        await checkLayout(`${language} ${width} ${hash}`);
        if (hash === "#/" && [390, 1440].includes(width)) await screenshot(`home-${language}-${width}`);
        if (hash === "#/") {
          await checkEvidenceImages(`${language} ${width}`);
          if ([390, 1440].includes(width)) await screenshot(`evidence-${language}-${width}`);
        }
      }
    }
  }

  await page.goto(`${base}/#/agent`);
  await page.getByRole("heading", { name: copy("Conversation", "zh-CN"), exact: true }).waitFor();
  const draft = `${catalog.Plan} /plan /data/Results Patient-Example-01`;
  const composer = page.locator("textarea").last();
  await composer.fill(draft);
  await page.locator(".theme-picker select").selectOption("rose");
  await languageSelect(page).selectOption("en");
  assert.equal(await composer.inputValue(), draft);
  assert.equal(await page.locator(".theme-picker select").inputValue(), "rose");
  await composer.fill("");

  for (const language of ["en", "zh-CN"]) {
    await languageSelect(page).selectOption(language);
    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: width < 768 ? 844 : 1000 });
      await checkLayout(`${language} ${width} agent`);
      const appearance = await page.locator(".workspace-appearance-actions > label").evaluateAll(elements => elements.map(e => e.getBoundingClientRect().width));
      assert.equal(appearance[0], appearance[1], "Workspace appearance controls must be equal width");
      for (const panel of ["source", "skill", "result", "plan"]) {
        const head = page.locator(`.${panel}-drawer > .drawer-head`);
        for (let repeat = 0; repeat < 2; repeat++) {
          await head.click();
          const expanded = await head.getAttribute("aria-expanded") === "true";
          const opensUp = panel === "plan" || (width > 820 && ["source", "skill"].includes(panel));
          const pointsUp = opensUp !== expanded;
          await page.waitForFunction(({ panel, pointsUp }) => {
            const svg = document.querySelector(`.${panel}-drawer > .drawer-head .drawer-toggle-icon svg`);
            return Math.abs(new DOMMatrixReadOnly(getComputedStyle(svg).transform).a - (pointsUp ? -1 : 1)) < 0.001;
          }, { panel, pointsUp });
        }
      }
      const skillHead = page.locator(".skill-drawer > .drawer-head");
      if (await skillHead.getAttribute("aria-expanded") !== "true") await skillHead.click();
      const group = page.locator(".skill-group-toggle").last();
      if (await group.getAttribute("aria-expanded") !== "true") await group.click();
      const rows = await page.locator(".skill-tree-row").evaluateAll(elements => elements.map(e => e.getBoundingClientRect().height));
      assert.ok(rows.every(height => height === 30), "Skill names must remain in compact, single-line rows");
      const overflowing = page.locator('.skill-select:has(.skill-label[data-overflow="true"])').first();
      if (await overflowing.count()) {
        await overflowing.hover();
        await page.waitForFunction(() => {
          const label = document.querySelector('.skill-select:hover .skill-label[data-overflow="true"] > span');
          return label && new DOMMatrixReadOnly(getComputedStyle(label).transform).m41 < -1;
        });
      }
      const beforePreview = await page.locator(".conversation-pane").boundingBox();
      const beforeResults = await page.locator(".results-pane").boundingBox();
      await composer.fill("Keep this draft while reading guidance");
      await page.locator(".skill-select").last().click();
      const preview = page.locator(".skill-preview-panel");
      await preview.getByText("Guidance fixture", { exact: true }).waitFor();
      const backToGuidance = preview.getByRole("button", { name: copy("Back to skill guidance", language), exact: true });
      assert.equal(await backToGuidance.count(), 0, "Guidance must not display a redundant reload button");
      await page.waitForTimeout(350);
      await checkLayout(`${language} ${width} skill preview`);
      const box = await preview.boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= width + 1, "Skill preview must fit viewport");
      if (width > 1180) {
        const center = await page.locator(".conversation-pane").boundingBox();
        const results = await page.locator(".results-pane").boundingBox();
        assert.ok(center.width < beforePreview.width && results.width < beforeResults.width, "Both content columns must shrink");
        assert.ok(box.x + box.width <= center.x, "Preview must be before conversation");
      }
      const actionSizes = await preview.locator("footer button").evaluateAll(items => items.map(e => parseFloat(getComputedStyle(e).fontSize)));
      assert.ok(actionSizes.every(size => size <= 12), "Preview actions must be compact");
      await preview.getByRole("button", { name: /references\/evidence.md/ }).click();
      await preview.getByText("Reference fixture", { exact: true }).waitFor();
      assert.equal(await preview.getByRole("button", { name: /references\/evidence.md/ }).count(), 0, "The current reference must not link to itself");
      await preview.getByRole("button", { name: /references\/methods.md/ }).click();
      await preview.getByText("Current document: references/methods.md", { exact: true }).waitFor();
      assert.equal(await preview.getByRole("button", { name: /references\/methods.md/ }).count(), 0, "Switching references must hide the new current document");
      await preview.getByRole("button", { name: /references\/evidence.md/ }).click();
      await preview.getByText("Current document: references/evidence.md", { exact: true }).waitFor();
      await backToGuidance.click();
      await preview.getByText("Guidance fixture", { exact: true }).waitFor();
      assert.equal(await backToGuidance.count(), 0, "Returning to guidance must hide the back button");
      assert.equal(await preview.getByRole("button", { name: /references\/(evidence|methods).md/ }).count(), 2, "Guidance must restore all reference destinations");
      if (width === 390 || width === 1440) await screenshot(`skill-preview-${language}-${width}`);
      await preview.getByRole("button", { name: copy("Close skill preview", language), exact: true }).click();
      await page.waitForTimeout(350);
      assert.equal(await preview.isVisible(), false);
      assert.equal(await composer.inputValue(), "Keep this draft while reading guidance");
      await page.locator(".skill-select").first().click();
      await preview.getByText("Guidance fixture", { exact: true }).waitFor();
      assert.equal(await backToGuidance.count(), 0, "A skill without references needs no back button");
      assert.equal(await preview.getByRole("button", { name: /references\/evidence.md/ }).count(), 0);
      await page.keyboard.press("Escape");
      await page.waitForTimeout(350);
      assert.equal(await preview.isVisible(), false);
      await page.locator(".skill-select").nth(1).click();
      await preview.getByText("Guidance fixture", { exact: true }).waitFor();
      await preview.getByRole("button", { name: /references\/evidence.md/ }).click();
      await preview.getByText("Reference fixture", { exact: true }).waitFor();
      assert.equal(await preview.getByRole("button", { name: /references\// }).count(), 0, "A single-reference skill has no other references to offer");
      await backToGuidance.click();
      await preview.getByText("Guidance fixture", { exact: true }).waitFor();
      assert.equal(await preview.getByRole("button", { name: /references\/evidence.md/ }).count(), 1);
      await preview.getByRole("button", { name: copy("Close skill preview", language), exact: true }).click();
      await page.waitForTimeout(350);
      await composer.fill("");
      await page.getByRole("button", { name: copy("Trash", language), exact: true }).click();
      const collision = await page.evaluate(() => {
        const rail = document.querySelector(".task-rail").getBoundingClientRect();
        const sources = document.querySelector(".rail-source-drawer").getBoundingClientRect();
        const skills = document.querySelector(".rail-skill-drawer").getBoundingClientRect();
        return rail.bottom > sources.top + 1 || sources.bottom > skills.top + 1;
      });
      assert.equal(await page.locator(".session-chip").count(), 0, "The retired status footer must stay removed");
      assert.equal(collision, false, "Tasks, Sources and Skills must not overlap");
      await page.getByRole("button", { name: copy("Trash", language), exact: true }).click();
      await page.getByRole("button", { name: copy("New chat", language), exact: true }).first().click();
      await page.getByRole("dialog").waitFor();
      await checkLayout(`${language} ${width} new chat`);
      const path = page.getByRole("textbox", { name: copy("Dataset path", language), exact: true });
      await path.fill("/data/Results/Keep-Original");
      assert.equal(await path.inputValue(), "/data/Results/Keep-Original");
      if (width === 390) await screenshot(`new-chat-${language}-${width}`);
      await page.getByRole("button", { name: copy("Close new chat dialog", language), exact: true }).click();
      await page.getByRole("button", { name: copy("Select LLM", language), exact: true }).click();
      await page.getByRole("menuitem").filter({ hasText: copy("Manage keys", language) }).click();
      await page.getByRole("heading", { name: copy("Manage API keys", language), exact: true }).waitFor();
      await checkLayout(`${language} ${width} API dialog`);
      await page.getByRole("button", { name: copy("Cancel", language), exact: true }).click();
    }
  }

  await page.getByRole("button", { name: catalog["New chat"], exact: true }).first().click();
  await page.getByRole("button", { name: catalog.Later, exact: true }).click();
  await page.locator(".conversation-pane").waitFor();
  assert.ok((await page.locator(".conversation-pane").innerText()).includes(catalog["New chat"]));
  const expandWorkspace = page.getByRole("button", { name: copy("Expand workspace panel", "zh-CN"), exact: true });
  if (await expandWorkspace.isVisible()) await expandWorkspace.click();
  await languageSelect(page).selectOption("en");
  assert.ok((await page.locator(".conversation-pane").innerText()).includes("New chat"));

  const other = await context.newPage();
  await other.goto(`${base}/#/agent`);
  await other.locator(".conversation-pane").waitFor();
  if (!(await languageSelect(other).isVisible())) await other.getByTestId("workspace-rail-brand-toggle").click();
  await languageSelect(other).selectOption("zh-CN");
  await page.waitForFunction(() => document.documentElement.lang === "zh-CN");
  await page.reload();
  assert.equal(await languageSelect(page).inputValue(), "zh-CN");
  assert.equal(await page.locator(".theme-picker select").inputValue(), "rose");
  assert.equal(await page.locator(".conversation-pane").count(), 1);
  assert.ok(!requests.some(request => request.method !== "GET" && (request.path.endsWith("/message/job") || /\/api\/jobs\//.test(request.path))), "Language interactions must not execute an agent turn");
  assert.ok(!requests.some(request => request.path === "/api/llm/config" && request.method !== "GET"), "Language interactions must not modify model credentials");
  assert.ok(!requests.some(request => request.body?.includes("zh-CN")), "Locale must not be added to API payloads");
  const resizer = await page.locator('.left-resizer').boundingBox();
  await page.mouse.move(resizer.x + resizer.width / 2, resizer.y + 200);
  await page.mouse.down();
  await page.mouse.move(resizer.x + 180, resizer.y + 200, { steps: 12 });
  await page.mouse.up();
  await page.waitForTimeout(350);
  const widthsBeforeDiscussion = await page.locator('.conversation-pane, .results-pane').evaluateAll(items => items.map(e => e.getBoundingClientRect().width));
  const skillHead = page.locator(".skill-drawer > .drawer-head");
  if (await skillHead.getAttribute("aria-expanded") !== "true") await skillHead.click();
  await page.locator(".skill-select").first().click();
  const preview = page.locator(".skill-preview-panel");
  await preview.getByText("Guidance fixture", { exact: true }).waitFor();
  await page.waitForTimeout(350);
  const widthsWithDiscussion = await page.locator('.conversation-pane, .results-pane').evaluateAll(items => items.map(e => e.getBoundingClientRect().width));
  assert.ok(widthsWithDiscussion.every((width, i) => width < widthsBeforeDiscussion[i]), 'Both columns must shrink after a user resizes the workspace');
  for (let turn = 0; turn < 2; turn++) {
    await preview.getByRole("button", { name: catalog["Discuss this skill"], exact: true }).click();
    await page.waitForFunction(count => [...document.querySelectorAll('.conversation-scroll article')].filter(e => e.innerText.includes('Skill discussion fixture response.')).length === count, turn + 1);
    const sent = JSON.parse(requests.filter(r => r.path.endsWith("/message/job")).at(-1).body).message;
    assert.ok(sent.includes("default:root"), "Discuss must target the selected skill");
    assert.ok((await page.locator(".conversation-scroll").innerText()).includes(sent), "Displayed and submitted questions must be identical");
    if (turn === 1) {
      const patched = requests.filter(r => r.method === "PATCH" && r.body?.includes('chat_history')).at(-1);
      assert.ok(JSON.parse(patched.body).chat_history.some(row => row.role === "user" && row.content === sent), "Next turn must preserve the same historical question");
    }
  }
  await preview.getByRole('button', { name: catalog['Close skill preview'], exact: true }).click();
  await page.waitForTimeout(350);
  const restoredWidths = await page.locator('.conversation-pane, .results-pane').evaluateAll(items => items.map(e => e.getBoundingClientRect().width));
  assert.ok(restoredWidths.every((width, i) => Math.abs(width - widthsBeforeDiscussion[i]) < 1), 'Closing must restore saved rail proportions');
  await auditVisualStates({ page, copy, screenshot });
  const turnsBeforeEdit = requests.filter(r => r.path.endsWith('/message/job')).length;
  await page.locator('.edit-trigger').first().click();
  const revisedMessage = 'Explain routing only. Do not run analysis.';
  await page.getByRole('textbox', { name: catalog['Edit message'], exact: true }).fill(revisedMessage);
  await page.getByRole('button', { name: catalog['Save and resend'], exact: true }).click();
  await page.waitForFunction(() => document.querySelectorAll('.message.user').length === 1
    && [...document.querySelectorAll('.conversation-scroll article')].filter(e => e.innerText.includes('Skill discussion fixture response.')).length === 1);
  const turnsAfterEdit = requests.filter(r => r.path.endsWith('/message/job'));
  assert.equal(turnsAfterEdit.length, turnsBeforeEdit + 1, 'Save and resend must submit exactly one turn');
  assert.equal(JSON.parse(turnsAfterEdit.at(-1).body).message, revisedMessage);
  assert.ok((await page.locator('.message.user').innerText()).includes(revisedMessage));
  assert.ok(!requests.some(r => r.path === '/api/llm/config' && r.method !== 'GET'), 'Visual checks must not change stored API keys');
  assert.deepEqual(errors, [], "No browser runtime errors");
  console.log("PASS: two languages, five portal routes, five widths, workbench dialogs, sidebar collision checks, equal-width controls, drawer arrows, single-line skills, hover scrolling, animated skill preview, reference navigation, close/Escape, proportional column resizing, draft preservation, theme independence, cross-tab sync and reload. UI fixtures only; no live LLM or analysis invoked.");
} catch (error) {
  console.error("Browser runtime errors:", errors);
  console.error("Visible page:", (await page.locator("body").innerText()).slice(-1800));
  throw error;
} finally {
  await context.close();
  await browser.close();
  await new Promise(resolveClose => server.httpServer.close(resolveClose));
}
