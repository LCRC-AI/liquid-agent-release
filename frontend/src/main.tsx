import React from "react";
import ReactDOM from "react-dom/client";
import { App } from "./App";
import { initializeColorTheme } from "./colorTheme";
import { initializeLanguage } from "./i18n";
import { syncInstallationUiState } from "./installIdentity";
import "./styles.css";
import "./theme.css";
import "./sidebar.css";

initializeColorTheme();
initializeLanguage();

const mount = () => ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><App /></React.StrictMode>
);

void syncInstallationUiState().finally(mount);
