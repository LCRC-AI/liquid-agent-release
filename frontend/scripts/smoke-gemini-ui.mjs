import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright";
import { preview } from "vite";

// Synthetic stateful fixtures; no live credentials, research data or API calls.
const root = resolve(import.meta.dirname, "..");
const zh = JSON.parse(await readFile(resolve(root, "src/locales/zh-CN.json"), "utf8"));
const server = await preview({ root, preview: { host: "127.0.0.1", port: 0 } });
const base = `http://127.0.0.1:${server.httpServer.address().port}`;
const browser = await chromium.launch({ headless: true });
const screenshots = process.env.LIQUID_AGENT_GEMINI_SCREENSHOTS;
if (screenshots) await mkdir(screenshots, { recursive: true });
const geminiDefault = "gemini-3.8-flash";
const choices = [
  ["openai", "auto", "GPT-6.1 Terra"],
  ["openai", "gpt-6.2-astra", "GPT-6.2 Astra"], ["openai", "gpt-6.2-sol", "GPT-6.2 Sol"],
  ["openai", "gpt-6-luna", "GPT-6 Luna"],
  ["openai", "gpt-6.2-astra-healthcare", "GPT-6.2 Astra Healthcare"],
  ["openai", "gpt-6.2-sol-healthcare", "GPT-6.2 Sol Healthcare"],
  ["openai", "gpt-6-astra-healthcare", "GPT-6 Astra Healthcare"],
  ["openai", "gpt-6.1-sol-healthcare", "GPT-6.1 Sol Healthcare"],
  ["gemini", "gemini-4-carbon", "Gemini-4-Carbon"], ["gemini", "gemini-4-neon", "Gemini-4-Neon"],
  ["gemini", "gemini-4-hydrogen", "Gemini-4-Hydrogen"], ["gemini", "gemini-4-argon", "Gemini-4-Argon"],
  ["gemini", "gemini-3.1-pro-preview", "Gemini-3.1-Pro-Preview"],
  ["gemini", geminiDefault, "Gemini-3.8-Flash"], ["gemini", "gemini-3.6-flash", "Gemini-3.6-Flash"],
  ["gemini", "gemini-3.5-flash-lite", "Gemini-3.5-Flash-Lite"],
].map(([provider, model, label]) => ({ provider, model, label, resolved_model: model === "auto" ? "gpt-6.1-terra" : model }));
const geminiChoices = choices.filter(choice => choice.provider === "gemini");

