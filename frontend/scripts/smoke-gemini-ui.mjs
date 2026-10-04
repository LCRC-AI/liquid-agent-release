import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright";
import { preview } from "vite";

// Synthetic, stateful API fixtures. No real credentials or research data.
const root = resolve(import.meta.dirname, "..");
const zh = JSON.parse(await readFile(resolve(root, "src/locales/zh-CN.json"), "utf8"));
const server = await preview({ root, preview: { host: "127.0.0.1", port: 0 } });
const base = `http://127.0.0.1:${server.httpServer.address().port}`;
const browser = await chromium.launch({ headless: true });
const screenshots = process.env.LIQUID_AGENT_GEMINI_SCREENSHOTS;
if (screenshots) await mkdir(screenshots, { recursive: true });
const model = "gemini-3.8-flash";
const previousModel = "gemini-3.5-flash-lite";
const displayLabel = "Gemini-3.8-Flash";
const previousDisplayLabel = "Gemini-3.5-Flash-lite";
const addedGptModels = ["gpt-5.6-luna", "gpt-5.6-terra", "gpt-5.6-sol", "gpt-6.1-sol"];
const choices = [
  { provider: "openai", model: "gpt-6.1-sol", resolved_model: "gpt-6.1-sol", label: "GPT-6.1 Sol" },
  { provider: "openai", model: "gpt-6-astra", resolved_model: "gpt-6-astra", label: "GPT-6 Astra" },
  { provider: "openai", model: "gpt-6-sol", resolved_model: "gpt-6-sol", label: "GPT-6 Sol" },
  { provider: "openai", model: "auto", resolved_model: "gpt-6-luna", label: "GPT-6 Luna" },
  { provider: "openai", model: "gpt-5.6-sol", resolved_model: "gpt-5.6-sol", label: "GPT-5.6 Sol" },
  { provider: "openai", model: "gpt-5.6-terra", resolved_model: "gpt-5.6-terra", label: "GPT-5.6 Terra" },
  { provider: "openai", model: "gpt-5.6-luna", resolved_model: "gpt-5.6-luna", label: "GPT-5.6 Luna" },
  { provider: "gemini", model, resolved_model: model, label: "Gemini 3.8 Flash (recommended testing)" },
  { provider: "gemini", model: previousModel, resolved_model: previousModel, label: "Gemini 3.5 Flash-Lite (testing)" },
];
const gptLabel = modelId => choices.find(choice => choice.resolved_model === modelId).label;

// Visibility alone ignores clipping by a scroll container. Check the whole
// target and the real pointer hit before Playwright can auto-scroll a click.
async function assertMenuTargetUsable(target, label) {
  await target.waitFor();
  const geometry = await target.evaluate(element => {
    const rect = element.getBoundingClientRect();
    const clips = [element.closest(".llm-menu"), element.closest(".llm-menu-options")].filter(Boolean);
    const insideClips = clips.every(clip => {
      const box = clip.getBoundingClientRect();
      const left = box.left + clip.clientLeft, top = box.top + clip.clientTop;
      return rect.left >= left - 1 && rect.top >= top - 1
        && rect.right <= left + clip.clientWidth + 1 && rect.bottom <= top + clip.clientHeight + 1;
    });
    const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
    return {
      rect: { x: rect.left, y: rect.top, width: rect.width, height: rect.height },
      insideClips,
      insideScreen: rect.left >= 0 && rect.top >= 0 && rect.right <= innerWidth + 1 && rect.bottom <= innerHeight + 1,
      hit: Boolean(hit && element.contains(hit)),
    };
  });
  assert.ok(geometry.insideClips && geometry.insideScreen && geometry.hit,
    `${label} must be fully visible and receive a pointer hit: ${JSON.stringify(geometry)}`);
}

async function assertManagementUsable(page, copy) {
  assert.equal(await page.locator(".llm-menu-actions").count(), 1);
  for (const label of ["Manage local models", "Manage keys"]) {
    await assertMenuTargetUsable(page.locator(".llm-menu-actions").getByRole("menuitem").filter({ hasText: copy(label) }), copy(label));
  }
}

