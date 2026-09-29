import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright";
import { preview } from "vite";

// Synthetic, stateful API fixtures. No real credentials or research data.
const root = resolve(import.meta.dirname, "..");
const zh = {
  ...JSON.parse(await readFile(resolve(root, "src/locales/zh-CN.json"), "utf8")),
  ...JSON.parse(await readFile(resolve(root, "src/locales/portal.zh-CN.json"), "utf8")),
};
const server = await preview({ root, preview: { host: "127.0.0.1", port: 0 } });
const base = `http://127.0.0.1:${server.httpServer.address().port}`;
const browser = await chromium.launch({ headless: true });
const screenshots = process.env.LIQUID_AGENT_GEMINI_SCREENSHOTS;
if (screenshots) await mkdir(screenshots, { recursive: true });
const model = "gemini-3.8-flash";
const previousModel = "gemini-3.5-flash-lite";
const choices = [
  { provider: "openai", model: "auto", resolved_model: "gpt-6-luna", label: "GPT-6 Luna (auto)" },
  { provider: "openai", model: "gpt-6-sol", resolved_model: "gpt-6-sol", label: "GPT-6 Sol" },
  { provider: "openai", model: "gpt-6-astra", resolved_model: "gpt-6-astra", label: "GPT-6 Astra" },
  { provider: "gemini", model, resolved_model: model, label: "Gemini 3.8 Flash (recommended testing)" },
  { provider: "gemini", model: previousModel, resolved_model: previousModel, label: "Gemini 3.5 Flash-Lite (testing)" },
];
try {
  for (const language of ["en", "zh-CN"]) {
    const copy = key => language === "en" ? key : (zh[key] || zh[key.trim()] || key);
    const context = await browser.newContext();
    let active = "openai";
    const providers = { openai: { provider: "openai", model: "auto", api_key_configured: true } };
    const writes = [];
    const errors = [];
    let session = null;
    await context.route("**/api/**", async route => {
      const req = route.request(), path = new URL(req.url()).pathname;
      let payload = {};
      if (path.startsWith("/api/llm/config/")) delete providers[path.split("/").at(-1)];
      if (path === "/api/llm/config" && req.method() === "POST") {
        const data = req.postDataJSON();
        writes.push(data);
        active = data.provider;
        providers[active] = { provider: active, model: data.model, api_key_configured: Boolean(data.api_key || providers[active]?.api_key_configured) };
      }
      if (path.startsWith("/api/llm/config")) payload = { model_choices: choices, providers, active_provider: active,
        status: { provider: active, model_selection: providers[active]?.model, model: active === "gemini" ? (providers.gemini?.model || model) : (providers.openai.model === "auto" ? "gpt-6-luna" : providers.openai.model), api_key_configured: Boolean(providers[active]?.api_key_configured) } };
      if (path === "/api/session") {
        session = { session_id: "gemini-ui", data_sources: [], llm_provider: active,
          llm_model: active === "gemini" ? (providers.gemini?.model || model) : (providers.openai.model === "auto" ? "gpt-6-luna" : providers.openai.model), llm_model_selection: providers[active]?.model };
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
      assert.ok(await page.getByRole("menuitem").filter({ hasText: "gpt-6-astra" }).isVisible());
      assert.ok(await page.getByRole("menuitem").filter({ hasText: "gpt-6-sol" }).isVisible());
      assert.equal(await page.getByRole("menuitem").filter({ hasText: "gpt-5.6" }).count(), 0);
      if (screenshots) await page.screenshot({ path: resolve(screenshots, `models-${language}-${width}.png`) });
      const gemini = page.getByRole("menuitem").filter({ hasText: model });
      assert.equal(await page.locator('.llm-menu strong').filter({ hasText: 'gemini-' }).count(), 1);
      assert.equal(await gemini.locator('strong').innerText(), model);
      assert.deepEqual(
        await page.locator('.llm-menu button:not(.llm-menu-manage) strong').allTextContents(),
        choices.filter(choice => choice.model !== previousModel).map(choice => choice.resolved_model),
      );
      assert.equal(await page.locator('.llm-menu small').filter({ hasText: /gpt-|gemini-/ }).count(), 0);
      assert.equal(await gemini.locator('small').evaluate(el => getComputedStyle(el).color), 'rgb(180, 35, 50)', 'Missing key is red');
      assert.notEqual(await page.locator('.llm-model-option').first().locator('small').evaluate(el => getComputedStyle(el).color), 'rgb(180, 35, 50)', 'Ready key stays muted');
      const rowHeight = (await gemini.boundingBox()).height;
      assert.ok(rowHeight >= 30 && rowHeight <= 34, `Compact clickable row: ${rowHeight}`);
      assert.ok((await gemini.textContent()).includes(copy("key needed")), `${language}: OpenAI key must not mark Gemini ready: ${await gemini.textContent()}; expected ${copy("key needed")}`);
      const nameBox = await gemini.locator('strong').boundingBox();
      const statusBox = await gemini.locator('small').boundingBox();
      assert.ok(statusBox.x > nameBox.x + nameBox.width, 'Key state follows model name');
      assert.ok(Math.abs(nameBox.y + nameBox.height / 2 - statusBox.y - statusBox.height / 2) < 1, 'Name and key state stay on one centered line');
      assert.ok(await gemini.evaluate(el => [...el.querySelectorAll('strong,small')].every(child => child.scrollWidth <= child.clientWidth)), 'Model and key state fit without clipping');
      await gemini.click();
      const dialog = page.getByRole("dialog");
      await dialog.waitFor();
      assert.ok(await dialog.locator(".llm-testing-notice").isVisible());
      const box = await dialog.boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= width + 1 && box.y >= 0 && box.y + box.height <= 1001);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      if (screenshots) await page.screenshot({ path: resolve(screenshots, `gemini-${language}-${width}.png`) });
      await page.getByRole("button", { name: copy("Close LLM dialog") }).click();
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    // Higher GPT-6 tiers are explicit; selecting one reuses the OpenAI key, and auto stays Luna.
    assert.equal(providers.openai.model, "auto");
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await page.getByRole("menuitem").filter({ hasText: "gpt-6-astra" }).click();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: "gpt-6-astra" }).waitFor();
    assert.equal(writes.at(-1).model, "gpt-6-astra");
    assert.equal(writes.at(-1).api_key, "");
    assert.ok(providers.openai.api_key_configured);
    await page.reload();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: "gpt-6-astra" }).waitFor();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await page.getByRole("menuitem").filter({ hasText: "gpt-6-luna" }).click();
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).filter({ hasText: "gpt-6-luna" }).waitFor();
    assert.equal(writes.at(-1).model, "auto");
    assert.ok(providers.openai.api_key_configured);
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    await page.getByRole("menuitem").filter({ hasText: model }).click();
    await page.getByRole("textbox", { name: copy("LLM API token") }).fill("synthetic-gemini-key");
    await page.getByRole("button", { name: copy("Apply"), exact: true }).click();
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    assert.equal(writes.at(-1).provider, "gemini");
    assert.equal(writes.at(-1).model, model);
    // Simulate an existing legacy pin from an earlier installation. Opening
    // the simplified menu and managing keys must not silently replace it.
    providers.gemini.model = previousModel;
    session.llm_model = previousModel;
    session.llm_model_selection = previousModel;
    await page.reload();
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
    await page.getByRole("menuitem").filter({ hasText: model }).click();
    await page.getByRole("button", { name: copy("Apply"), exact: true }).click();
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    assert.equal(writes.at(-1).model, model);
    assert.equal(writes.at(-1).api_key, "");
    assert.ok(providers.gemini.api_key_configured);
    await page.getByRole("button", { name: copy("Select LLM"), exact: true }).click();
    const readyGemini = page.getByRole("menuitem").filter({ hasText: model });
    assert.equal(await readyGemini.locator('small').innerText(), copy('key ready'));
    assert.notEqual(await readyGemini.locator('small').evaluate(el => getComputedStyle(el).color), 'rgb(180, 35, 50)');
    await page.getByRole("menuitem").filter({ hasText: copy("Manage keys") }).click();
    await page.locator(".llm-key-list > div").filter({ hasText: "Gemini" }).getByRole("button").click();
    await page.locator(".llm-key-list > div").filter({ hasText: "Gemini" }).waitFor({ state: "hidden" });
    assert.ok(providers.openai.api_key_configured && !providers.gemini);
    const storage = await page.evaluate(() => JSON.stringify(localStorage));
    assert.ok(!storage.includes("synthetic-gemini-key") && !storage.includes("replacement-gemini-key"));
    assert.deepEqual(errors, []);
    await context.close();
  }
  console.log("Model UI passed: GPT-6 Luna auto plus Sol/Astra, model names without tier headings, EN/ZH, 320/390/1440px, single compact testing choice, preserved Flash-Lite pins, key isolation, add/update/delete, reload and privacy notice.");
} finally {
  await browser.close();
  await new Promise(resolve => server.httpServer.close(resolve));
}