// Visibility alone ignores clipping. Check the full target and real pointer hit.
async function assertUsable(target, label, clipSelectors = []) {
  await target.waitFor();
  const geometry = await target.evaluate((el, selectors) => {
    const rect = el.getBoundingClientRect();
    const insideClips = selectors.map(selector => el.closest(selector)).filter(Boolean).every(clip => {
      const box = clip.getBoundingClientRect(), left = box.left + clip.clientLeft, top = box.top + clip.clientTop;
      return rect.left >= left - 1 && rect.top >= top - 1 && rect.right <= left + clip.clientWidth + 1 && rect.bottom <= top + clip.clientHeight + 1;
    });
    const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
    return { insideClips, insideScreen: rect.left >= 0 && rect.top >= 0 && rect.right <= innerWidth + 1 && rect.bottom <= innerHeight + 1,
      hit: Boolean(hit && el.contains(hit)), rect: { x: rect.left, y: rect.top, width: rect.width, height: rect.height } };
  }, clipSelectors);
  assert.ok(geometry.insideClips && geometry.insideScreen && geometry.hit, `${label} visible and pointer-accessible: ${JSON.stringify(geometry)}`);
}
async function assertManagement(page, copy) {
  assert.equal(await page.locator(".llm-menu-actions").count(), 1);
  for (const label of ["Manage local models", "Manage keys"]) {
    await assertUsable(page.locator(".llm-menu-actions").getByRole("menuitem").filter({ hasText: copy(label) }), copy(label), [".llm-menu"]);
  }
}
try {
  for (const language of ["en", "zh-CN"]) {
    const copy = (key, value) => (language === "en" ? key : (zh[key] || zh[key.trim()] || key)).replace("{0}", value ?? "{0}");
    const context = await browser.newContext();
    let active = "openai", nextKey = 1, rejectNextKeyWrite = false, session = null;
    const providers = {
      openai: { provider: "openai", model: "auto", api_key_configured: true,
        api_keys: [{ id: "openai-existing", name: "OpenAI research", is_default: true }], default_api_key_id: "openai-existing" },
      gemini: { provider: "gemini", model: geminiDefault, api_key_configured: false, api_keys: [], default_api_key_id: null },
    };
    const tokens = new Map([["openai-existing", "synthetic-existing-openai-token"]]);
    const writes = [], keyWrites = [], sessionWrites = [], errors = [], localChoices = [], localMutations = [];
    const kept = { task_memory: { instructions: "Keep the existing liquid-biopsy task", completed: ["synthetic-qc"] },
      attachments: [{ name: "synthetic.csv", path: "/synthetic/data.csv" }], completed_results: ["synthetic-result"], plan: { plan_id: "synthetic-plan", tasks: [] } };
    const resolvedModel = p => p === "local" ? (localChoices.find(choice => choice.model === providers.local?.model)?.resolved_model || providers.local?.model)
      : p === "gemini" ? providers.gemini.model : providers.openai.model === "auto" ? "gpt-6.1-terra" : providers.openai.model;
    const config = () => ({ model_choices: [...choices.map(choice => choice.provider === "gemini"
      ? { ...choice, label: choice.label.replaceAll("-", " ") } : choice), ...localChoices], providers, active_provider: active,
      status: { provider: active, model_selection: providers[active]?.model, model: resolvedModel(active), api_key_configured: Boolean(providers[active]?.api_key_configured) } });
    const setDefaultFlags = p => {
      providers[p].api_keys.forEach(key => { key.is_default = key.id === providers[p].default_api_key_id; });
      providers[p].api_key_configured = Boolean(providers[p].api_keys.find(key => key.is_default));
    };
    await context.route("**/api/**", async route => {
      const req = route.request(), path = new URL(req.url()).pathname;
      let payload = {}, status = 200;
      if (path.startsWith("/api/llm/local/catalog") && req.method() !== "GET") localMutations.push(path);
      if (path === "/api/llm/local/catalog") payload = { models: [], models_directory: "/synthetic/local-models", multiple_downloads: true };
      if (path === "/api/llm/config" && req.method() === "POST") {
        const data = req.postDataJSON(); writes.push(data);
        assert.ok(!data.api_key, "Selecting a model must not submit a saved token");
        active = data.provider;
        providers[active] ||= { provider: active, api_key_configured: false, api_keys: [], default_api_key_id: null };
        providers[active].model = data.model;
      }
      if (path.startsWith("/api/llm/config")) payload = config();
      if (path.startsWith("/api/llm/keys")) {
        const data = req.method() === "DELETE" ? {} : req.postDataJSON();
        keyWrites.push({ method: req.method(), path, ...data });
        if (rejectNextKeyWrite) { rejectNextKeyWrite = false; status = 400; payload = { detail: "Synthetic key update rejected" }; }
        else if (path === "/api/llm/keys" && req.method() === "POST") {
          assert.ok(data.name.trim() && data.api_key.trim(), "New keys need both a name and a token");
          const provider = providers[data.provider], id = `synthetic-key-${nextKey++}`;
          provider.api_keys.push({ id, name: data.name.trim(), is_default: false }); tokens.set(id, data.api_key);
          if (provider.api_keys.length === 1) provider.default_api_key_id = id;
          setDefaultFlags(data.provider); payload = config();
        } else {
          const [, , , , p, id] = path.split("/");
          const provider = providers[p], key = provider.api_keys.find(key => key.id === id);
          assert.ok(key, "Key mutations address an existing provider-local key");
          if (req.method() === "DELETE") {
            provider.api_keys = provider.api_keys.filter(key => key.id !== id); tokens.delete(id);
            if (provider.default_api_key_id === id) provider.default_api_key_id = null;
          } else {
            if (data.name !== undefined) key.name = data.name.trim();
            if (data.api_key) tokens.set(id, data.api_key);
            if (data.is_default === true) provider.default_api_key_id = id;
          }
          setDefaultFlags(p); payload = config();
        }
      }
      if (path === "/api/session") {
        session ||= { session_id: "gemini-ui", data_sources: [], llm_provider: active,
          llm_model: resolvedModel(active), llm_model_selection: providers[active]?.model, ...structuredClone(kept) }; payload = session;
      }
      if (path === "/api/session/gemini-ui") {
        if (req.method() === "PATCH") {
          const patch = req.postDataJSON(); sessionWrites.push(patch); Object.assign(session, patch);
          if (patch.llm_model) { session.llm_model_selection = patch.llm_model;
            session.llm_model = patch.llm_model === "auto" ? (session.llm_provider === "gemini" ? geminiDefault : "gpt-6.1-terra") : patch.llm_model; }
        } payload = session;
      }
      if (path === "/api/skills") payload = { skills: [], notes: [], catalog: [], default_count: 0, user_count: 0 };
      if (path === "/api/activity") payload = { tasks: [], completed: [] };
      if (path === "/api/conversations/trash") payload = { conversations: [] };
      const body = JSON.stringify(payload);
      assert.ok([...tokens.values()].every(token => !body.includes(token)), "API responses contain metadata, never saved tokens");
      await route.fulfill({ status, contentType: "application/json", body });
    });
    const page = await context.newPage();
    page.on("pageerror", error => { errors.push(error.message); console.error(error.stack); });
    await page.goto(`${base}/#/agent`);
    await page.locator(".language-picker select").selectOption(language);
    const menu = () => page.getByRole("button", { name: copy("Select LLM"), exact: true });
    const dialog = () => page.getByRole("dialog", { name: copy("Manage API keys"), exact: true });
    const providerPicker = () => dialog().getByRole("combobox", { name: copy("API provider"), exact: true });
    const nameInput = () => dialog().getByRole("textbox", { name: copy("API key name"), exact: true });
    const tokenInput = () => dialog().getByLabel(copy("LLM API token"), { exact: true });
    const row = name => dialog().locator(".llm-key-row").filter({ has: page.getByRole("radio", { name: copy("Use {0} as default", name), exact: true }) });
    const addKey = async (name, token) => {
      if (!(await nameInput().isVisible())) await dialog().getByRole("button", { name: copy("Add API key"), exact: true }).click();
      await nameInput().fill(name); await tokenInput().fill(token);
      await dialog().getByRole("button", { name: copy("Save key"), exact: true }).click(); await row(name).waitFor();
    };
    const openManager = async () => { await menu().click(); await page.getByRole("menuitem").filter({ hasText: copy("Manage keys") }).click(); await dialog().waitFor(); };
    const closeManager = async () => { await dialog().getByRole("button", { name: copy("Close LLM dialog"), exact: true }).click(); await dialog().waitFor({ state: "hidden" }); };
    const chooseDefault = async (name, closes = false) => {
      await Promise.all([
        page.waitForResponse(response => new URL(response.url()).pathname.startsWith("/api/llm/keys/") && response.request().method() === "PATCH"),
        row(name).getByRole("radio", { name: copy("Use {0} as default", name), exact: true }).click(),
      ]);
      if (!closes) await row(name).locator('input[type="radio"]:checked').waitFor();
    };
    const selectModel = async choice => {
      const previousSessionId = session?.session_id;
      await menu().click(); await page.getByRole("menuitem").filter({ has: page.getByText(choice.label, { exact: true }) }).click();
      await menu().filter({ hasText: choice.label }).waitFor();
      assert.equal(await page.getByRole("dialog").count(), 0, "Configured providers switch models without a key modal");
      assert.equal(writes.at(-1).provider, choice.provider); assert.equal(writes.at(-1).model, choice.model); assert.ok(!writes.at(-1).api_key);
      if (previousSessionId) assert.equal(session.session_id, previousSessionId);
      if (session) for (const [key, value] of Object.entries(kept)) assert.deepEqual(session[key], value, `${key} survives a model switch`);
    };

    // Existing menu order, pointer access, local management and first-key setup.
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({ width, height: width < 768 ? 844 : 1000 });
      await menu().click(); await assertManagement(page, copy);
      assert.deepEqual(await page.locator('.llm-menu button:not(.llm-menu-manage) strong').allTextContents(), choices.map(choice => choice.label));
      await page.locator(".llm-menu-options").evaluate(el => { el.scrollTop = el.scrollHeight; }); await assertManagement(page, copy);
      for (const choice of choices) {
        const target = page.getByRole("menuitem").filter({ has: page.getByText(choice.label, { exact: true }) });
        await target.scrollIntoViewIfNeeded();
        await assertUsable(target, choice.label, [".llm-menu", ".llm-menu-options"]);
        assert.equal(await target.locator("small").innerText(), copy(choice.provider === "gemini" ? "key needed" : "key ready"));
        assert.ok(await target.evaluate(el => [...el.querySelectorAll("strong,small")].every(child => child.scrollWidth <= child.clientWidth)), `${choice.label} is not clipped`);
      }
      if (screenshots) await page.screenshot({ path: resolve(screenshots, `models-gemini-${language}-${width}.png`) });
      await page.getByRole("menuitem").filter({ hasText: copy("Manage local models") }).click();
      const library = page.getByRole("dialog", { name: copy("Local model library"), exact: true }); await library.waitFor();
      await library.locator('.local-catalog-list [role="status"]').waitFor({ state: "hidden" });
      assert.equal(await library.locator(".local-model-error").count(), 0);
      await library.getByRole("button", { name: copy("Close local models"), exact: true }).click(); await assertManagement(page, copy);
      await page.getByRole("menuitem").filter({ hasText: "Gemini-3.8-Flash" }).click(); await dialog().waitFor();
      assert.equal(await providerPicker().inputValue(), "gemini");
      await assertUsable(nameInput(), "API key name"); await assertUsable(tokenInput(), "API token");
      assert.equal(await tokenInput().getAttribute("type"), "password", "New API tokens are masked");
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      if (screenshots) await page.screenshot({ path: resolve(screenshots, `keys-empty-${language}-${width}.png`) });
      await closeManager();
    }
    await page.setViewportSize({ width: 1440, height: 1000 });

    // Dedicated manager CRUD never changes the active provider/model.
    await openManager(); await providerPicker().selectOption("gemini"); const beforeWrites = writes.length;
    await nameInput().fill(" "); await tokenInput().fill("synthetic-blank-name-token");
    const beforeInvalid = keyWrites.length;
    await dialog().getByRole("button", { name: copy("Save key"), exact: true }).click();
    await dialog().getByRole("alert").filter({ hasText: copy("Give this API key a name.") }).waitFor();
    assert.equal(keyWrites.length, beforeInvalid, "Blank names cannot reach the key API");
    await addKey("Gemini research", "synthetic-gemini-primary-token");
    assert.equal(active, "openai"); assert.equal(writes.length, beforeWrites);
    assert.equal(providers.gemini.model, geminiDefault, "General key setup does not pick the first premium model");
    const primaryId = providers.gemini.default_api_key_id;
    assert.equal(providers.gemini.api_keys.filter(key => key.is_default).length, 1);
    await addKey("Gemini backup", "synthetic-gemini-backup-token");
    const backupId = providers.gemini.api_keys.find(key => key.name === "Gemini backup").id;
    assert.equal(providers.gemini.default_api_key_id, primaryId, "Adding a second key preserves the default");
    await row("Gemini backup").getByRole("button", { name: copy("Edit {0}", "Gemini backup"), exact: true }).click();
    assert.equal(await tokenInput().inputValue(), "", "Editing must not reveal a token");
    await nameInput().fill("Gemini secondary"); await dialog().getByRole("button", { name: copy("Save key"), exact: true }).click(); await row("Gemini secondary").waitFor();
    assert.equal(tokens.get(backupId), "synthetic-gemini-backup-token", "Rename with a blank token preserves the credential");
    await row("Gemini secondary").getByRole("button", { name: copy("Edit {0}", "Gemini secondary"), exact: true }).click();
    await nameInput().fill("Gemini rotated"); await tokenInput().fill("synthetic-gemini-rotated-token"); rejectNextKeyWrite = true;
    await dialog().getByRole("button", { name: copy("Save key"), exact: true }).click();
    await dialog().getByText("Synthetic key update rejected", { exact: true }).waitFor();
    assert.equal(await nameInput().inputValue(), "Gemini rotated"); assert.equal(await tokenInput().inputValue(), "synthetic-gemini-rotated-token", "Failure preserves the editable draft");
    assert.equal(tokens.get(backupId), "synthetic-gemini-backup-token");
    await dialog().getByRole("button", { name: copy("Save key"), exact: true }).click(); await row("Gemini rotated").waitFor();
    assert.equal(tokens.get(backupId), "synthetic-gemini-rotated-token");
    await chooseDefault("Gemini rotated");
    assert.equal(providers.gemini.default_api_key_id, backupId); assert.equal(providers.gemini.api_keys.filter(key => key.is_default).length, 1);
    assert.equal(providers.openai.default_api_key_id, "openai-existing"); assert.equal(active, "openai");
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({ width, height: width < 768 ? 844 : 1000 });
      for (const name of ["Gemini research", "Gemini rotated"]) {
        assert.ok(await row(name).evaluate(el => el.scrollWidth <= el.clientWidth), "Named key row fits the dialog");
        for (const role of ["radio", "button"]) for (const control of await row(name).getByRole(role).all()) await assertUsable(control, `${name} ${role}`);
      }
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      if (screenshots) await page.screenshot({ path: resolve(screenshots, `keys-named-${language}-${width}.png`) });
    }
    await closeManager(); await page.setViewportSize({ width: 1440, height: 1000 });

    // All model choices reuse company defaults directly and retain task state.
    for (const choice of [...geminiChoices, ...choices.filter(choice => choice.provider === "openai")]) {
      await selectModel(choice); await page.reload(); await menu().filter({ hasText: choice.label }).waitFor();
    }
    await selectModel(choices.find(choice => choice.model === "auto")); assert.equal(providers.openai.model, "auto");

    // Existing explicit pins outside the menu survive manager actions/reloads.
    providers.openai.model = "gpt-6.1-sol"; session.llm_provider = "openai"; session.llm_model = session.llm_model_selection = "gpt-6.1-sol";
    await page.reload(); await menu().filter({ hasText: "gpt-6.1-sol" }).waitFor(); await openManager();
    await providerPicker().selectOption("gemini"); await providerPicker().selectOption("openai");
    await addKey("OpenAI backup", "synthetic-openai-backup-token");
    await chooseDefault("OpenAI backup");
    assert.equal(providers.openai.model, "gpt-6.1-sol"); assert.equal(providers.gemini.default_api_key_id, backupId);
    await closeManager(); await page.reload(); await menu().filter({ hasText: "gpt-6.1-sol" }).waitFor();

    // Removing the default does not quietly adopt another key. Explicitly
    // selecting a remaining default completes the pending model selection.
    await selectModel(geminiChoices[1]); await openManager();
    await row("Gemini rotated").getByRole("button", { name: copy("Delete {0}", "Gemini rotated"), exact: true }).click(); await row("Gemini rotated").waitFor({ state: "hidden" });
    assert.equal(providers.gemini.default_api_key_id, null); assert.ok(!providers.gemini.api_key_configured);
    assert.equal(providers.gemini.api_keys.length, 1); assert.ok(providers.openai.api_key_configured); await closeManager();
    await menu().click(); await page.getByRole("menuitem").filter({ hasText: geminiChoices[0].label }).click(); await dialog().waitFor();
    await chooseDefault("Gemini research", true);
    await dialog().waitFor({ state: "hidden" }); await menu().filter({ hasText: geminiChoices[0].label }).waitFor();
    assert.equal(providers.gemini.model, geminiChoices[0].model); assert.equal(providers.gemini.default_api_key_id, primaryId);
    await openManager(); await row("Gemini research").getByRole("button", { name: copy("Delete {0}", "Gemini research"), exact: true }).click(); await row("Gemini research").waitFor({ state: "hidden" }); await closeManager();
    const pending = geminiChoices[2]; await menu().click(); await page.getByRole("menuitem").filter({ hasText: pending.label }).click(); await dialog().waitFor();
    await nameInput().fill("New Gemini project"); await tokenInput().fill("synthetic-new-gemini-token");
    await dialog().getByRole("button", { name: copy("Save key"), exact: true }).click(); await dialog().waitFor({ state: "hidden" }); await menu().filter({ hasText: pending.label }).waitFor();
    assert.equal(providers.gemini.model, pending.model, "First-save setup uses the explicitly requested model");

    // Real scrolling with many local profiles keeps management reachable.
    localChoices.push(...Array.from({ length: 12 }, (_, i) => ({ provider: "local", model: `synthetic-local-${i + 1}`, resolved_model: `QA local profile ${i + 1}`, label: `QA local profile ${i + 1}` })));
    await page.reload(); await page.setViewportSize({ width: 320, height: 844 }); await menu().click(); await assertManagement(page, copy);
    const options = page.locator(".llm-menu-options"); assert.ok(await options.evaluate(el => el.scrollHeight > el.clientHeight + 1));
    await options.evaluate(el => { el.scrollTop = el.scrollHeight; }); await assertManagement(page, copy);
    const lastLocal = localChoices.at(-1), localRow = page.getByRole("menuitem").filter({ hasText: lastLocal.label });
    await assertUsable(localRow, lastLocal.label, [".llm-menu", ".llm-menu-options"]);
    if (screenshots) await page.screenshot({ path: resolve(screenshots, `models-local-profiles-${language}-320.png`) });
    await localRow.click(); await menu().filter({ hasText: lastLocal.label }).waitFor();
    assert.equal(writes.at(-1).provider, "local"); assert.equal(providers.openai.model, "gpt-6.1-sol"); assert.equal(providers.gemini.model, pending.model);
    await page.reload(); await menu().filter({ hasText: lastLocal.label }).waitFor(); await menu().click(); await assertManagement(page, copy);
    await options.evaluate(el => { el.scrollTop = el.scrollHeight; }); await assertManagement(page, copy);
    await page.getByRole("menuitem").filter({ hasText: copy("Manage local models") }).click(); await page.getByRole("dialog", { name: copy("Local model library"), exact: true }).waitFor();
    await page.getByRole("button", { name: copy("Close local models"), exact: true }).click();
    assert.deepEqual(localMutations, [], "Acceptance never installs/downloads local models");
    const storage = await page.evaluate(() => `${JSON.stringify(localStorage)} ${JSON.stringify(sessionStorage)}`);
    for (const token of [...tokens.values(), ...keyWrites.map(write => write.api_key).filter(Boolean)]) {
      assert.ok(!storage.includes(token), "Tokens never enter browser storage");
      assert.ok(sessionWrites.every(write => !JSON.stringify(write).includes(token)), "Tokens never enter session updates");
    }
    assert.deepEqual(errors, []); await context.close();
  }
  console.log("Model/named-key UI passed: 8 GPT/8 Gemini choices, Terra/3.8 defaults, company-shared keys and direct switching, named add/rename/rotate/delete/single-default with provider isolation, failed-save drafts, pending-model first setup, preserved pins/task/session, EN/ZH 1440/390/320px unclipped controls, local profile scrolling/management and no storage/session token leaks. No downloads or live API calls.");
} finally { await browser.close(); await new Promise(resolve => server.httpServer.close(resolve)); }
