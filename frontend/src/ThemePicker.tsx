import { useSyncExternalStore } from "react";
import { COLOR_THEMES, currentColorTheme, setColorTheme, subscribeColorTheme } from "./colorTheme";
import { currentLanguage, subscribeLanguage, t } from "./i18n";

export function ThemePicker() {
  useSyncExternalStore(subscribeLanguage, currentLanguage, () => "en");
  const theme = useSyncExternalStore(subscribeColorTheme, currentColorTheme, () => "sage");
  return (
    <label className="theme-picker" title={t("Colour theme")}>
      <span className="theme-swatch" aria-hidden="true" />
      <select aria-label={t("Colour theme")} value={theme} onChange={event => setColorTheme(event.target.value)}>
        {COLOR_THEMES.map(option => <option key={option.id} value={option.id}>{t(option.label)}</option>)}
      </select>
    </label>
  );
}
