import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const root = new URL("../src/", import.meta.url);
const messages = JSON.parse(readFileSync(new URL("locales/zh-CN.json", root), "utf8"));
const portal = JSON.parse(readFileSync(new URL("locales/portal.zh-CN.json", root), "utf8"));
const catalog = { ...messages, ...portal };
const source = readFileSync(new URL("i18n.ts", root), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const key = "liquid-agent-language-v1";
function setup(saved = null, unavailable = false) {
  const values = new Map(saved === null ? [] : [[key, saved]]);
  const window = new EventTarget();
  window.localStorage = {
    getItem(name) { if (unavailable) throw new Error("Storage unavailable"); return values.get(name) ?? null; },
    setItem(name, value) { if (unavailable) throw new Error("Storage unavailable"); values.set(name, value); },
  };
  const navigator = { language: "zh-CN", languages: ["zh-CN", "zh"] };
  const document = { documentElement: { lang: "en", dataset: { colorTheme: "rose" } } };
  const exports = {};
  runInNewContext(code, { exports, window, document, navigator, Event, require: name => ({ default: name.includes("portal") ? portal : messages }) });
  return { api: exports, window, document, values };
}

test("English default even with a Chinese browser; only the two supported locales can be persisted", () => {
  for (const saved of [null, "en", "fr", "zh", "<script>"]) {
    const { api, document } = setup(saved);
    api.initializeLanguage();
    assert.equal(api.currentLanguage(), "en");
    assert.equal(document.documentElement.lang, "en");
    assert.equal(api.t("New chat"), "New chat");
  }
});

test("switching persists and notifies without touching workspace or colour state", () => {
  const { api, values, document } = setup();
  values.set("conversation-history", "unchanged");
  let calls = 0;
  const unsubscribe = api.subscribeLanguage(() => calls++);
  api.setLanguage("zh-CN");
  assert.equal(api.t("New chat"), messages["New chat"]);
  assert.equal(document.documentElement.lang, "zh-CN");
  assert.equal(values.get(key), "zh-CN");
  assert.equal(values.get("conversation-history"), "unchanged");
  assert.deepEqual(document.documentElement.dataset, { colorTheme: "rose" });
  assert.equal(calls, 1);
  unsubscribe();
  api.setLanguage("en");
  assert.equal(calls, 1);
});

test("reload, other-tab changes, removal and restricted storage are handled", () => {
  const { api, window, values } = setup("zh-CN");
  api.initializeLanguage();
  assert.equal(api.t("Results"), messages.Results);
  let calls = 0;
  api.subscribeLanguage(() => calls++);
  const dispatch = name => window.dispatchEvent(Object.assign(new Event("storage"), { key: name }));
  values.set(key, "en");
  dispatch("conversation-history");
  assert.equal(calls, 0);
  dispatch(key);
  assert.equal(api.currentLanguage(), "en");
  values.clear();
  dispatch(null);
  assert.equal(calls, 2);
  const restricted = setup(null, true).api;
  restricted.initializeLanguage();
  restricted.setLanguage("zh-CN");
  assert.equal(restricted.t("Plan"), messages.Plan);
});

test("parameters are literal values; counts, whitespace and unknown copy are preserved", () => {
  const { api } = setup();
  api.setLanguage("zh-CN");
  assert.equal(api.t("Delete {0}", { 0: "<b>$& /data/Plan {1}</b>" }), messages["Delete {0}"].replace("{0}", () => "<b>$& /data/Plan {1}</b>"));
  assert.equal(api.t(" Save "), ` ${messages.Save} `);
  for (const n of [0, 1, 2]) assert.equal(api.uiCount(n, "{count} result item", "{count} result items"), messages["{count} result items"].replace("{count}", String(n)));
  for (const value of ["/data/Results", "/plan", "gpt-example", "unknown scientific finding", "constructor", "toString", "__proto__", 12, null]) assert.equal(api.t(value), value);
  api.setLanguage("en");
  assert.equal(api.uiCount(2, "{count} result item", "{count} result items"), "2 result items");
});

test("catalogs have nonempty translations with matching interpolation parameters", () => {
  assert.equal(Object.keys(messages).filter(key => key in portal).length, 0, "Use one catalog entry per source string");
  for (const [key, value] of Object.entries(catalog)) {
    assert.ok(value.trim(), key);
    const params = text => [...text.matchAll(/\{(\w+)\}/g)].map(match => match[1]).sort();
    assert.deepEqual(params(value), params(key), key);
  }
});

test("all explicit UI translations have catalog coverage", () => {
  const unchanged = new Set(["Liquid Agent", "LiquidBiopsy", "OpenAI", "openai", "OpenAI GPT", "liquid-agent"]);
  const missing = new Set();
  for (const name of ["App.tsx", "LanguagePicker.tsx", "ThemePicker.tsx", "SkillTree.tsx"]) {
    const text = readFileSync(new URL(name, root), "utf8");
    const file = ts.createSourceFile(name, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const visit = node => {
      if (ts.isCallExpression(node) && node.expression.getText(file) === "t" && ts.isStringLiteral(node.arguments[0])) {
        const key = node.arguments[0].text.trim();
        if (!(key in catalog) && !unchanged.has(key)) missing.add(key);
      }
      ts.forEachChild(node, visit);
    };
    visit(file);
  }
  assert.deepEqual([...missing], []);
});

test("Web locale is not propagated to the CLI, agent transport or Markdown content", () => {
  for (const name of ["../bin/liquid-agent.mjs", "../src/agentTransport.ts"]) {
    const text = readFileSync(new URL(name, import.meta.url), "utf8");
    assert.doesNotMatch(text, /i18n|currentLanguage|zh-CN/);
  }
  const app = readFileSync(new URL("App.tsx", root), "utf8");
  assert.match(app, /<MarkdownText text=\{message.body\}/);
  assert.doesNotMatch(app, /<MarkdownText text=\{t\(/);
});