try {
  for (const language of ["en", "zh-CN"]) {
    const copy = key => language === "en" ? key : (zh[key] || zh[key.trim()] || key);
    const context = await browser.newContext();
    let active = "openai";
    const providers = { openai: { provider: "openai", model: "auto", api_key_configured: true } };
    const writes = [];
    const errors = [];
    const localChoices = [];
    const localCatalogMutations = [];
    let session = null;
    const resolvedModel = provider => provider === "local" ? (localChoices.find(choice => choice.model === providers.local?.model)?.resolved_model || providers.local?.model)
      : provider === "gemini" ? (providers.gemini?.model || model)
      : (!providers.openai?.model || providers.openai.model === "auto" ? "gpt-6-luna" : providers.openai.model);
    await context.route("**/api/**", async route => {
      const req = route.request(), path = new URL(req.url()).pathname;
      let payload = {};
      if (path.startsWith("/api/llm/local/catalog") && req.method() !== "GET") localCatalogMutations.push(path);
      if (path === "/api/llm/local/catalog") payload = { models: [], models_directory: "/synthetic/local-models", multiple_downloads: true };
      if (path.startsWith("/api/llm/config/")) delete providers[path.split("/").at(-1)];
      if (path === "/api/llm/config" && req.method() === "POST") {
        const data = req.postDataJSON();
        writes.push(data);
        active = data.provider;
        providers[active] = { provider: active, model: data.model, api_key_configured: Boolean(data.api_key || providers[active]?.api_key_configured) };
      }
      if (path.startsWith("/api/llm/config")) payload = { model_choices: [...choices, ...localChoices], providers, active_provider: active,
        status: { provider: active, model_selection: providers[active]?.model, model: resolvedModel(active), api_key_configured: Boolean(providers[active]?.api_key_configured) } };
      if (path === "/api/session") {
        session = { session_id: "gemini-ui", data_sources: [], llm_provider: active,
          llm_model: resolvedModel(active), llm_model_selection: providers[active]?.model };
        payload = session;
      }
      if (path === "/api/session/gemini-ui") {
        if (req.method() === "PATCH") {
          const patch = req.postDataJSON();
          Object.assign(session, patch);
          if (patch.llm_model) {
            session.llm_model_selection = patch.llm_model;
            session.llm_model = patch.llm_model === "auto" ? (session.llm_provider === "gemini" ? model : "gpt-6-luna") : patch.llm_model;
          }
        }
        payload = session;
      }
      if (path === "/api/skills") payload = { skills: [], notes: [], catalog: [], default_count: 0, user_count: 0 };
      if (path === "/api/activity") payload = { tasks: [], completed: [] };
      if (path === "/api/conversations/trash") payload = { conversations: [] };
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payload) });
    });
    const page = await context.newPage();
    page.on("pageerror", error => { errors.push(error.message); console.error(error.stack); });
    await page.goto(`${base}/#/agent`);
    await page.locator(".language-picker select").selectOption(language);
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({ width, height: width < 768 ? 844 : 1000 });
      await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
      await assertManagementUsable(page, copy);
      await page.locator(".llm-menu-options").evaluate(element => { element.scrollTop = element.scrollHeight; });
      await assertManagementUsable(page, copy);
      await page.locator(".llm-menu-options").evaluate(element => { element.scrollTop = 0; });
      assert.ok(await page.getByRole("menuitem").filter({ hasText: "GPT-6 Astra" }).isVisible());
      assert.ok(await page.getByRole("menuitem").filter({ hasText: "GPT-6 Sol" }).isVisible());
      for (const gptModel of addedGptModels) {
        assert.ok(await page.getByRole("menuitem").filter({ hasText: gptLabel(gptModel) }).isVisible());
      }
      if (screenshots) await page.screenshot({ path: resolve(screenshots, `models-${language}-${width}.png`) });
      const gemini = page.getByRole("menuitem").filter({ hasText: displayLabel });
      assert.equal(await page.locator('.llm-menu strong').filter({ hasText: 'Gemini-' }).count(), 1);
      assert.equal(await gemini.locator('strong').innerText(), displayLabel);
      assert.deepEqual(
        await page.locator('.llm-menu button:not(.llm-menu-manage) strong').allTextContents(),
        choices.filter(choice => choice.model !== previousModel).map(choice => choice.provider === "openai" ? choice.label : displayLabel),
      );
      assert.equal(await page.locator('.llm-menu small').filter({ hasText: /gpt-|gemini-/i }).count(), 0);
      assert.equal(await gemini.locator('small').evaluate(el => getComputedStyle(el).color), 'rgb(180, 35, 50)', 'Missing key is red');
      assert.notEqual(await page.getByRole('menuitem').filter({ hasText: 'GPT-6 Luna' }).locator('small').evaluate(el => getComputedStyle(el).color), 'rgb(180, 35, 50)', 'Ready key stays muted');
      const rowHeight = (await gemini.boundingBox()).height;
      assert.ok(rowHeight >= 30 && rowHeight <= 34, `Compact clickable row: ${rowHeight}`);
      assert.ok((await gemini.textContent()).includes(copy("key needed")), `${language}: OpenAI key must not mark Gemini ready: ${await gemini.textContent()}; expected ${copy("key needed")}`);
      const nameBox = await gemini.locator('strong').boundingBox();
      const statusBox = await gemini.locator('small').boundingBox();
      assert.ok(statusBox.x > nameBox.x + nameBox.width, 'Key state follows model name');
      assert.ok(Math.abs(nameBox.y + nameBox.height / 2 - statusBox.y - statusBox.height / 2) < 1, 'Name and key state stay on one centered line');
      assert.ok(await gemini.evaluate(el => [...el.querySelectorAll('strong,small')].every(child => child.scrollWidth <= child.clientWidth)), 'Model and key state fit without clipping');
      // Both management entries must work at each language and viewport size.
      await page.getByRole("menuitem").filter({ hasText: copy("Manage local models") }).click();
      const library = page.getByRole("dialog", { name: copy("Local model library"), exact: true });
      await library.waitFor();
      await library.locator('.local-catalog-list [role="status"]').waitFor({ state: "hidden" });
      assert.equal(await library.locator(".local-model-error").count(), 0);
      assert.equal(await library.locator(".local-catalog-row").count(), 0);
      await library.getByRole("button", { name: copy("Close local models"), exact: true }).click();
      await assertManagementUsable(page, copy);
      await page.getByRole("menuitem").filter({ hasText: copy("Manage keys") }).click();
      await page.getByRole("dialog", { name: copy("Manage API keys"), exact: true }).waitFor();
      await page.getByRole("combobox", { name: copy("API provider"), exact: true }).waitFor();
      await page.getByRole("button", { name: copy("Close LLM dialog"), exact: true }).click();
      await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
      await assertManagementUsable(page, copy);
      await gemini.click();
      const dialog = page.getByRole("dialog");
      await dialog.waitFor();
      await dialog.getByRole("heading", { name: displayLabel, exact: true }).waitFor();
      assert.ok(await dialog.locator(".llm-testing-notice").isVisible());
      const box = await dialog.boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= width + 1 && box.y >= 0 && box.y + box.height <= 1001);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      if (screenshots) await page.screenshot({ path: resolve(screenshots, `gemini-${language}-${width}.png`) });
      await page.getByRole("button", { name: copy("Close LLM dialog") }).click();
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    // Every GPT choice stays explicit and reuses the OpenAI key; auto stays Luna.
    assert.equal(providers.openai.model, "auto");
    for (const gptModel of ["gpt-6-sol", "gpt-6-astra", ...addedGptModels]) {
      await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
      await page.getByRole("menuitem").filter({ hasText: gptLabel(gptModel) }).click();
      await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: gptLabel(gptModel) }).waitFor();
      assert.equal(writes.at(-1).provider, "openai");
      assert.equal(writes.at(-1).model, gptModel);
      assert.equal(writes.at(-1).api_key, "");
      assert.ok(providers.openai.api_key_configured);
      await page.reload();
      await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: gptLabel(gptModel) }).waitFor();
    }
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await page.getByRole("menuitem").filter({ hasText: "GPT-6 Luna" }).click();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: "GPT-6 Luna" }).waitFor();
    assert.equal(writes.at(-1).model, "auto");
    assert.ok(providers.openai.api_key_configured);
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await page.getByRole("menuitem").filter({ hasText: displayLabel }).click();
    await page.getByRole("textbox", { name: copy("LLM API token") }).fill("synthetic-gemini-key");
    await page.getByRole("button", { name: copy("Apply"), exact: true }).click();
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    assert.equal(writes.at(-1).provider, "gemini");
    assert.equal(writes.at(-1).model, model);

    // With only Gemini saved, first-time OpenAI key setup uses the configured
    // default rather than the first (higher tier) model in the ordered menu.
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await page.getByRole("menuitem").filter({ hasText: copy("Manage keys") }).click();
    await page.locator(".llm-key-list > div").filter({ hasText: "OpenAI" }).getByRole("button").click();
    await page.locator(".llm-key-list > div").filter({ hasText: "OpenAI" }).waitFor({ state: "hidden" });
    assert.ok(!providers.openai && providers.gemini.api_key_configured);
    await page.getByRole("combobox", { name: copy("API provider") }).selectOption("openai");
    assert.ok((await page.getByRole("dialog").textContent()).includes("GPT-6 Luna"));
    assert.ok(!(await page.getByRole("dialog").textContent()).includes("GPT-6.1 Sol"));
    await page.getByRole("textbox", { name: copy("LLM API token") }).fill("synthetic-new-openai-key");
    await page.getByRole("button", { name: copy("Save key"), exact: true }).click();
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    assert.equal(writes.at(-1).provider, "openai");
    assert.equal(writes.at(-1).model, "auto", "First OpenAI key setup must not select the menu's first model");
    assert.ok(providers.gemini.api_key_configured && providers.openai.api_key_configured);
    await page.reload();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: "GPT-6 Luna" }).waitFor();

    // An older explicit GPT pin outside the menu survives key-management
    // provider toggles, key replacement and page reload.
    const previousGptModel = "gpt-5.4-mini";
    providers.openai.model = previousGptModel;
    session.llm_model = previousGptModel;
    session.llm_model_selection = previousGptModel;
    await page.reload();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: previousGptModel }).waitFor();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await page.getByRole("menuitem").filter({ hasText: copy("Manage keys") }).click();
    assert.ok((await page.getByRole("dialog").textContent()).includes(previousGptModel));
    await page.getByRole("combobox", { name: copy("API provider") }).selectOption("gemini");
    await page.getByRole("combobox", { name: copy("API provider") }).selectOption("openai");
    assert.ok((await page.getByRole("dialog").textContent()).includes(previousGptModel));
    await page.getByRole("textbox", { name: copy("LLM API token") }).fill("replacement-openai-key");
    await page.getByRole("button", { name: copy("Save key"), exact: true }).click();
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    assert.equal(writes.at(-1).model, previousGptModel, "Key management must preserve an older GPT pin outside the menu");
    await page.reload();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: previousGptModel }).waitFor();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await page.getByRole("menuitem").filter({ hasText: displayLabel }).click();
    await page.getByRole("button", { name: copy("Apply"), exact: true }).click();
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    assert.equal(writes.at(-1).provider, "gemini");
    assert.equal(writes.at(-1).api_key, "");

    // Simulate an existing legacy pin from an earlier installation. Opening
    // the simplified menu and managing keys must not silently replace it.
    providers.gemini.model = previousModel;
    session.llm_model = previousModel;
    session.llm_model_selection = previousModel;
    await page.reload();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: previousDisplayLabel }).waitFor();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await page.getByRole("menuitem").filter({ hasText: copy("Manage keys") }).click();
    assert.equal(await page.getByRole("combobox", { name: copy("API provider") }).inputValue(), "gemini");
    await page.getByRole("combobox", { name: copy("API provider") }).selectOption("openai");
    await page.getByRole("combobox", { name: copy("API provider") }).selectOption("gemini");
    await page.getByRole("textbox", { name: copy("LLM API token") }).fill("replacement-gemini-key");
    await page.getByRole("button", { name: copy("Save key"), exact: true }).click();
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    assert.equal(writes.at(-1).api_key, "replacement-gemini-key");
    assert.equal(writes.at(-1).model, previousModel, "Key management must preserve the pinned Gemini model");
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await page.getByRole("menuitem").filter({ hasText: displayLabel }).click();
    await page.getByRole("button", { name: copy("Apply"), exact: true }).click();
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    assert.equal(writes.at(-1).model, model);
    assert.equal(writes.at(-1).api_key, "");
    assert.ok(providers.gemini.api_key_configured);
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    const readyGemini = page.getByRole("menuitem").filter({ hasText: displayLabel });
    assert.equal(await readyGemini.locator('small').innerText(), copy('key ready'));
    assert.notEqual(await readyGemini.locator('small').evaluate(el => getComputedStyle(el).color), 'rgb(180, 35, 50)');
    await page.getByRole("menuitem").filter({ hasText: copy("Manage keys") }).click();
    await page.locator(".llm-key-list > div").filter({ hasText: "Gemini" }).getByRole("button").click();
    await page.locator(".llm-key-list > div").filter({ hasText: "Gemini" }).waitFor({ state: "hidden" });
    assert.ok(providers.openai.api_key_configured && !providers.gemini);
    const storage = await page.evaluate(() => JSON.stringify(localStorage));
    assert.ok(["synthetic-gemini-key", "replacement-gemini-key", "synthetic-new-openai-key", "replacement-openai-key"].every(key => !storage.includes(key)));

    // Many independently configured local profiles make the model list really
    // scroll. Management stays on-screen while the last profile is selected.
    await page.getByRole("button", { name: copy("Close LLM dialog"), exact: true }).click();
    localChoices.push(...Array.from({ length: 12 }, (_, index) => ({
      provider: "local", model: `synthetic-local-${index + 1}`,
      resolved_model: `QA local profile ${index + 1}`, label: `QA local profile ${index + 1}`,
    })));
    await page.reload();
    await page.setViewportSize({ width: 320, height: 844 });
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await assertManagementUsable(page, copy);
    const options = page.locator(".llm-menu-options");
    assert.ok(await options.evaluate(element => element.scrollHeight > element.clientHeight + 1), "Custom local profiles must exercise a scrollable model list");
    await options.evaluate(element => { element.scrollTop = element.scrollHeight; });
    assert.ok(await options.evaluate(element => element.scrollTop > 0), "Model list really scrolled");
    await assertManagementUsable(page, copy);
    const lastLocal = localChoices.at(-1);
    const localRow = page.getByRole("menuitem").filter({ hasText: lastLocal.resolved_model });
    await assertMenuTargetUsable(localRow, lastLocal.resolved_model);
    if (screenshots) await page.screenshot({ path: resolve(screenshots, `models-local-profiles-${language}-320.png`) });
    await localRow.click();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: lastLocal.resolved_model }).waitFor();
    assert.equal(writes.at(-1).provider, "local");
    assert.equal(writes.at(-1).model, lastLocal.model);
    assert.equal(writes.at(-1).api_key, "");
    assert.equal(providers.openai.model, previousGptModel, "Selecting a local profile must preserve the OpenAI pin");
    await page.reload();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: lastLocal.resolved_model }).waitFor();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await assertManagementUsable(page, copy);
    await options.evaluate(element => { element.scrollTop = element.scrollHeight; });
    await assertManagementUsable(page, copy);
    await page.getByRole("menuitem").filter({ hasText: copy("Manage local models") }).click();
    await page.getByRole("dialog", { name: copy("Local model library"), exact: true }).waitFor();
    await page.getByRole("button", { name: copy("Close local models"), exact: true }).click();
    await assertManagementUsable(page, copy);
    assert.deepEqual(localCatalogMutations, [], "Menu and profile acceptance must never install or download a model");
    assert.deepEqual(errors, []);
    await context.close();
  }
  console.log("Model UI passed: seven ordered GPT choices and Luna default, exact selection/reload, legacy GPT/Gemini pins, EN/ZH at 320/390/1440px, both management entries fully on-screen and pointer-accessible before/after list scrolling, local profile selection/reload, empty local library, key isolation and add/update/delete. No model downloads.");
} finally {
  await browser.close();
  await new Promise(resolve => server.httpServer.close(resolve));
}
