import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const source = readFileSync(new URL("../src/colorTheme.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const key = "liquid-agent-color-theme-v1";

function setup(saved = null, unavailable = false) {
  const values = new Map(saved === null ? [] : [[key, saved]]);
  const window = new EventTarget();
  window.localStorage = {
    getItem(name) { if (unavailable) throw new Error("Storage unavailable"); return values.get(name) ?? null; },
    setItem(name, value) { if (unavailable) throw new Error("Storage unavailable"); values.set(name, value); },
  };
  const document = { documentElement: { dataset: {} } };
  const exports = {};
  runInNewContext(code, { exports, window, document, Event });
  return { api: exports, window, document, values };
}

test("first visit and unknown saved colours use sage", () => {
  for (const saved of [null, "legacy", "<script>"]) {
    const { api } = setup(saved);
    api.initializeColorTheme();
    assert.equal(api.currentColorTheme(), "sage");
  }
});

test("all four palettes restore without changing any layout attribute", () => {
  for (const theme of ["sage", "rose", "sky", "stone"]) {
    const { api, document } = setup(theme);
    api.initializeColorTheme();
    assert.equal(api.currentColorTheme(), theme);
    assert.deepEqual(document.documentElement.dataset, { colorTheme: theme });
  }
});

test("selection saves the preference and notifies local pickers", () => {
  const { api, values } = setup();
  let calls = 0;
  const unsubscribe = api.subscribeColorTheme(() => calls++);
  api.setColorTheme("sky");
  assert.equal(api.currentColorTheme(), "sky");
  assert.equal(values.get(key), "sky");
  assert.equal(calls, 1);
  unsubscribe();
  api.setColorTheme("rose");
  assert.equal(calls, 1);
});

test("storage changes from another tab sync and unrelated keys are ignored", () => {
  const { api, window, values } = setup("sage");
  let calls = 0;
  api.subscribeColorTheme(() => calls++);
  values.set(key, "rose");
  const dispatch = name => window.dispatchEvent(Object.assign(new Event("storage"), { key: name }));
  dispatch("conversation-history");
  assert.equal(calls, 0);
  dispatch(key);
  assert.equal(api.currentColorTheme(), "rose");
  values.clear();
  dispatch(null);
  assert.equal(api.currentColorTheme(), "sage");
  assert.equal(calls, 2);
});

test("blocked browser storage still permits an in-memory selection", () => {
  const { api } = setup(null, true);
  api.initializeColorTheme();
  api.setColorTheme("stone");
  assert.equal(api.currentColorTheme(), "stone");
});

test("invalid updates are sanitized before persistence", () => {
  const { api, values } = setup();
  api.setColorTheme("not-a-theme");
  assert.equal(api.currentColorTheme(), "sage");
  assert.equal(values.get(key), "sage");
});

test("palette overrides contain colour tokens only, never layout or image rules", () => {
  const css = readFileSync(new URL("../src/theme.css", import.meta.url), "utf8");
  const palettes = [...css.matchAll(/:root\[data-color-theme="(\w+)"\]\s*\{([^}]+)\}/g)];
  assert.equal(palettes.length, 3);
  for (const [, , body] of palettes) {
    for (const declaration of body.split(";").map(value => value.trim()).filter(Boolean)) {
      assert.match(declaration, /^--[a-z-]+:\s*#[0-9a-f]{6}$/i);
    }
  }
});

test("the user-message Edit entry point uses theme ink", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const css = readFileSync(new URL("../src/theme.css", import.meta.url), "utf8");
  assert.match(app, /className="edit-trigger"/);
  assert.match(css, /\.message\.user \.edit-trigger\s*\{\s*color: var\(--ink\)/);
});

test("saved wide panels fit after resizing back to a smaller desktop", () => {
  const source = readFileSync(new URL("../src/panelLayout.ts", import.meta.url), "utf8");
  const exports = {};
  runInNewContext(ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText, { exports });
  for (const viewport of [1181, 1280, 1440, 1920]) {
    const right = exports.fittedRightPanelWidth(viewport, 380, 820);
    assert.ok(380 + right + 360 + 56 <= viewport);
    assert.ok(right >= 360);
  }
  assert.equal(exports.fittedRightPanelWidth(1920, 380, 820), 820);
});
