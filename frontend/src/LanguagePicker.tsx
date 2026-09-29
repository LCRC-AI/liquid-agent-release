import { useSyncExternalStore } from "react";
import { currentLanguage, setLanguage, subscribeLanguage, t } from "./i18n";

export function LanguagePicker() {
  const language = useSyncExternalStore(subscribeLanguage, currentLanguage, () => "en");
  return (
    <label className="language-picker" title={t("Interface language only; conversations, reports and skill documents keep their original language.")}>
      <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
        <circle cx="12" cy="12" r="9" />
        <ellipse cx="12" cy="12" rx="4" ry="9" />
        <path d="M3 12h18" />
      </svg>
      <select aria-label={t("Interface language")} value={language} onChange={event => setLanguage(event.target.value)}>
        <option value="en">English</option>
        <option value="zh-CN">{t("Chinese")}</option>
      </select>
    </label>
  );
}
