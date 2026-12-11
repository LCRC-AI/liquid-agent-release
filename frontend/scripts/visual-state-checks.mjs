import assert from "node:assert/strict";

// Measure computed text against composited ancestor backgrounds, not CSS source
// strings. Gradients/images still require the accompanying screenshot review.
export async function readable(locator, label, { placeholder = false, selection = false, minimum = 4.5 } = {}) {
  const measured = await locator.evaluate((element, options) => {
    const rgba = value => {
      const values = value.match(/[\d.]+/g)?.map(Number) || [0, 0, 0, 0];
      if (value.startsWith("color(")) return [...values.slice(0, 3).map(v => v * 255), values[3] ?? 1];
      return [...values.slice(0, 3), values[3] ?? 1];
    };
    const blend = (front, back) => front.slice(0, 3).map((c, i) => c * front[3] + back[i] * (1 - front[3]));
    const ancestors = [];
    for (let node = element; node; node = node.parentElement) ancestors.unshift(node);
    let background = [255, 255, 255];
    for (const node of ancestors) background = blend(rgba(getComputedStyle(node).backgroundColor), background);
    const style = getComputedStyle(element, options.selection ? "::selection" : options.placeholder ? "::placeholder" : null);
    if (options.selection) background = blend(rgba(style.backgroundColor), background);
    const ink = rgba(style.color);
    ink[3] *= Number(style.opacity);
    const foreground = blend(ink, background);
    const luminance = rgb => rgb.map(c => c / 255).map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4)
      .reduce((sum, c, i) => sum + c * [.2126, .7152, .0722][i], 0);
    const a = luminance(foreground), b = luminance(background);
    return { ratio: (Math.max(a, b) + .05) / (Math.min(a, b) + .05), color: style.color,
      fill: style.webkitTextFillColor, background, outline: getComputedStyle(element).outlineStyle };
  }, { placeholder, selection });
  assert.ok(measured.ratio >= minimum, `${label}: contrast ${measured.ratio.toFixed(2)} < ${minimum}; ${JSON.stringify(measured)}`);
  if (!placeholder && !selection && await locator.evaluate(e => e.matches('input, textarea'))) {
    assert.equal(measured.fill, measured.color, `${label}: browser text fill must match readable foreground`);
  }
  return measured.ratio;
}

export async function auditVisualStates({ page, copy, screenshot }) {
  const measurements = [];
  for (const language of ["en", "zh-CN"]) {
    await page.locator('.language-picker select').selectOption(language);
    for (const theme of ["sage", "rose", "sky", "stone"]) {
      await page.locator('.theme-picker select').selectOption(theme);
      for (const width of [390, 1024, 1440]) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
        const label = `${language}/${theme}/${width}`;
        const entry = page.locator('.edit-trigger').last();
        await entry.hover();
        await readable(entry, `${label} Edit hover`);
        await entry.click();
        const editor = page.getByRole('textbox', { name: copy('Edit message', language), exact: true });
        assert.equal(await editor.evaluate(e => document.activeElement === e), true, 'Editing must focus the text');
        assert.notEqual(await editor.evaluate(e => getComputedStyle(e).outlineStyle), 'none', 'Focused text must have a visible outline');
        measurements.push(await readable(editor, `${label} editor focus`));
        const original = await editor.inputValue();
        const draft = 'Compare samples A and B.\n请保留完整的输入内容，不要立即执行分析。';
        await editor.fill(draft);
        await editor.press('ControlOrMeta+A');
        await readable(editor, `${label} selected text`, { selection: true });
        const save = page.getByRole('button', { name: copy('Save and resend', language), exact: true });
        const cancel = page.locator('.edit-message').getByRole('button', { name: copy('Cancel', language), exact: true });
        await readable(save, `${label} save`);
        await save.hover();
        await readable(save, `${label} save hover`);
        await readable(cancel, `${label} cancel`);
        await cancel.hover();
        await readable(cancel, `${label} cancel hover`);
        await readable(editor, `${label} editor after blur`);
        await readable(page.locator('.edit-help'), `${label} edit explanation`);
        await editor.fill('  ');
        assert.equal(await save.isDisabled(), true, 'Whitespace cannot be resent');
        await readable(save, `${label} disabled save`, { minimum: 3 });
        await editor.fill(draft);
        const geometry = await editor.boundingBox();
        const pane = await page.locator('.conversation-pane').boundingBox();
        assert.ok(geometry.width >= Math.min(220, pane.width * .5), 'Editor must not collapse to a tiny bubble');
        assert.ok(geometry.x >= 0 && geometry.x + geometry.width <= width, 'Editor must fit the screen');
        if (width !== 1024) await screenshot(`edit-${language}-${theme}-${width}`);
        await cancel.click();
        assert.equal(await editor.count(), 0);
        assert.ok((await page.locator('.message.user').last().innerText()).includes(original), 'Cancel must preserve the original message');
        await entry.click();
        await editor.fill('Discard this draft');
        await editor.press('Escape');
        assert.equal(await editor.count(), 0, 'Escape must cancel editing');
        const composer = page.locator('.composer textarea');
        await composer.focus();
        await readable(composer, `${label} composer`);
        await readable(composer, `${label} composer placeholder`, { placeholder: true });
        await page.getByRole('button', { name: copy('New chat', language), exact: true }).first().click();
        const dialog = page.getByRole('dialog');
        const path = dialog.getByRole('textbox', { name: copy('Dataset path', language), exact: true });
        await path.fill('/local/reference-data/long-dataset-name');
        await readable(path, `${label} dataset field`);
        await readable(path, `${label} dataset placeholder`, { placeholder: true });
        for (const button of await dialog.locator('button:enabled').all()) {
          await readable(button, `${label} dialog button ${await button.innerText()}`);
        }
        await page.getByRole('button', { name: copy('Close new chat dialog', language), exact: true }).click();
        await page.getByRole('button', { name: copy('Select LLM', language), exact: true }).click();
        await page.getByRole('menuitem').filter({ hasText: copy('Manage keys', language) }).click();
        const keyField = page.getByLabel(copy('LLM API token', language), { exact: true });
        await keyField.waitFor({ state: 'visible' });
        await keyField.focus();
        await readable(keyField, `${label} API setting field`);
        await readable(keyField, `${label} API setting placeholder`, { placeholder: true });
        const keyManager = page.getByRole('dialog', { name: copy('Manage API keys', language), exact: true });
        await keyManager.getByRole('button', { name: copy('Cancel', language), exact: true }).click();
        await keyField.waitFor({ state: 'hidden' });
        await keyManager.getByRole('button', { name: copy('Done', language), exact: true }).click();
        await keyManager.waitFor({ state: 'hidden' });
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: horizontal overflow`);
      }
    }
  }
  console.log(`VISUAL PASS: 24 theme/language/viewport combinations; editor minimum contrast ${Math.min(...measurements).toFixed(2)}:1; selection, focus, hover, disabled save, dialog fields, cancel/Escape, and clipping checked.`);
}
