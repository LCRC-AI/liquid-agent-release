#!/usr/bin/env node
import { spawn } from "node:child_process";
import { mkdir, mkdtemp, rm, utimes, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";

const scriptDir = dirname(fileURLToPath(import.meta.url));
const frontendRoot = resolve(scriptDir, "..");
const repoRoot = resolve(frontendRoot, "..");
const cliPath = join(frontendRoot, "bin", "liquid-agent.mjs");

const port = Number(process.env.LIQUID_AGENT_SMOKE_PORT || 18765);
const baseUrl = `http://127.0.0.1:${port}`;
const uiStateKey = "liquidbiopsy.web.uiState.v1";
const keepSmokeArtifacts = process.env.LIQUID_AGENT_SMOKE_KEEP === "1";
const failures = [];
let server;
let browser;
let smokeDataRootDir;
let smokeHomeDir;
let datasetDir;
let secondDatasetDir;
let skillRootDir;
let skillSourceFile;

function assert(condition, message) {
  if (!condition) failures.push(message);
}

async function waitForHealth(timeoutMs = 30000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    try {
      const response = await fetch(`${baseUrl}/api/system/health`, { cache: "no-store" });
      if (response.ok) return;
    } catch {
      // Server is still starting.
    }
    await new Promise((resolveDelay) => setTimeout(resolveDelay, 350));
  }
  throw new Error(`Timed out waiting for ${baseUrl}/api/system/health`);
}

async function waitForServerDown(timeoutMs = 12000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 700);
      const response = await fetch(`${baseUrl}/api/system/health`, { cache: "no-store", signal: controller.signal });
      clearTimeout(timer);
      if (!response.ok) return;
    } catch {
      return;
    }
    await new Promise((resolveDelay) => setTimeout(resolveDelay, 300));
  }
  throw new Error(`Timed out waiting for ${baseUrl} to stop`);
}

async function startServer() {
  server = spawn(process.execPath, [cliPath, "web", "--port", String(port)], {
    cwd: repoRoot,
    env: {
      ...process.env,
      LIQUIDBIOPSY_CONFIG_DIR: join(smokeHomeDir, "config"),
      LIQUID_BIOPSY_DATA_ROOT: smokeDataRootDir,
      LIQUID_BIOPSY_TASK_STATE_ROOT: join(smokeHomeDir, "task-state"),
      LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT: join(smokeDataRootDir, "conversation-outputs"),
      OPENAI_API_KEY: "",
      GEMINI_API_KEY: "",
      GOOGLE_API_KEY: "",
      LIQUIDBIOPSY_LLM_API_KEY: "",
      LIQUID_AGENT_NO_OPEN: "1",
      LIQUID_AGENT_NO_BANNER: "1",
      // This suite closes pages between scenarios and explicitly owns server
      // restarts. Page-close shutdown has separate lifecycle regression tests.
      LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR: "1",
      LIQUID_BIOPSY_SKILLS_ROOT: skillRootDir || "",
      LIQUIDBIOPSY_LLM_PROVIDER: "none",
    },
    stdio: ["ignore", "pipe", "pipe"],
    detached: process.platform !== "win32",
  });
  server.stdout.on("data", (chunk) => process.stdout.write(`[web] ${chunk}`));
  server.stderr.on("data", (chunk) => process.stderr.write(`[web] ${chunk}`));
  await waitForHealth();
}

async function stopServer() {
  if (!server) return;
  if (server.exitCode !== null || server.signalCode) {
    await waitForServerDown().catch(() => undefined);
    server = undefined;
    return;
  }
  const signalServer = (signal) => {
    if (process.platform !== "win32") {
      try {
        process.kill(-server.pid, signal);
        return;
      } catch {
        // Fall through to direct child signalling.
      }
    }
    server.kill(signal);
  };
  signalServer("SIGTERM");
  await new Promise((resolveKill) => {
    const timer = setTimeout(() => {
      if (server.exitCode === null && !server.signalCode) signalServer("SIGKILL");
      resolveKill();
    }, 2500);
    server.once("exit", () => {
      clearTimeout(timer);
      resolveKill();
    });
  });
  await waitForServerDown();
  server = undefined;
}

async function createSmokeDataset() {
  smokeDataRootDir = await mkdtemp(join(tmpdir(), "liquid-agent-smoke-data-root-"));
  smokeHomeDir = await mkdtemp(join(tmpdir(), "liquid-agent-smoke-home-"));
  const geoRoot = join(smokeDataRootDir, "datasets", "geo");
  await mkdir(geoRoot, { recursive: true });
  datasetDir = await mkdtemp(join(geoRoot, "GSESMOKE-"));
  secondDatasetDir = await mkdtemp(join(tmpdir(), "liquid-agent-smoke-joint-"));
  skillRootDir = await mkdtemp(join(tmpdir(), "liquid-agent-smoke-skills-"));
  await writeFile(join(datasetDir, "metadata.csv"), "sample_id,group\nS1,control\nS2,case\n", "utf-8");
  await writeFile(join(datasetDir, "fragments.bed"), "chr1\t100\t180\tS1\nchr1\t200\t285\tS2\n", "utf-8");
  await writeFile(join(secondDatasetDir, "metadata.csv"), "sample_id,group\nJ1,case\nJ2,control\n", "utf-8");
  await writeFile(join(secondDatasetDir, "joint_fragments.bed"), "chr1\t50\t125\tJ1\nchr1\t220\t315\tJ2\n", "utf-8");
  skillSourceFile = join(datasetDir, "skill-note.md");
  await writeFile(
    skillSourceFile,
    [
      "# Smoke Skill Note",
      "",
      "For liquid biopsy cfDNA review, inspect fragmentomics QC, methylation assay family, copy number signal quality, and variant VAF summaries before interpreting exploratory group separation.",
      "When cohort labels are inferred from filenames, keep the interpretation conservative and request metadata confirmation.",
      "",
    ].join("\n"),
    "utf-8"
  );
  const oldRunDir = join(datasetDir, "visualisation", "cfdna", "run_old");
  const newRunDir = join(datasetDir, "visualisation", "cfdna", "run_new");
  const externalSiteDir = join(datasetDir, "visualisation", "publication_site");
  const sourceSiteDir = join(datasetDir, "source_site");
  const publicationPagesDir = join(datasetDir, "publication_pages");
  const webPagesDir = join(datasetDir, "webpages");
  const supplementaryDir = join(datasetDir, "supplementary");
  const pubmedCacheDir = join(datasetDir, "analysis", "cfdna", "pubmed_cache");
  const articleArchiveDir = join(datasetDir, "visualisation", "cfdna", "article_archive");
  const internalReportDir = join(datasetDir, "analysis", "run_20260613_120000", "reports");
  await mkdir(oldRunDir, { recursive: true });
  await mkdir(newRunDir, { recursive: true });
  await mkdir(externalSiteDir, { recursive: true });
  await mkdir(sourceSiteDir, { recursive: true });
  await mkdir(publicationPagesDir, { recursive: true });
  await mkdir(webPagesDir, { recursive: true });
  await mkdir(supplementaryDir, { recursive: true });
  await mkdir(pubmedCacheDir, { recursive: true });
  await mkdir(articleArchiveDir, { recursive: true });
  await mkdir(internalReportDir, { recursive: true });
  const oldHeatmap = join(oldRunDir, "cfdna_smoke_heatmap.png");
  const newHeatmap = join(newRunDir, "cfdna_smoke_heatmap.png");
  const oldProjection = join(oldRunDir, "projection_interactive.html");
  const newProjection = join(newRunDir, "projection_interactive.html");
  const externalInteractive = join(newRunDir, "publication_interactive.html");
  const genericHtmlWidget = join(newRunDir, "plot_interactive.html");
  await writeFile(oldHeatmap, "old fake png\n", "utf-8");
  await writeFile(newHeatmap, "new fake png\n", "utf-8");
  await writeFile(oldProjection, "<html><body>old projection</body></html>\n", "utf-8");
  await writeFile(newProjection, "<html><body>new projection</body></html>\n", "utf-8");
  await writeFile(externalInteractive, "<html><body>external publication widget</body></html>\n", "utf-8");
  await writeFile(genericHtmlWidget, "<html><body>generic external widget</body></html>\n", "utf-8");
  await writeFile(join(newRunDir, "cfdna_smoke_table.csv"), "sample_id,score,status\nS1,0.81,case\nS2,0.19,control\n", "utf-8");
  await writeFile(join(externalSiteDir, "index.html"), "<html><body>external publication site</body></html>\n", "utf-8");
  await writeFile(join(sourceSiteDir, "study_home.html"), "<html><body>external study site</body></html>\n", "utf-8");
  await writeFile(join(publicationPagesDir, "pubmed_record.html"), "<html><body>pubmed</body></html>\n", "utf-8");
  await writeFile(join(webPagesDir, "ncbi_project.html"), "<html><body>ncbi</body></html>\n", "utf-8");
  await writeFile(join(supplementaryDir, "supplement_table.html"), "<html><body>supplement</body></html>\n", "utf-8");
  await writeFile(join(pubmedCacheDir, "projection_interactive.html"), "<html><body>cached pubmed-style plot</body></html>\n", "utf-8");
  await writeFile(join(articleArchiveDir, "cfdna_article_interactive.html"), "<html><body>article cache</body></html>\n", "utf-8");
  await writeFile(join(internalReportDir, "report.html"), "<html><body>agent pipeline report</body></html>\n", "utf-8");
  const now = new Date();
  await utimes(oldHeatmap, new Date(now.getTime() - 120000), new Date(now.getTime() - 120000));
  await utimes(newHeatmap, now, now);
  await utimes(oldProjection, new Date(now.getTime() - 120000), new Date(now.getTime() - 120000));
  await utimes(newProjection, now, now);
  return datasetDir;
}

async function seedSmokeResultArtifacts() {
  const newRunDir = join(datasetDir, "visualisation", "cfdna", "run_new");
  const reportDir = join(datasetDir, "assistant", "reports");
  await mkdir(newRunDir, { recursive: true });
  await mkdir(reportDir, { recursive: true });
  const newHeatmap = join(newRunDir, "cfdna_smoke_heatmap.png");
  const newTable = join(newRunDir, "cfdna_smoke_table.csv");
  await writeFile(newHeatmap, "new fake png\n", "utf-8");
  await writeFile(newTable, "sample_id,score,status\nS1,0.81,case\nS2,0.19,control\n", "utf-8");
  await writeFile(
    join(reportDir, "smoke_restart_report.md"),
    [
      "# Smoke restart report",
      "",
      "This report verifies that undeleted conversations can reload their own result artifacts after the local web service restarts.",
      "",
      "| sample_id | score | status |",
      "| --- | ---: | --- |",
      "| S1 | 0.81 | case |",
      "| S2 | 0.19 | control |",
      "",
    ].join("\n"),
    "utf-8"
  );
  const now = new Date();
  await utimes(newHeatmap, now, now);
  await utimes(newTable, now, now);
}

async function text(page, selector) {
  return (await page.locator(selector).textContent())?.replace(/\s+/g, " ").trim() || "";
}

async function assertPlanPanelLayout(page, label) {
  const layout = await page.evaluate(() => {
    const rect = (selector) => {
      const element = document.querySelector(selector);
      if (!element) return null;
      const box = element.getBoundingClientRect();
      return { top: box.top, bottom: box.bottom };
    };
    const history = rect(".plan-history-open");
    const meta = rect(".plan-meta-strip");
    const markdown = rect(".plan-markdown-card");
    return {
      hasHistory: Boolean(history),
      hasMarkdown: Boolean(markdown),
      overlapHistoryMeta: Boolean(history && meta && history.bottom > meta.top),
      overlapMetaMarkdown: Boolean(meta && markdown && meta.bottom > markdown.top),
      overlapHistoryMarkdown: Boolean(history && markdown && history.bottom > markdown.top),
    };
  });
  assert(layout.hasHistory, `${label}: plan tag is missing.`);
  assert(layout.hasMarkdown, `${label}: plan markdown is missing.`);
  assert(!layout.overlapHistoryMeta, `${label}: plan tag overlaps metadata strip.`);
  assert(!layout.overlapMetaMarkdown, `${label}: plan metadata strip overlaps markdown.`);
  assert(!layout.overlapHistoryMarkdown, `${label}: plan tag overlaps markdown.`);
}

async function runRouteAudit(page) {
  const routes = [
    { hash: "#/", selector: ".portal-hero", label: "Portal home" },
    { hash: "#/start", selector: ".portal-hero", label: "Legacy workflow route" },
    { hash: "#/evidence", selector: "#gallery", label: "Legacy evidence route" },
    { hash: "#/capabilities", selector: "#gallery", label: "Legacy capabilities route" },
    { hash: "#/trust", selector: "#guides", label: "Legacy trust route" },
    { hash: "#/install", selector: "#install", label: "Install section" },
    { hash: "#/gallery", selector: ".portal-gallery-overview", label: "Gallery index" },
    { hash: "#/gallery/variant", selector: ".portal-run-package", label: "Gallery detail" },
    { hash: "#/guides", selector: ".portal-guide-flow", label: "Guides index" },
    { hash: "#/guides/deployment", selector: "#guide-detail", label: "Deployment guide" },
    { hash: "#/about", selector: ".portal-principle-lab", label: "Vision page" },
    { hash: "#/agent", selector: ".app-shell", label: "Agent client" },
  ];

  for (const route of routes) {
    await page.goto(`${baseUrl}/${route.hash}`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(180);
    assert(await page.locator(route.selector).count() >= 1, `${route.label} route did not render ${route.selector}.`);
  }
}

async function runPortalSmoke(page) {
  await page.goto(`${baseUrl}/#/`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(300);
  assert(await text(page, "h1") === "Start with data. Get to analysis.", "Portal home hero did not render.");
  assert(await page.locator(".portal-nav-cta").count() === 1, "Portal Try it button is missing.");
  assert(await page.locator(".portal-footer").count() === 1, "Portal footer site map is missing.");
  assert(await page.locator('.portal-tags a.active[href="#/"]').count() === 1, "Portal nav did not mark Home as active.");
  assert(await page.locator(".portal-tags a").count() === 6, "Portal top navigation should stay compact.");
  assert(await page.locator('.portal-tags a[href="#/start"]').count() === 0, "Portal top navigation should not expose redundant Workflow tab.");
  assert(await page.locator('.portal-tags a[href="#/launch"]').count() === 0, "Portal top navigation should not expose redundant Launch tab.");
  assert(await page.locator('.portal-tags a[href="#/evidence"]').count() === 0, "Portal top navigation should not expose redundant Evidence tab.");
  assert(await page.locator('.portal-tags a[href="#/capabilities"]').count() === 0, "Portal top navigation should not expose redundant Capabilities tab.");
  assert(await page.locator('.portal-tags a[href="#/trust"]').count() === 0, "Portal top navigation should not expose redundant Trust tab.");
  assert(await page.locator('.portal-tags a[href="#/handoff"]').count() === 0, "Portal top navigation should not expose redundant Try it handoff tab.");
  assert(await page.locator("#start").count() === 0, "Home should not retain a separate Workflow section.");
  assert(await page.locator("#evidence").count() === 0, "Home should not retain a separate Evidence section.");
  assert(await page.locator("#capabilities").count() === 0, "Home should not retain a separate Capabilities section.");
  assert(await page.locator("#trust").count() === 0, "Home should not retain a separate Trust section.");
  assert(await page.locator("#gallery .portal-sample-list button").count() >= 4, "Home Examples section should absorb capability/evidence discovery.");
  await page.goto(`${baseUrl}/#/launch`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => {
    const hero = document.querySelector(".portal-hero");
    if (!hero) return false;
    const top = hero.getBoundingClientRect().top;
    return location.hash === "#/launch" && top >= 0 && top <= 140;
  });
  await page.goto(`${baseUrl}/#/trust`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => {
    const guides = document.querySelector("#guides .portal-section-heading");
    if (!guides) return false;
    const top = guides.getBoundingClientRect().top;
    return location.hash === "#/trust" && top >= 40 && top <= 140;
  });
  await page.goto(`${baseUrl}/#/handoff`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => {
    const hero = document.querySelector(".portal-hero");
    if (!hero) return false;
    const top = hero.getBoundingClientRect().top;
    return location.hash === "#/handoff" && top >= 0 && top <= 140;
  });
  await page.goto(`${baseUrl}/#/evidence`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => {
    const galleryHeading = document.querySelector("#gallery .portal-section-heading");
    if (!galleryHeading) return false;
    const top = galleryHeading.getBoundingClientRect().top;
    return location.hash === "#/evidence" && top >= 40 && top <= 140;
  });
  await page.locator('#gallery .portal-sample-list button', { hasText: "Variant / VAF" }).click();
  assert((await text(page, ".portal-sample-meta")).includes("Variant / VAF"), "Home Examples section did not switch to the selected capability.");
  await page.locator('#gallery a[href="#/gallery/variant"]').click();
  await page.waitForFunction(() => location.hash === "#/gallery/variant");
  assert(await text(page, ".portal-sample-matrix a.active strong") === "Variant / VAF", "Home Examples section did not open the matching Gallery example.");
  await page.goto(`${baseUrl}/#/`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(250);

  await page.evaluate(() => document.querySelector(".portal-shell")?.scrollTo({ top: 99999, behavior: "instant" }));
  await page.waitForTimeout(150);
  assert(await page.locator(".portal-footer code").count() >= 4, "Portal footer launch commands are missing.");
  assert(await page.locator('.portal-footer a[href="#/handoff"]').count() === 0, "Portal footer should not expose redundant Try it flow link.");
  assert(await page.locator('.portal-footer a[href="#/about"]').count() === 1, "Portal footer is missing the About link.");
  await page.locator(".portal-command-pill").filter({ hasText: /^liqcopy$/ }).click();
  await page.waitForFunction(() => {
    const commandButton = Array.from(document.querySelectorAll(".portal-command-pill"))
      .find((button) => button.querySelector("code")?.textContent?.trim() === "liq");
    return commandButton?.querySelector("span")?.textContent?.trim() === "copied";
  });
  await page.locator('.portal-footer a[href="#/gallery/joint"]').click();
  await page.waitForFunction(() => location.hash === "#/gallery/joint");
  assert(await page.locator(".portal-run-explorer").count() === 1, "Footer example link did not open Gallery detail.");

  await page.goto(`${baseUrl}/#/install`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(350);
  assert(await page.locator(".portal-setup-board").count() === 1, "Home install setup board is missing.");
  assert(await page.locator(".portal-setup-lanes button").count() === 4, "Home install setup paths are missing.");
  assert(await text(page, ".portal-setup-lanes button.active strong") === "Web workspace", "Home install default setup path should be Web workspace.");
  await page.locator(".portal-setup-lanes button", { hasText: "Linux install" }).click();
  assert((await text(page, ".portal-setup-command code")).includes("install_liquid_agent_linux.sh"), "Linux installation command did not update.");
  await page.locator(".portal-setup-lanes button", { hasText: "Web workspace" }).click();
  assert(await text(page, ".portal-setup-detail h3") === "Open the local agent workspace.", "Home install setup detail did not switch to Web workspace.");
  assert(await text(page, ".portal-setup-command code") === "liquid-agent", "Home install setup command did not update.");
  assert(await page.locator(".portal-setup-detail a").first().getAttribute("href") === "#/guides/data", "Home install setup guide link is wrong.");
  await page.locator(".portal-setup-command").click();
  await page.waitForFunction(() => document.querySelector(".portal-setup-command small")?.textContent?.trim() === "copied");
  assert(await page.locator(".portal-install-shortcuts button").count() === 4, "Home install shortcut commands are missing.");
  await page.locator(".portal-install-shortcuts button", { hasText: "liquid-agent client" }).click();
  await page.waitForFunction(() => {
    const commandButton = Array.from(document.querySelectorAll(".portal-install-shortcuts button"))
      .find((button) => button.textContent?.includes("liquid-agent client"));
    return commandButton?.querySelector("span")?.textContent?.trim() === "copied";
  });
  await page.goto(`${baseUrl}/#/`, { waitUntil: "domcontentloaded" });

  await page.locator('.portal-hero-actions a[href="#/gallery"]').click();
  await page.waitForTimeout(400);
  assert(page.url().includes("#/gallery"), "Watch a run did not open Gallery.");
  assert(await page.locator(".portal-run-tabs").count() === 1, "Gallery run explorer tabs are missing.");
  assert(await page.locator(".portal-sample-matrix").count() === 1, "Gallery workflow overview is missing.");
  await page.locator(".portal-sample-matrix a", { hasText: "Variant / VAF" }).click();
  await page.waitForFunction(() => location.hash === "#/gallery/variant");
  await page.waitForFunction(() => {
    const detail = document.querySelector("#gallery-run-detail");
    if (!detail) return false;
    const top = detail.getBoundingClientRect().top;
    return top >= 60 && top <= 150;
  });
  assert(await text(page, ".portal-sample-matrix a.active strong") === "Variant / VAF", "Gallery overview selection did not update.");
  assert(await page.locator(".portal-run-actions").count() === 1, "Gallery reusable prompt actions are missing.");
  assert(await page.locator(".portal-sample-provenance").count() === 1, "Gallery dataset card is missing.");
  assert(await page.locator(".portal-sample-provenance-grid article").count() === 4, "Gallery dataset card should disclose reference, run status, input shape, and local run hint.");
  assert(await text(page, ".portal-sample-provenance-head h3") === "MSK-ACCESS cfDNA mutation subset", "Gallery dataset card did not follow selected sample.");
  assert((await text(page, ".portal-sample-provenance-grid")).includes("Variant table detection"), "Gallery dataset card validation text is missing.");
  assert((await text(page, ".portal-sample-provenance-grid")).includes("Executed variant/VAF run"), "Gallery dataset card run status is missing.");
  assert((await text(page, ".portal-sample-provenance-grid")).includes("project/msk_access_2021/suppl"), "Gallery dataset card local run hint is missing.");
  assert((await page.locator(".portal-sample-provenance-head a").getAttribute("href"))?.includes("msk_access_2021"), "Gallery dataset card source link is wrong.");
  await page.locator(".portal-run-actions button", { hasText: "Copy prompt" }).click();
  await page.waitForFunction(() => document.querySelector(".portal-run-actions button")?.textContent?.trim() === "Prompt copied");
  assert(
    await page.locator('.portal-run-actions a[href="#/guides/autopilot"]', { hasText: "Matching guide" }).count() === 1,
    "Variant example should point to the autopilot guide."
  );
  assert(await page.locator(".portal-gallery-receipt").count() === 1, "Gallery run receipt is missing.");
  assert(await page.locator(".portal-gallery-receipt-tabs button").count() === 4, "Gallery run receipt should show four evidence stages.");
  await page.locator(".portal-gallery-receipt-tabs button", { hasText: "Outputs" }).click();
  assert(await text(page, ".portal-gallery-receipt-detail h4") === "4 reviewable artifacts", "Gallery run receipt did not switch to Outputs.");
  assert((await text(page, ".portal-gallery-receipt-detail code")).includes("cfdna_raw_variants__sample_summary.csv"), "Gallery run receipt did not show selected sample artifacts.");
  assert((await text(page, ".portal-gallery-receipt-detail code")).includes("cfdna_raw_variants__vaf_distribution.png"), "Gallery run receipt did not show selected sample figure artifact.");
  assert(await page.locator(".portal-run-package").count() === 1, "Gallery run package is missing.");
  assert(await page.locator(".portal-run-package-grid article").count() === 4, "Gallery run package should expose brief, table, figure, and next action.");
  assert((await text(page, ".portal-run-package-grid")).includes("cfdna_raw_variants__analysis_summary.txt"), "Gallery run package did not show the selected sample report.");
  assert((await text(page, ".portal-run-package-grid")).includes("cfdna_raw_variants__sample_summary.csv"), "Gallery run package did not show the selected sample table.");
  assert((await text(page, ".portal-run-package-grid")).includes("cfdna_raw_variants__vaf_distribution.png"), "Gallery run package did not show the selected sample figure.");
  await page.locator(".portal-run-package-head button", { hasText: "Copy checklist" }).click();
  await page.waitForFunction(() => document.querySelector(".portal-run-package-head button")?.textContent?.trim() === "Copied");
  assert(await page.locator(".portal-operation-playbook").count() === 1, "Gallery operation playbook is missing.");
  assert(await page.locator(".portal-run-trace").count() === 1, "Gallery working trace is missing.");
  assert(await page.locator(".portal-operation-steps button").count() === 6, "Gallery operation playbook should show the main agent controls.");
  await page.locator(".portal-run-tabs button", { hasText: "Plan" }).click();
  assert(await page.locator(".portal-run-panel.plan").count() === 1, "Gallery Plan view did not render.");
  await page.locator(".portal-run-tabs button", { hasText: "Results" }).click();
  assert(await page.locator(".portal-run-panel.results .portal-table-card").count() === 1, "Gallery Results table did not render.");
  await page.locator(".portal-run-tabs button", { hasText: "Artifacts" }).click();
  await page.waitForTimeout(250);
  assert(await page.locator(".portal-run-panel.artifacts .portal-artifact-browser").count() === 1, "Gallery Artifacts view did not render.");
  assert(await text(page, '.portal-run-tabs button[aria-selected="true"]') === "Artifacts", "Gallery active tab highlight did not settle on Artifacts.");
  await page.locator(".portal-operation-steps button", { hasText: "Review" }).click();
  assert(await text(page, ".portal-operation-detail h4") === "Read the outputs, not just the logs.", "Gallery operation playbook did not update the selected operation.");
  assert(await text(page, ".portal-run-trace-card strong") === "Read the outputs, not just the logs.", "Gallery working trace did not follow the selected operation.");
  assert((await text(page, ".portal-run-trace-console p.active")).includes("MSK-ACCESS validation parsed"), "Gallery working trace did not surface the selected sample review note.");
  assert(await text(page, '.portal-run-tabs button[aria-selected="true"]') === "Results", "Gallery Review operation should switch the run view to Results.");
  assert(await page.locator(".portal-operation-detail a").getAttribute("href") === "#/guides/results", "Gallery Review operation should link to the results guide.");
  await page.locator(".portal-page-index a", { hasText: "Supplied CNV matrix" }).click();
  await page.waitForTimeout(300);
  assert(page.url().includes("#/gallery/cnv"), "Gallery sample selection did not update the route.");
  assert(await page.locator(".portal-run-panel.chat").count() === 1, "Gallery sample switch did not return to Chat view.");
  assert((await text(page, ".portal-run-package-grid")).includes("cfdna_cnv_matrix__sample_summary.csv"), "Gallery run package did not update after sample switch.");
  await page.locator(".portal-page-index a", { hasText: "Skill memory" }).click();
  await page.waitForTimeout(300);
  assert(page.url().includes("#/gallery/skills"), "Gallery skill-memory sample did not update the route.");
  assert((await text(page, ".portal-sample-provenance-grid")).includes("Skill distillation"), "Gallery skill-memory provenance does not disclose skill distillation.");
  assert((await text(page, ".portal-run-package-grid")).includes("skill_guided_plan.md"), "Gallery skill-memory run package did not show the guided plan artifact.");
  await page.locator(".portal-run-tabs button", { hasText: "Artifacts" }).click();
  assert((await text(page, ".portal-artifact-browser")).includes("skill_context_trace.json"), "Gallery skill-memory artifacts did not include context trace.");
  await page.locator(".portal-run-actions a", { hasText: "Matching guide" }).click();
  await page.waitForFunction(() => location.hash === "#/guides/llm");
  await page.waitForSelector("#guide-detail h2");
  assert(await text(page, "#guide-detail h2") === "Model control", "Gallery skill-memory matching guide did not open the expected guide.");

  await page.goto(`${baseUrl}/#/`, { waitUntil: "domcontentloaded" });
  await page.locator('.portal-tags a[href="#/guides/setup"]').click();
  await page.waitForTimeout(400);
  assert(page.url().includes("#/guides/setup"), "Desktop Install navigation did not open the setup guide.");
  assert(await text(page, "#guide-detail h2") === "Install and launch", "Desktop Install navigation did not reveal the setup guide.");
  await page.goto(`${baseUrl}/#/guides/setup`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(400);
  assert(await text(page, "#guide-detail h2") === "Install and launch", "Setup guide did not render expected title.");
  assert(await page.locator(".portal-guide-flow").count() === 1, "Guide onboarding flow is missing.");
  assert(await page.locator(".portal-guide-flow-steps button").count() === 6, "Guide onboarding flow should show all guide modules.");
  assert(await text(page, ".portal-guide-flow-steps button.active strong") === "Install and launch", "Guide onboarding flow did not highlight setup.");
  assert(await page.locator(".portal-guide-map").count() === 1, "Guide concept map is missing.");
  assert(await page.locator(".portal-guide-concept-list button").count() === 6, "Guide concept map should show six concepts.");
  await page.locator(".portal-guide-concept-list button", { hasText: "Source model" }).click();
  assert(await text(page, ".portal-guide-concept-detail h3") === "A folder becomes a workspace.", "Guide concept map did not switch to Source model.");
  await page.locator(".portal-guide-concept-detail > button").click();
  await page.waitForFunction(() => document.querySelector(".portal-guide-concept-detail > button small")?.textContent?.trim() === "copied");
  await page.locator(".portal-guide-concept-detail nav button", { hasText: "Open guide" }).click();
  await page.waitForFunction(() => location.hash === "#/guides/data");
  assert(await text(page, "#guide-detail h2") === "Attach data", "Guide concept map did not open the linked data guide.");
  assert(await page.locator(".portal-method-atlas").count() === 1, "Guide method atlas is missing.");
  assert(await page.locator(".portal-method-list button").count() === 7, "Guide method atlas should expose seven full-doc method topics.");
  await page.locator(".portal-method-list button", { hasText: "Public datasets" }).click();
  assert(await text(page, ".portal-method-detail h3") === "Use public references as validation targets, not marketing claims.", "Guide method atlas did not switch to Public datasets.");
  assert(await text(page, ".portal-method-atlas-head code") === "docs/reference/public-liquid-biopsy-datasets.md", "Guide method atlas did not expose the matching docs path.");
  assert(await page.locator(".portal-method-detail a", { hasText: "View example" }).getAttribute("href") === "#/gallery/variant", "Guide method atlas example link is wrong.");
  await page.locator(".portal-method-detail > button").click();
  await page.waitForFunction(() => document.querySelector(".portal-method-detail > button small")?.textContent?.trim() === "copied");
  assert(await page.locator(".portal-guide-chooser").count() === 1, "Guide start chooser is missing.");
  await page.locator(".portal-guide-chooser-list button", { hasText: "Review outputs" }).click();
  await page.waitForFunction(() => location.hash === "#/guides/results");
  assert(await text(page, "#guide-detail h2") === "Inspect outputs", "Guide start chooser did not switch to the results guide.");
  await page.locator(".portal-guide-chooser-detail > button").click();
  await page.waitForFunction(() => document.querySelector(".portal-guide-chooser-detail small")?.textContent?.trim() === "copied");
  assert((await text(page, ".portal-guide-chooser-detail h3")) === "I need to inspect results and decide the next step.", "Guide start chooser detail did not show the selected pathway.");
  await page.locator(".portal-guide-flow-steps button", { hasText: "Model control" }).click();
  await page.waitForFunction(() => location.hash === "#/guides/llm");
  assert(await text(page, "#guide-detail h2") === "Model control", "Guide onboarding flow did not switch to model control.");
  await page.locator(".portal-guide-flow-steps button", { hasText: "Install and launch" }).click();
  await page.waitForFunction(() => location.hash === "#/guides/setup");
  assert(await page.locator(".portal-guide-outcome").count() === 1, "Guide outcome card is missing.");
  await page.locator(".portal-command-rail button", { hasText: "liquid-agent web" }).click();
  await page.waitForFunction(() => {
    const commandButton = Array.from(document.querySelectorAll(".portal-command-rail button"))
      .find((button) => button.textContent?.includes("liquid-agent web"));
    return commandButton?.querySelector("span")?.textContent?.trim() === "copied";
  });
  await page.locator(".portal-guide-stepper button", { hasText: "Next" }).click();
  await page.waitForFunction(() => location.hash === "#/guides/data");
  assert(await text(page, "#guide-detail h2") === "Attach data", "Guide stepper did not advance to the next guide.");

  await page.locator('.portal-tags a[href="#/about"]').click();
  await page.waitForSelector(".portal-principle-lab");
  assert(await text(page, "h1") === "Make liquid-biopsy analysis feel immediate.", "Vision page did not render.");
  await page.locator(".portal-principle-list button", { hasText: "Local by default" }).click();
  assert(await text(page, ".portal-principle-detail h3") === "Local by default.", "Vision principle explorer did not update.");
  assert(await page.locator(".portal-project-map").count() === 1, "Vision project map is missing.");
  assert(await page.locator(".portal-project-layer-list button").count() === 4, "Vision project map should show four layers.");
  await page.locator(".portal-project-layer-list button", { hasText: "Workspace" }).click();
  assert(await text(page, ".portal-project-layer-detail h3") === "A local browser console for real work.", "Vision project map did not update the selected layer.");
  assert(await page.locator(".portal-project-layer-detail a").getAttribute("href") === "#/guides/data", "Vision project map selected layer should link to data guide.");
  assert(await page.locator(".portal-role-lab").count() === 1, "Vision role scenario explorer is missing.");
  assert(await page.locator(".portal-role-list button").count() === 4, "Vision role scenario explorer should show four roles.");
  await page.locator(".portal-role-list button", { hasText: "Translational lead" }).click();
  assert(await text(page, ".portal-role-detail h3") === "What changed, what is weak, and what should we do next?", "Vision role scenario detail did not update.");
  assert(await page.locator(".portal-role-detail a").getAttribute("href") === "#/guides/results", "Vision role scenario link should point to the results guide.");
  assert(await page.locator(".portal-team-strip article").count() === 3, "Vision team model cards are missing.");

  await page.goto(`${baseUrl}/#/`, { waitUntil: "domcontentloaded" });
  await page.evaluate(() => document.querySelector(".portal-shell")?.scrollTo({ top: 2600, behavior: "instant" }));
  await page.waitForTimeout(150);
  await page.locator(".portal-nav-cta").click();
  await page.waitForURL("**/#/agent");
  assert(await page.locator(".conversation-pane").count() === 1, "Local Try it did not return to the existing workspace.");

  await page.goBack({ waitUntil: "domcontentloaded" });
  await page.waitForTimeout(400);
  assert(page.url().includes("#/"), "Browser back did not return to the portal.");
  await page.locator(".portal-nav-cta").click();
  await page.waitForURL("**/#/agent");
  await page.locator(".portal-return-button").click();
  await page.waitForTimeout(500);
  assert(page.url().endsWith("#/"), "Agent Portal home button did not return to the portal.");
}

async function runMobilePortalSmoke(page) {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${baseUrl}/#/`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(300);
  assert(await page.locator(".portal-mobile-toggle").count() === 1, "Mobile portal menu toggle is missing.");
  assert(await page.locator(".portal-tags").evaluate((el) => getComputedStyle(el).display) === "none", "Desktop portal tags should be hidden on mobile.");

  await page.locator(".portal-mobile-toggle").click();
  await page.waitForTimeout(200);
  assert(await page.locator(".portal-mobile-menu").count() === 1, "Mobile portal menu did not open.");
  await page.locator('.portal-mobile-menu a[href="#/guides"]').click();
  await page.waitForSelector(".portal-guide-page-grid");
  assert(page.url().includes("#/guides"), "Mobile Guides menu item did not open guides.");

  await page.goto(`${baseUrl}/#/`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector(".portal-mobile-toggle");
  await page.locator(".portal-mobile-toggle").click();
  await page.waitForTimeout(200);
  await page.locator('.portal-mobile-menu a[href="#/gallery"]').click();
  await page.waitForTimeout(500);
  assert(page.url().includes("#/gallery"), "Mobile Examples menu item did not open gallery.");

  await page.goto(`${baseUrl}/#/`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector(".portal-mobile-toggle");
  await page.locator(".portal-mobile-toggle").click();
  await page.waitForTimeout(200);
  await page.locator('.portal-mobile-menu a[href="#/guides/setup"]').click();
  await page.waitForTimeout(500);
  assert(page.url().includes("#/guides/setup"), "Mobile Install menu item did not open the setup guide.");
  assert(await text(page, "#guide-detail h2") === "Install and launch", "Mobile Install menu item did not reveal the setup guide.");

  await page.goto(`${baseUrl}/#/evidence`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(900);
  const evidenceMobile = await page.evaluate(() => {
    const shell = document.querySelector(".portal-shell");
    const heading = document.querySelector("#gallery .portal-section-heading")?.getBoundingClientRect();
    return {
      overflowX: shell ? shell.scrollWidth > shell.clientWidth + 1 : document.documentElement.scrollWidth > window.innerWidth + 1,
      headingTop: heading ? heading.top : 0,
    };
  });
  assert(!evidenceMobile.overflowX, "Mobile legacy Evidence route has horizontal overflow.");
  assert(evidenceMobile.headingTop >= 40 && evidenceMobile.headingTop <= 120, "Mobile legacy Evidence route did not align to the merged Examples section.");

  await page.locator(".portal-nav-cta").click();
  await page.waitForURL("**/#/agent");
  assert(await page.locator(".conversation-pane").count() === 1, "Mobile local Try it did not return to the workspace.");
}

async function runAgentSmoke(page) {
  await page.setViewportSize({ width: 1365, height: 860 });
  await page.goto(`${baseUrl}/?clear-ui=1#/agent`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(500);
  const chatHistoryPatches = [];
  page.on("request", (request) => {
    if (request.method() !== "PATCH") return;
    if (!/\/api\/session\/[^/]+$/.test(request.url())) return;
    let payload;
    try {
      payload = request.postDataJSON();
    } catch {
      return;
    }
    if (payload && Array.isArray(payload.chat_history)) {
      chatHistoryPatches.push(payload.chat_history);
    }
  });

  assert(await page.locator(".conversation-empty-onboarding").count() === 1, "Agent empty onboarding card is missing.");
  const cleanStartAudit = await page.evaluate(() => ({
    userMessages: document.querySelectorAll(".message.user").length,
    agentMessages: document.querySelectorAll(".message.agent").length,
    results: document.querySelectorAll(".results-history-open, .inline-result-figures img, .inline-result-tables button").length,
    planCards: document.querySelectorAll(".plan-history-open, .plan-markdown-card").length,
    sourceCards: document.querySelectorAll(".source-card").length,
  }));
  assert(
    cleanStartAudit.userMessages === 0 &&
      cleanStartAudit.agentMessages === 0 &&
      cleanStartAudit.results === 0 &&
      cleanStartAudit.planCards === 0 &&
      cleanStartAudit.sourceCards === 0,
    `Clear UI did not start from an empty client state: ${JSON.stringify(cleanStartAudit)}`
  );
  assert((await text(page, ".plan-drawer .drawer-head")).includes("attach data"), "No-data plan heading is not explanatory.");
  assert(await page.locator(".run-button").count() === 0, "Deprecated top Run button should not render without data.");
  assert(await page.locator(".hero-actions button").count() === 0, "Deprecated top action buttons should not render without data.");

  await page.locator('button[aria-label="Select LLM"]').click();
  await page.waitForSelector(".llm-menu");
  assert((await text(page, ".llm-menu")).includes("gpt-"), "LLM selector did not show GPT model options.");
  assert((await text(page, ".llm-menu")).includes("key needed"), "LLM selector should mark OpenAI as needing a key before setup.");
  await page.getByRole("menuitem", {name: /^Manage keys/}).click();
  await page.waitForSelector(".llm-modal");
  assert(await text(page, "#llm-title") === "Manage API keys", "LLM key manager did not open from the composer selector.");
  await page.getByRole("combobox", { name: "API provider" }).selectOption("openai");
  await page.locator('input[aria-label="LLM API token"]').fill("sk-smoke-openai-secret");
  await page.locator(".llm-modal .modal-primary", { hasText: "Save key" }).click();
  // The first saved key may initialize the Python analysis runtime and font cache.
  await page.waitForSelector(".llm-modal", { state: "detached", timeout: 45000 });
  await page.locator('button[aria-label="Select LLM"]').click();
  await page.waitForSelector(".llm-menu");
  const llmMenuAfterSave = await text(page, ".llm-menu");
  assert(llmMenuAfterSave.includes("key ready"), "LLM selector did not show the saved key state after saving a key.");
  assert(!llmMenuAfterSave.includes("sk-smoke-openai-secret"), "LLM selector leaked the saved API token.");
  await page.getByRole("menuitem", {name: /^Manage keys/}).click();
  await page.waitForSelector(".llm-modal");
  assert((await text(page, ".llm-key-list")).includes("OpenAI"), "LLM key manager did not list the saved OpenAI key.");
  assert(!(await text(page, ".llm-key-list")).includes("sk-smoke-openai-secret"), "LLM key manager leaked the saved API token.");
  await page.locator(".llm-key-list button", { hasText: "Delete" }).click();
  await page.waitForFunction(() => !document.querySelector(".llm-key-list")?.textContent?.includes("OpenAI"), null, { timeout: 8000 });
  await page.locator(".llm-modal .modal-secondary", { hasText: "Cancel" }).click();
  await page.waitForSelector(".llm-modal", { state: "detached", timeout: 8000 });
  await page.locator('button[aria-label="Select LLM"]').click();
  await page.waitForSelector(".llm-menu");
  assert((await text(page, ".llm-menu")).includes("key needed"), "LLM selector did not return to key-needed state after deleting the key.");
  await page.locator('button[aria-label="Select LLM"]').click();

  await page.locator(".new-chat-button").click();
  await page.locator(".new-chat-modal .modal-secondary", { hasText: "Later" }).click();
  await page.waitForSelector(".conversation-row");
  assert(await page.locator(".conversation-row .conversation-actions button").count() === 2, "Conversation row should expose separate dataset/delete actions.");

  const noDataPrompts = [
    "What can this agent do?",
    "How should I start without a dataset?",
    "What are Results for?",
    "What does Run next step do?",
    "How do I attach a source later?",
    "What happens if I add two source folders?",
    "What should I inspect after a run?",
  ];
  for (const [index, prompt] of noDataPrompts.entries()) {
    await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill(prompt);
    await page.locator('button[aria-label="Send message"]').click();
    await page.waitForFunction(
      (expected) =>
        document.querySelectorAll(".message.user").length >= expected &&
        document.querySelectorAll(".message.agent").length >= expected,
      index + 1,
      { timeout: 15000 }
    );
    await page.waitForFunction(
      () => !document.querySelector(".pending-message, .send-button.stop-button"),
      null,
      { timeout: 15000 }
    );
  }
  await page.waitForTimeout(300);
  assert(chatHistoryPatches.length >= noDataPrompts.length, "Agent did not sync visible chat history before sending messages.");
  for (let index = 0; index < noDataPrompts.length; index += 1) {
    const syncedHistory = chatHistoryPatches[index] || [];
    assert(
      syncedHistory.length === index * 2,
      `Chat history sync before prompt ${index + 1} should contain prior turns only, got ${syncedHistory.length}.`
    );
    assert(
      !syncedHistory.some((entry) => entry.role === "user" && entry.content === noDataPrompts[index]),
      "Chat history sync should not duplicate the current user prompt before /message appends it."
    );
  }
  await page.waitForTimeout(900);
  const chatScrollAfterReplies = await page.evaluate(() => {
    const scroller = document.querySelector(".conversation-scroll");
    if (!scroller) return { max: 0, distanceFromBottom: 9999 };
    return {
      max: scroller.scrollHeight - scroller.clientHeight,
      distanceFromBottom: scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight,
    };
  });
  assert(chatScrollAfterReplies.max > 0, "Long no-data chat did not become scrollable.");
  assert(chatScrollAfterReplies.distanceFromBottom < 8, "No-data chat did not auto-scroll to the latest reply.");
  await page.locator(".conversation-scroll").evaluate((scroller) => {
    scroller.scrollTop = 0;
    scroller.dispatchEvent(new Event("scroll", { bubbles: true }));
  });
  await page.waitForTimeout(250);
  assert(await page.locator(".jump-to-bottom").isVisible(), "Jump-to-bottom button did not appear after scrolling up.");
  const jumpBox = await page.locator(".jump-to-bottom").boundingBox();
  const paneBox = await page.locator(".conversation-pane").boundingBox();
  assert(Boolean(jumpBox && paneBox && Math.abs((jumpBox.x + jumpBox.width / 2) - (paneBox.x + paneBox.width / 2)) < 24), "Jump-to-bottom button is not centered over the conversation pane.");
  await page.locator(".jump-to-bottom").click();
  await page.waitForFunction(() => {
    const scroller = document.querySelector(".conversation-scroll");
    if (!scroller) return false;
    return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 8;
  }, null, { timeout: 3000 });
  const chatScrollAfterJump = await page.evaluate(() => {
    const scroller = document.querySelector(".conversation-scroll");
    if (!scroller) return { distanceFromBottom: 9999 };
    return { distanceFromBottom: scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight };
  });
  assert(chatScrollAfterJump.distanceFromBottom < 8, "Jump-to-bottom button did not return to the latest message.");

  const patchCountBeforeEdit = chatHistoryPatches.length;
  await page.locator(".message.user .edit-trigger").first().click();
  await page.locator(".message.user textarea").fill("What can this agent do after editing the first question?");
  await page.locator(".message.user button", { hasText: "Save" }).click();
  await page.waitForFunction(
    () => document.querySelectorAll(".message.user").length === 1 && document.querySelectorAll(".message.agent").length === 1,
    null,
    { timeout: 15000 }
  );
  await page.waitForTimeout(300);
  const editHistory = chatHistoryPatches[patchCountBeforeEdit] || [];
  assert(editHistory.length === 0, "Editing the first prompt should sync no prior history before re-answering.");
  assert(
    !(editHistory[editHistory.length - 1]?.content || "").includes("after editing"),
    "Edited prompt should not be duplicated in the pre-send history sync."
  );

  await page.locator(".conversation-row").hover();
  await page.locator('.conversation-row .conversation-actions button[aria-label^="Delete"]').click();
  await page.waitForTimeout(200);
  assert(await page.locator(".conversation-row").count() === 0, "Conversation delete action did not remove the chat.");
  const openSourceArrow = await page.evaluate(() => {
    const icon = document.querySelector(".rail-source-drawer .drawer-toggle-icon svg");
    return icon ? getComputedStyle(icon).transform : "";
  });
  await page.locator(".rail-source-drawer .drawer-head").click();
  await page.waitForTimeout(240);
  const closedSourceArrow = await page.evaluate(() => {
    const head = document.querySelector(".rail-source-drawer .drawer-head");
    const icon = document.querySelector(".rail-source-drawer .drawer-toggle-icon svg");
    return {
      expanded: head?.getAttribute("aria-expanded"),
      transform: icon ? getComputedStyle(icon).transform : "",
    };
  });
  const sourceArrowOpenPointsDown = openSourceArrow === "none" || openSourceArrow.startsWith("matrix(1, 0, 0, 1");
  const sourceArrowClosedPointsUp = closedSourceArrow.transform.includes("-1");
  assert(sourceArrowOpenPointsDown, "Bottom-anchored source drawer should collapse downwards.");
  assert(closedSourceArrow.expanded === "false", "Source drawer did not collapse.");
  assert(sourceArrowClosedPointsUp, "Bottom-anchored source drawer should expand upwards.");
  await page.locator(".rail-source-drawer .drawer-head").click();
  await page.waitForTimeout(240);

  await page.locator('input[aria-label="Add data source path"]').fill("/tmp/liquid-agent-smoke-missing-folder");
  await page.locator('button[aria-label="Add pasted source path"]').click();
  await page.waitForSelector(".source-error", { timeout: 8000 });
  assert(await page.locator(".source-error").count() === 1, "Invalid source path error should render once inside Sources.");
  assert(await page.locator(".notice").count() === 0, "Invalid source path error should not render in the main conversation.");
  assert((await text(page, ".source-error")).includes("does not exist"), "Invalid source path error text is not explanatory.");
  await page.waitForTimeout(10600);
  assert(await page.locator(".source-error").count() === 0, "Invalid source path source error did not auto-dismiss.");

  await page.locator('input[aria-label="Add data source path"]').fill(datasetDir);
  assert(!(await page.locator('button[aria-label="Add pasted source path"]').isDisabled()), "Add source button stayed disabled after entering a path.");
  await page.locator('button[aria-label="Add pasted source path"]').click();
  await page.waitForFunction(
    () => document.querySelector(".source-drawer .source-status")?.textContent?.trim() === "1 source · single",
    null,
    { timeout: 12000 }
  );

  assert(await text(page, ".source-drawer .source-status") === "1 source · single", "Source drawer did not show single-source status.");
  assert(await page.locator(".run-button").count() === 0, "Deprecated top Run button should not render after source scan.");
  assert(await page.locator(".hero-actions button").count() === 0, "Deprecated top action buttons should not render after source scan.");
  await page.getByRole("heading", { name: "Source scanned", exact: true }).waitFor();
  assert(await page.locator(".plan-history-open").count() === 0, "Attaching data must not create a plan before the user's request.");
  assert(await page.locator(".results-history-open").count() === 0, "A fresh source scan must not fabricate analysis results.");
  const defaultPanelLayout = await page.evaluate(() => ({
    resultsTop: document.querySelector(".result-drawer")?.getBoundingClientRect().top || 0,
    planTop: document.querySelector(".plan-drawer")?.getBoundingClientRect().top || 0,
  }));
  assert(defaultPanelLayout.resultsTop < defaultPanelLayout.planTop, "Results should sit above Plan in the right panel.");
  await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill("/");
  await page.waitForSelector(".slash-menu", { timeout: 8000 });
  assert(await page.locator(".slash-menu button", { hasText: "/plan" }).count() === 1, "Slash command menu should offer /plan.");
  const planUpdatedCountBefore = await page.locator(".message.agent h3", { hasText: "Plan updated" }).count();
  await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill("/plan");
  await page.locator('button[aria-label="Send message"]').click();
  await page.waitForFunction(
    (previousCount) =>
      Array.from(document.querySelectorAll(".message.agent h3")).filter((node) =>
        node.textContent?.includes("Plan updated")
      ).length > previousCount,
    planUpdatedCountBefore,
    { timeout: 15000 }
  );
  await page.waitForFunction(() => document.querySelector(".plan-drawer")?.classList.contains("expanded"), null, { timeout: 5000 });
  assert(await page.locator(".result-drawer.collapsed").count() === 1, "/plan should auto-expand Plan and collapse Results.");
  await page.waitForFunction(() => {
    const pane = document.querySelector(".results-pane")?.getBoundingClientRect();
    const results = document.querySelector(".result-drawer")?.getBoundingClientRect();
    const plan = document.querySelector(".plan-drawer")?.getBoundingClientRect();
    return Boolean(pane && results && plan && plan.height > pane.height * 0.78 && results.height <= 72);
  }, null, { timeout: 5000 });
  const planPanelLayout = await page.evaluate(() => {
    const pane = document.querySelector(".results-pane")?.getBoundingClientRect();
    const results = document.querySelector(".result-drawer")?.getBoundingClientRect();
    const plan = document.querySelector(".plan-drawer")?.getBoundingClientRect();
    return {
      paneHeight: pane?.height || 0,
      resultsHeight: results?.height || 0,
      planHeight: plan?.height || 0,
      resultsTop: results?.top || 0,
      planTop: plan?.top || 0,
    };
  });
  assert(planPanelLayout.planHeight > planPanelLayout.paneHeight * 0.78, "Opening Plan should expand it to almost the full right panel.");
  assert(planPanelLayout.resultsHeight <= 72, "Collapsed Results should stay compact at the top.");
  assert(planPanelLayout.resultsTop < planPanelLayout.planTop, "Collapsed Results should remain above expanded Plan.");
  assert(await page.locator(".plan-history-open").count() === 1, "/plan should keep a single compact plan tag populated.");
  assert((await text(page, ".plan-markdown-card")).includes("Analysis plan"), "/plan should render the plan markdown.");
  assert(await page.locator(".plan-markdown-card").count() === 1, "Plan panel should render the plan as a Markdown card.");
  assert(await page.locator(".mini-task-list button").count() === 0, "Plan panel should not render old per-task tags.");
  assert(await page.locator(".workflow-step-list .workflow-step-button").count() === 0, "Plan panel should not render old workflow step tags.");
  assert(!(await text(page, ".plan-history-open")).includes("Next:"), "Plan tag should not duplicate the next-step text.");
  const planCardText = await text(page, ".plan-markdown-card");
  const structuredPlanStepCount = await page.locator(".plan-markdown-card .analysis-plan-steps article").count();
  const structuredPlanNumbers = await page.locator(".plan-markdown-card .analysis-plan-steps article > b").allTextContents();
  const planOrderedListCount = await page.locator(".plan-markdown-card ol").count();
  const planOrderedStepCount = await page.locator(".plan-markdown-card ol li").count();
  assert(
    structuredPlanStepCount >= 1 || planOrderedStepCount >= 1,
    "Plan card did not include structured step content."
  );
  if (structuredPlanStepCount >= 1) {
    const expectedNumbers = structuredPlanNumbers.map((_, index) => String(index + 1));
    assert(
      structuredPlanNumbers.join(",") === expectedNumbers.join(","),
      `Structured plan steps should be sequential, got ${structuredPlanNumbers.join(",")}.`
    );
  } else {
    assert(planOrderedListCount === 1, `Plan markdown should render one continuous ordered list, got ${planOrderedListCount}.`);
  }
  assert(planCardText.includes("Runs the recommended step"), "Plan markdown card should include the single Run next step action row.");
  await page.locator(".result-drawer .drawer-head").click();
  await page.waitForFunction(() => document.querySelector(".result-drawer")?.classList.contains("expanded"), null, { timeout: 5000 });
  await page.waitForFunction(() => {
    const pane = document.querySelector(".results-pane")?.getBoundingClientRect();
    const results = document.querySelector(".result-drawer")?.getBoundingClientRect();
    const plan = document.querySelector(".plan-drawer")?.getBoundingClientRect();
    return Boolean(pane && results && plan && results.height > pane.height * 0.78 && plan.height <= 72);
  }, null, { timeout: 5000 });
  const restoredResultsLayout = await page.evaluate(() => {
    const pane = document.querySelector(".results-pane")?.getBoundingClientRect();
    const results = document.querySelector(".result-drawer")?.getBoundingClientRect();
    const plan = document.querySelector(".plan-drawer")?.getBoundingClientRect();
    return { paneHeight: pane?.height || 0, resultsHeight: results?.height || 0, planHeight: plan?.height || 0 };
  });
  assert(restoredResultsLayout.resultsHeight > restoredResultsLayout.paneHeight * 0.78, "Reopening Results should restore it as the dominant right panel.");
  assert(restoredResultsLayout.planHeight <= 72, "Reopening Results should collapse Plan again.");
  await page.locator(".left-resizer").hover();
  const leftResizerBox = await page.locator(".left-resizer").boundingBox();
  if (leftResizerBox) {
    await page.mouse.move(leftResizerBox.x + leftResizerBox.width / 2, leftResizerBox.y + 80);
    await page.mouse.down();
    await page.mouse.move(220, leftResizerBox.y + 80, { steps: 6 });
    await page.mouse.up();
    await page.waitForTimeout(250);
  }
  const pathOverflowAudit = await page.evaluate(() => {
    const selectors = [
      { selector: ".source-card p.scrollable-path", mustScroll: true, required: true },
      { selector: ".hero-bar p.scrollable-path", mustScroll: true, required: true },
      { selector: ".workspace-title small.scrollable-path", mustScroll: true, required: false },
    ];
    const items = selectors.map(({ selector, mustScroll, required }) => {
      const node = document.querySelector(selector);
      const parent = node?.parentElement;
      const rect = node?.getBoundingClientRect();
      const parentRect = parent?.getBoundingClientRect();
      const style = node ? getComputedStyle(node) : null;
      return {
        selector,
        mustScroll,
        required,
        present: Boolean(node),
        scrollable: Boolean(node && node.scrollWidth > node.clientWidth + 1),
        clientWidth: node?.clientWidth || 0,
        scrollWidth: node?.scrollWidth || 0,
        clippedInsideParent: Boolean(rect && parentRect && rect.right <= parentRect.right + 1),
        overflowX: style?.overflowX || "",
        whiteSpace: style?.whiteSpace || "",
      };
    });
    return {
      items,
      documentOverflows: document.documentElement.scrollWidth > window.innerWidth + 2 || document.body.scrollWidth > window.innerWidth + 2,
    };
  });
  assert(!pathOverflowAudit.documentOverflows, "Long source paths caused whole-page horizontal overflow.");
  for (const item of pathOverflowAudit.items) {
    if (!item.present && !item.required) continue;
    assert(item.present, `${item.selector} is missing from the narrowed layout.`);
    assert(item.clippedInsideParent, `${item.selector} overflows its parent after narrowing the workspace panel.`);
    assert(item.overflowX === "auto" && item.whiteSpace === "nowrap", `${item.selector} is not configured as a horizontal scroll path.`);
    if (item.mustScroll) {
      assert(item.scrollable, `${item.selector} did not become internally scrollable after narrowing. client=${item.clientWidth} scroll=${item.scrollWidth}`);
    }
  }

  const firstDatasetName = datasetDir.split(/[\\/]/).pop() || "liquid-agent-smoke";
  await page.locator(".new-chat-button").click();
  await page.waitForSelector(".new-chat-modal", { timeout: 8000 });
  await page.locator(".new-chat-modal .modal-secondary", { hasText: "Later" }).click();
  await page.waitForFunction(() => document.querySelector(".source-drawer .source-status")?.textContent?.trim() === "No sources", null, { timeout: 12000 });
  await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill("I have no data drive right now. What can I do first?");
  await page.locator('button[aria-label="Send message"]').click();
  await page.waitForFunction(() => document.querySelectorAll(".message.agent").length >= 1, null, { timeout: 15000 });
  await page.waitForFunction(
    () => !document.querySelector(".pending-message, .send-button.stop-button"),
    null,
    { timeout: 15000 }
  );
  const unboundChatAudit = await page.evaluate((datasetName) => {
    const sourceStatus = document.querySelector(".source-drawer .source-status")?.textContent?.trim() || "";
    const latestAgent =
      Array.from(document.querySelectorAll(".message.agent"))
        .map((node) => node.textContent?.replace(/\s+/g, " ").trim() || "")
        .pop() || "";
    return { latestAgent, sourceStatus, mentionsPreviousDataset: latestAgent.includes(datasetName) };
  }, firstDatasetName);
  assert(unboundChatAudit.sourceStatus === "No sources", "New chat -> Later should clear the previously attached source.");
  assert(!unboundChatAudit.mentionsPreviousDataset, "Plain chat reply leaked the previously attached dataset context.");
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => document.querySelector(".source-drawer .source-status")?.textContent?.trim() === "No sources", null, { timeout: 12000 });
  assert((await text(page, ".plan-drawer .drawer-head")).includes("attach data"), "Reloading a plain chat should not restore the previous source plan.");

  await page.locator('input[aria-label="Add data source path"]').fill(datasetDir);
  await page.locator('button[aria-label="Add pasted source path"]').click();
  await page.waitForFunction(() => document.querySelector(".source-drawer .source-status")?.textContent?.trim() === "1 source · single", null, { timeout: 12000 });
  assert(await text(page, ".source-drawer .source-status") === "1 source · single", "Re-attaching the source after a plain chat did not restore source mode.");
  const reattachedPlanCountBefore = await page.locator(".message.agent h3", { hasText: "Plan updated" }).count();
  await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill("/plan");
  await page.waitForFunction(() => {
    const textarea = document.querySelector('textarea[aria-label="Message LiquidBiopsy"]');
    const button = document.querySelector('button[aria-label="Send message"]');
    return Boolean(textarea && textarea.value.trim() === "/plan" && button && !button.disabled);
  }, null, { timeout: 15000 });
  await page.locator('button[aria-label="Send message"]').click();
  await page.waitForFunction(() => {
    const button = document.querySelector(".plan-run-row button");
    return Boolean(button && !button.disabled);
  }, null, { timeout: 30000 });
  await page.waitForFunction(
    (previousCount) =>
      Array.from(document.querySelectorAll(".message.agent h3")).filter((node) =>
        node.textContent?.includes("Plan updated")
      ).length > previousCount,
    reattachedPlanCountBefore,
    { timeout: 15000 }
  );

  await page.locator(".plan-run-row button").click();
  await page.waitForFunction(() => Array.from(document.querySelectorAll(".message.agent h3")).some((node) => node.textContent?.includes("Run summary")), null, { timeout: 120000 });
  await page.waitForFunction(
    () => {
      const visibleFigures = Array.from(document.querySelectorAll(".inline-result-figures img, .preview-card > img, .preview-card .markdown-body img"))
        .map((node) => [node.getAttribute("alt") || "", node.getAttribute("src") || ""].join(" "))
        .join(" ");
      const reportPreview = document.querySelector(".preview-card .markdown-body")?.textContent || "";
      const markdownTables = document.querySelectorAll(".preview-card .markdown-body table").length;
      const hasResultsHistory = document.querySelectorAll(".results-history-open").length > 0;
      const hasInlineTables = document.querySelectorAll(".artifact-table-preview").length > 0;
      return (
        hasResultsHistory &&
        reportPreview.replace(/\s+/g, " ").trim().length > 20 &&
        (visibleFigures.length > 0 || hasInlineTables || markdownTables > 0)
      );
    },
    null,
    { timeout: 90000 }
  );
  const autopilotAudit = await page.evaluate(() => {
    const text = (selector) => Array.from(document.querySelectorAll(selector))
      .map((node) => node.textContent?.replace(/\s+/g, " ").trim() || "");
    const artifacts = Array.from(document.querySelectorAll(".inline-result-figures img, .preview-card > img, .preview-card .markdown-body img"))
      .map((node) => [
        node.getAttribute("alt") || "",
        node.getAttribute("src") || "",
      ].join(" "));
    const messages = text(".message.agent");
    const failedTraceItems = Array.from(document.querySelectorAll(".trace-item.task_failed"))
      .map((node) => node.textContent?.replace(/\s+/g, " ").trim() || "");
    return {
      artifacts,
      messages,
      executionBrief: text(".summary-message").join(" "),
      failedTraceItems,
      inlineTables: text(".artifact-table-preview"),
      markdownTables: document.querySelectorAll(".preview-card .markdown-body table").length,
      markdownImages: document.querySelectorAll(".preview-card .markdown-body img").length,
      reasoningBriefCount: document.querySelectorAll(".reasoning-brief").length,
      traceCardCount: document.querySelectorAll(".trace-card").length,
      traceOpen: Boolean(document.querySelector(".trace-card")?.hasAttribute("open")),
      workflowProgress: text(".workflow-progress-step"),
      notices: text(".notice"),
      reportPreview: text(".preview-card .markdown-body").join(" "),
    };
  });
  assert(!autopilotAudit.messages.some((body) => body.includes("Task execution brief")), "Completed run should not leave the transient execution brief in the chat.");
  assert(!autopilotAudit.executionBrief, "Completed run should remove the transient execution brief card.");
  assert(autopilotAudit.reasoningBriefCount === 0, "Completed run should remove the live reasoning card.");
  assert(autopilotAudit.traceCardCount === 0, "Completed run should not retain Recent Working Notes.");
  assert(await page.locator(".results-history-open").count() >= 1, "Run next step did not create a Results history entry for the integrated report.");
  assert(autopilotAudit.reportPreview.length > 20, "Run next step did not expose the integrated markdown report in Results.");
  assert(
    autopilotAudit.artifacts.length > 0 || autopilotAudit.inlineTables.length > 0 || autopilotAudit.markdownTables > 0,
    "Run next step did not expose cfDNA analysis outputs in Results."
  );
  assert(!autopilotAudit.artifacts.some((row) => row.includes("Table ·")), "Delimited result tables should render inline, not as large Results tags.");
  assert(autopilotAudit.workflowProgress.length === 0, "Completed run should not retain transient workflow progress cards.");
  const longRunScrollAudit = await page.evaluate(() => {
    const scroller = document.querySelector(".conversation-scroll");
    const trace = document.querySelector(".trace-card");
    if (!scroller) {
      return { hasScroller: false, hasTrace: Boolean(trace), topReachable: false, bottomReachable: false };
    }
    scroller.scrollTop = 0;
    const topReachable = scroller.scrollTop < 4;
    scroller.scrollTop = scroller.scrollHeight;
    const bottomDistance = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight;
    return {
      hasScroller: true,
      hasTrace: Boolean(trace),
      topReachable,
      bottomReachable: bottomDistance < 8,
      scrollHeight: scroller.scrollHeight,
      clientHeight: scroller.clientHeight,
    };
  });
  assert(
    longRunScrollAudit.hasScroller &&
      !longRunScrollAudit.hasTrace &&
      longRunScrollAudit.topReachable &&
      longRunScrollAudit.bottomReachable,
    `Completed run should keep the conversation stable without retaining Recent Working Notes: ${JSON.stringify(longRunScrollAudit)}`
  );
  assert(autopilotAudit.failedTraceItems.length === 0, `Run next step produced failed trace items: ${autopilotAudit.failedTraceItems.join(" | ")}`);
	  assert(
	    !autopilotAudit.artifacts.some((row) =>
	      row.includes("publication_site") ||
      row.includes("landing_pages") ||
      row.includes("source_site") ||
      row.includes("publication_pages") ||
      row.includes("webpages") ||
      row.includes("supplementary") ||
      row.includes("pubmed_cache") ||
      row.includes("article_archive") ||
      row.includes("site/index.html")
    ),
    "Run next step Results leaked external HTML artifacts."
	  );
	  assert(autopilotAudit.notices.length === 0, `Run next step left unexpected notices visible: ${autopilotAudit.notices.join(" | ")}`);
	  await page.waitForFunction(
	    () => {
	      const preview = document.querySelector(".preview-card .markdown-body");
	      if (!preview) return false;
	      const previewText = preview.textContent || "";
	      return previewText.replace(/\s+/g, " ").trim().length > 20;
	    },
	    null,
	    { timeout: 45000 }
	  );
  const reportPreviewAudit = await page.evaluate(() => ({
    markdownBlocks: document.querySelectorAll(".preview-card .markdown-body").length,
    rawTextBlocks: document.querySelectorAll(".preview-card > div > pre").length,
    headings: Array.from(document.querySelectorAll(".preview-card .markdown-body h2, .preview-card .markdown-body h3, .preview-card .markdown-body h4"))
      .map((node) => node.textContent?.trim() || "")
      .filter(Boolean),
  }));
  assert(reportPreviewAudit.markdownBlocks >= 1, "Autopilot report should render through MarkdownText in Results preview.");
  assert(reportPreviewAudit.rawTextBlocks === 0, "Autopilot report should not render as raw preformatted text.");
  assert(reportPreviewAudit.headings.length >= 1, "Autopilot report Markdown preview should expose section headings.");

  const methodMessageCountBefore = await page.locator(".message.agent h3", { hasText: "Method advice" }).count();
  await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill("/methods");
  await page.locator('button[aria-label="Send message"]').click();
  await page.waitForFunction(
    (previousCount) =>
      Array.from(document.querySelectorAll(".message.agent h3")).filter((node) =>
        node.textContent?.includes("Method advice")
      ).length > previousCount,
    methodMessageCountBefore,
    { timeout: 30000 }
  );
  const methodAdviceMessage = await page.evaluate(() =>
    Array.from(document.querySelectorAll(".message.agent")).some((node) => {
      const body = node.textContent || "";
      return body.includes("method-advice report") || body.includes("Top matched methods");
    })
  );
  assert(methodAdviceMessage, "Method advice did not produce a useful chat summary.");
  assert(
    (await page.locator(".results-history-open").count()) >= 1 ||
      (await page.locator(".inline-result-figures img, .inline-result-tables button").count()) >= 1,
    "Method advice should leave refreshed results visible."
  );
  assert(
    !(await page.evaluate(() =>
      Array.from(document.querySelectorAll(".inline-result-tables button, .inline-result-figures img")).some((node) =>
        (node.textContent || node.getAttribute("alt") || "").includes("liquid_biopsy_method_advice")
      )
    )),
    "Method advice should not appear as a second user-facing report when an integrated report exists."
  );
  const resultPreviewAudit = await page.evaluate(() => {
    const visualCards = Array.from(document.querySelectorAll(".image-grid img"))
      .map((node) => `${node.getAttribute("alt") || ""} ${node.getAttribute("src") || ""}`.replace(/\s+/g, " ").trim());
    const heatmapCards = visualCards.filter((label) => label.includes("cfdna_smoke_heatmap.png"));
    const artifactRows = Array.from(document.querySelectorAll(".inline-result-tables button, .inline-result-figures img, .preview-card > img"))
      .map((node) => [
        node.textContent?.replace(/\s+/g, " ").trim() || "",
        node.getAttribute("alt") || "",
        node.getAttribute("src") || "",
      ].join(" "));
    const heatmapRows = artifactRows.filter((label) => label.includes("cfdna_smoke_heatmap.png"));
    return { artifactRows, heatmapCards, heatmapRows, visualCards };
  });
  if (resultPreviewAudit.heatmapCards.length > 0) {
    assert(resultPreviewAudit.heatmapCards.length === 1, "Results visual preview should show only the newest duplicate-named figure.");
    assert(resultPreviewAudit.heatmapCards[0].includes("run_new"), "Newest duplicate-named figure should be promoted in the visual preview.");
  }
  if (resultPreviewAudit.heatmapRows.length > 0) {
    assert(resultPreviewAudit.heatmapRows.length === 1, "Results artifact list should show one user-facing entry for duplicate-named figures.");
    assert(resultPreviewAudit.heatmapRows[0].includes("run_new"), "Newest duplicate-named artifact should appear first with run context.");
    assert(!resultPreviewAudit.heatmapRows.some((row) => row.includes("run_old")), "Older duplicate-named artifact should stay hidden from the user-facing list.");
  }
  assert(
    !resultPreviewAudit.artifactRows.some((row) =>
      row.includes("publication_site") ||
      row.includes("source_site") ||
      row.includes("publication_pages") ||
      row.includes("webpages") ||
      row.includes("supplementary") ||
      row.includes("pubmed_cache") ||
      row.includes("article_archive") ||
      row.includes("index.html") ||
      row.includes("study_home.html") ||
      row.includes("pubmed_record.html") ||
      row.includes("ncbi_project.html") ||
      row.includes("supplement_table.html") ||
      row.includes("cfdna_article_interactive.html") ||
      row.includes("projection_interactive.html") ||
      row.includes("plot_interactive.html")
    ),
    "Results artifact list should hide external site and publication HTML."
  );
  assert(!resultPreviewAudit.artifactRows.some((row) => row.includes("publication_interactive.html")), "Results artifact list should hide external-looking interactive HTML.");
  assert(!resultPreviewAudit.artifactRows.some((row) => row.includes(".html") || row.includes(".htm")), "Results artifact list should hide all HTML artifacts.");
  assert(!resultPreviewAudit.visualCards.some((row) => row.includes(".html") || row.includes(".htm")), "Results visual preview should not promote HTML artifacts.");
  await page.waitForFunction(
    () => {
      const markdown = document.querySelector(".preview-card .markdown-body");
      const inlineHeaders = document.querySelectorAll(".artifact-table-preview th").length;
      const markdownText = markdown?.textContent?.replace(/\s+/g, " ").trim() || "";
      return markdownText.length > 20 || inlineHeaders > 0;
    },
    null,
    { timeout: 12000 }
  );
  const tableEntryCount = await page.locator(".inline-result-tables button").count();
  if (tableEntryCount > 0) {
    await page.locator(".inline-result-tables button").first().click();
    await page.waitForFunction(() => {
      const tables = Array.from(document.querySelectorAll(".artifact-table-wrap"));
      const tableHeaders = Array.from(document.querySelectorAll(".artifact-table-preview th"));
      const signature = tables.map((node) => node.textContent?.replace(/\s+/g, " ").trim() || "").join("|");
      const state = window.__liquidAgentSmokeStableInlineTables || { signature: "", since: 0 };
      const now = Date.now();
      if (state.signature !== signature) {
        window.__liquidAgentSmokeStableInlineTables = { signature, since: now };
        return false;
      }
      return tables.length > 0 && tableHeaders.length > 0 && now - state.since > 600;
    }, null, { timeout: 12000 });
  }
  const tablePreviewAudit = await page.evaluate(() => {
    const markdownBody = document.querySelector(".preview-card .markdown-body");
    const headers = Array.from(document.querySelectorAll(".artifact-table-preview th, .preview-card .markdown-body th"))
      .map((node) => node.textContent?.trim() || "");
    const cells = Array.from(document.querySelectorAll(".artifact-table-preview td, .preview-card .markdown-body td"))
      .map((node) => node.textContent?.trim() || "");
    const tableRows = Array.from(document.querySelectorAll(".inline-result-tables button"))
      .map((node) => node.textContent?.replace(/\s+/g, " ").trim() || "")
      .filter((label) => label.includes("Table ·") || /\.(csv|tsv)\b/i.test(label));
    return {
      headers,
      cells,
      markdownTables: document.querySelectorAll(".preview-card .markdown-body table").length,
      rawTextPreviewCount: document.querySelectorAll(".preview-card pre").length,
      headings: Array.from(document.querySelectorAll(".preview-card .markdown-body h2, .preview-card .markdown-body h3, .preview-card .markdown-body h4"))
        .map((node) => node.textContent?.trim() || "")
        .slice(0, 12),
      previewText: (markdownBody?.textContent || "").replace(/\s+/g, " ").trim().slice(0, 1200),
      previewHtml: (markdownBody?.innerHTML || "").replace(/\s+/g, " ").trim().slice(0, 1200),
      tableRows,
    };
  });
  assert(tablePreviewAudit.headers.length >= 2, `Results report table did not render headers: ${JSON.stringify(tablePreviewAudit)}`);
  assert(tablePreviewAudit.cells.length >= 1, `Results report table did not render cells: ${JSON.stringify(tablePreviewAudit)}`);
  assert(
    tablePreviewAudit.tableRows.length >= 1 || tablePreviewAudit.markdownTables >= 1,
    "CSV/TSV results should be visible either as markdown report tables or selectable table previews."
  );
  assert(tablePreviewAudit.rawTextPreviewCount === 0, "CSV/TSV result table should render as a table, not raw text.");
  await page.waitForFunction(
    () => {
      const askButton = Array.from(document.querySelectorAll(".artifact-feedback-actions button"))
        .find((node) => node.textContent?.includes("Ask"));
      return askButton instanceof HTMLButtonElement && !askButton.disabled && !document.querySelector(".pending-message, .send-button.stop-button");
    },
    null,
    { timeout: 15000 }
  );

  const agentMessageCountBeforeArtifactAsk = await page.locator(".message.agent").count();
  const artifactAskResponsePromise = page.waitForResponse(
    (response) => response.ok() && response.request().method() === "POST" && response.url().includes("/message"),
    { timeout: 15000 }
  );
  await page.locator(".artifact-feedback-actions button", { hasText: "Ask" }).click();
  const artifactAskResponse = await artifactAskResponsePromise;
  let artifactAskPayload = await artifactAskResponse.json();
  // Message submission acknowledges a job; interpretation arrives asynchronously.
  if (artifactAskPayload.job_id) {
    const jobId = artifactAskPayload.job_id;
    const deadline = Date.now() + 30000;
    let job;
    // Poll in Node: this Playwright version treats an async page predicate's
    // Promise as truthy before the fetched job has actually completed.
    do {
      job = await (await page.request.get(`${baseUrl}/api/jobs/${jobId}`)).json();
      if (["completed", "failed", "cancelled"].includes(job.status)) break;
      await new Promise((resolveDelay) => setTimeout(resolveDelay, 150));
    } while (Date.now() < deadline);
    assert(job.status === "completed", `Result Ask job failed: ${job.error || job.status}`);
    artifactAskPayload = job.result || {};
  }
  const artifactAskReply = String(artifactAskPayload.reply || "");
  const artifactAskBackendAware = artifactAskReply.includes("Selected result") || artifactAskReply.includes("Integrated analysis report");
  assert(
    artifactAskBackendAware,
    `Result Ask backend response was not artifact-aware: ${artifactAskReply}`
  );
  if (artifactAskBackendAware) {
    await page.waitForFunction(
      () =>
        Array.from(document.querySelectorAll(".message.agent")).some((node) => {
          const body = node.textContent || "";
          return body.includes("Selected result") || body.includes("Integrated analysis report");
        }),
      null,
      { timeout: 15000 }
    );
  }
  const artifactAskAudit = await page.evaluate((previousCount) => {
    const latestUser =
      Array.from(document.querySelectorAll(".message.user"))
        .map((node) => node.textContent?.replace(/\s+/g, " ").trim() || "")
        .pop() || "";
    const agentMessages = Array.from(document.querySelectorAll(".message.agent"))
      .map((node) => node.textContent?.replace(/\s+/g, " ").trim() || "");
    const newAgents = agentMessages.slice(previousCount);
    return { latestUser, latestAgent: agentMessages.at(-1) || "", agentMessages, newAgents };
  }, agentMessageCountBeforeArtifactAsk);
  assert(
    artifactAskAudit.latestUser.includes("Review result:") && artifactAskAudit.latestUser.length < 180,
    `Result Ask should show a short user-facing prompt. Latest user bubble: ${artifactAskAudit.latestUser}`
  );
  assert(!artifactAskAudit.latestUser.includes("Liquid Agent result follow-up context"), "Result Ask leaked internal artifact context into the user bubble.");
  assert(
    artifactAskAudit.agentMessages.some((body) => body.includes("Selected result") || body.includes("Integrated analysis report")),
    `Result Ask did not render an artifact-aware agent response. Backend reply: ${artifactAskReply} New agent messages: ${artifactAskAudit.newAgents.join(" || ")}`
  );

  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => document.querySelector(".source-drawer")?.textContent?.includes("1 source · single"), null, { timeout: 12000 });
  await page.waitForFunction(() => /step/i.test(document.querySelector(".plan-drawer .drawer-head")?.textContent || ""), null, { timeout: 12000 });
  await page.waitForFunction(
    () => document.querySelectorAll(".results-history-open, .inline-result-figures img, .inline-result-tables button, .preview-card .markdown-body").length >= 1,
    null,
    { timeout: 12000 }
  );
  const restoredArtifactCount = await page.locator(".results-history-open, .inline-result-figures img, .inline-result-tables button, .preview-card .markdown-body").count();
  assert(await text(page, ".source-drawer .source-status") === "1 source · single", "Reload did not restore the attached source.");
  if ((await page.locator(".plan-drawer.expanded").count()) === 0) {
    await page.locator(".plan-drawer .drawer-head").click();
    await page.waitForFunction(() => document.querySelector(".plan-drawer")?.classList.contains("expanded"), null, { timeout: 5000 });
  }
  assert(await page.locator(".plan-history-open").count() === 1, "Reload did not restore the generated plan tag.");
  assert((await text(page, ".plan-markdown-card")).includes("Analysis plan"), "Reload did not restore the generated plan markdown.");
  await assertPlanPanelLayout(page, "Reloaded plan drawer");
  assert(restoredArtifactCount >= 1, "Reload did not restore generated results.");

  await page.locator(".skill-drawer .drawer-head").click();
  await page.waitForTimeout(250);
  assert(await page.locator(".skill-body.open").count() === 1, "Skills drawer did not open.");
  assert((await text(page, ".skill-drawer .drawer-head")).includes("0 personal notes"), "Skills drawer should start with an isolated smoke skill root.");
  assert(await page.locator(".skill-list").count() === 0, "Default skill details should stay hidden from the compact client drawer.");
  assert(await page.locator('.skill-memory-type button.active', { hasText: "Method rule" }).count() === 1, "Skill type should default to Method rule.");
  await page.locator(".skill-field textarea").fill("Inspect raw signal QC before trusting methylation group separation.");
  await page.locator(".skill-action", { hasText: "Save" }).click();
  await page.waitForFunction(() => document.querySelector(".skill-status")?.textContent?.includes("professional-practice-notes"), null, { timeout: 12000 });
  assert((await text(page, ".skill-drawer .drawer-head")).includes("1 personal notes"), "Skills saved count did not update after saving a method note.");
  await page.locator('.skill-memory-type button', { hasText: "My preference" }).click();
  assert(await page.locator('.skill-memory-type button.active', { hasText: "My preference" }).count() === 1, "Skill type selector did not switch to My preference.");
  await page.locator(".skill-field textarea").fill("Show generated figures before long explanatory text during demos.");
  await page.locator(".skill-action", { hasText: "Save" }).click();
  await page.waitForFunction(() => document.querySelector(".skill-status")?.textContent?.includes("user-workflow-preferences"), null, { timeout: 12000 });
  assert((await text(page, ".skill-drawer .drawer-head")).includes("2 personal notes"), "Skills saved count did not update after saving a preference.");
  await page.locator(".skill-field input").fill(skillSourceFile);
  await page.locator(".skill-action.secondary", { hasText: "Learn" }).click();
  await page.waitForFunction(() => {
    const status = document.querySelector(".skill-status")?.textContent || "";
    return status.includes("Learned");
  }, null, { timeout: 12000 });
  assert((await text(page, ".skill-drawer .drawer-head")).includes("3 personal notes"), "Skills saved count did not update after source ingestion.");

  await page.locator('input[aria-label="Add data source path"]').fill(secondDatasetDir);
  await page.locator('button[aria-label="Add pasted source path"]').click();
  await page.waitForFunction(() => document.querySelector(".source-drawer")?.textContent?.includes("2 sources · joint"), null, { timeout: 12000 });
  assert(await text(page, ".source-drawer .source-status") === "2 sources · joint", "Adding a second source did not switch the Sources drawer to joint mode.");
  assert(await text(page, ".hero-bar h2") === "Joint conversation", "Conversation title did not switch to joint mode after adding a second source.");
  await page.waitForFunction(() =>
    !document.querySelector('.conversation-row.active .task-running-spinner') &&
    !document.querySelector('.source-card.source-in-use'), null, { timeout: 12000 });
  assert(await page.locator('.session-chip').count() === 0,
    "Task activity should be shown in the task list, without the removed standalone status card.");
  const jointPlanUpdatedCountBefore = await page.locator(".message.agent h3", { hasText: "Plan updated" }).count();
  await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill("/plan");
  await page.locator('button[aria-label="Send message"]').click();
  await page.waitForFunction(
    (previousCount) =>
      Array.from(document.querySelectorAll(".message.agent h3")).filter((node) =>
        node.textContent?.includes("Plan updated")
      ).length > previousCount,
    jointPlanUpdatedCountBefore,
    { timeout: 15000 }
  ).catch(async (error) => {
    console.error("Joint-plan failure state:", await page.evaluate(() => ({
      prompt: document.querySelector(".composer textarea")?.value,
      messages: Array.from(document.querySelectorAll(".message")).slice(-5).map(node => node.textContent),
      button: document.querySelector(".send-button")?.outerHTML,
    })));
    throw error;
  });
  await page.waitForFunction(() => /step/i.test(document.querySelector(".plan-drawer .drawer-head")?.textContent || ""), null, { timeout: 12000 });
  if ((await page.locator(".plan-drawer.expanded").count()) === 0) {
    await page.locator(".plan-drawer .drawer-head").click();
    await page.waitForFunction(() => document.querySelector(".plan-drawer")?.classList.contains("expanded"), null, { timeout: 5000 });
  }
  assert(await page.locator(".plan-history-open").count() === 1, "Joint plan should still render as one compact plan tag.");
  const jointPlanText = await text(page, ".plan-drawer");
  assert(jointPlanText.includes("liquid-agent-smoke-"), "Joint plan does not mention the first source.");
  assert(jointPlanText.includes("liquid-agent-smoke-joint-"), "Joint plan does not mention the second source.");

  await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill("What can we do with these two sources together?");
  await page.locator('button[aria-label="Send message"]').click();
  await page.waitForFunction(() => {
    const messages = Array.from(document.querySelectorAll(".message.agent"));
    return messages.some((node) => (node.textContent || "").includes("attached source") && (node.textContent || "").includes("Current source plan"));
  }, null, { timeout: 15000 });
  const jointReply = await page.evaluate(() =>
    Array.from(document.querySelectorAll(".message.agent"))
      .map((node) => node.textContent?.replace(/\s+/g, " ").trim() || "")
      .filter((body) => body.includes("Current source plan"))
      .pop() || ""
  );
  assert(jointReply.includes("2 attached source"), "Joint chat reply did not acknowledge two attached sources.");
  assert(jointReply.includes("source-level outputs") || jointReply.includes("source-aware"), "Joint chat reply did not explain source-aware comparison.");

  await page.locator(".source-remove").first().click();
  // Source removal trashes the owning joint conversation and its outputs;
  // it no longer mutates that conversation into a single-source analysis.
  await page.waitForFunction(() => !document.querySelector(".source-remove"), null, { timeout: 15000 });
  assert((await text(page, ".plan-drawer .drawer-head")).includes("attach data"), "Plan did not reset after removing all sources.");
  assert(await page.locator(".plan-run-row button").count() === 0, "Plan run action should disappear after removing all sources.");
  const clearedPersistedState = await page.evaluate((stateKey) => {
    const parsed = JSON.parse(window.localStorage.getItem(stateKey) || "{}");
    return {
      activeWorkspaceId: parsed.activeWorkspaceId || null,
      workspaceCount: Array.isArray(parsed.workspaces) ? parsed.workspaces.length : 0,
      conversationWorkspaceCount: Array.isArray(parsed.conversations)
        ? parsed.conversations.filter((conversation) => conversation?.workspaceId).length
        : 0,
    };
  }, uiStateKey);
  assert(!clearedPersistedState.activeWorkspaceId, "Clearing sources should remove the persisted active workspace.");
  assert(clearedPersistedState.workspaceCount === 0, "Clearing sources should remove persisted dataset workspaces.");
  assert(clearedPersistedState.conversationWorkspaceCount === 0, "Clearing sources should detach persisted chats from deleted datasets.");
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForTimeout(600);
  assert(await text(page, ".source-drawer .source-status") === "No sources", "Deleted sources reappeared after refreshing the page.");
}

async function runAgentRestartPersistenceSmoke() {
  const context = await browser.newContext({ viewport: { width: 1365, height: 860 } });
  try {
    const page = await context.newPage();
    await page.goto(`${baseUrl}/#/agent`, { waitUntil: "domcontentloaded" });
    await page.evaluate(() => window.localStorage.clear());
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForTimeout(500);

    await page.locator('input[aria-label="Add data source path"]').fill(datasetDir);
    await page.locator('button[aria-label="Add pasted source path"]').click();
    await page.waitForFunction(() => document.querySelector(".source-drawer .source-status")?.textContent?.trim() === "1 source · single", null, { timeout: 12000 });
    // Produce an owned result in this new conversation. Dataset-global legacy
    // fixtures must not be imported into another conversation's Results panel.
    await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill("/methods");
    await page.locator('button[aria-label="Send message"]').click();
    await page.waitForFunction(() => document.querySelector(".preview-card .markdown-body"), null, { timeout: 15000 });
    await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill("/results");
    await page.locator('button[aria-label="Send message"]').click();
    await page.waitForFunction(
      () =>
        document.querySelectorAll(".results-history-open, .inline-result-figures img, .inline-result-tables button, .preview-card .markdown-body").length > 0,
      null,
      { timeout: 12000 }
    );
    const agentMessageCountBeforeMemoryPrompt = await page.locator(".message.agent").count();
    await page.locator('textarea[aria-label="Message LiquidBiopsy"]').fill("Please remember this restart persistence smoke chat.");
    await page.locator('button[aria-label="Send message"]').click();
    await page.waitForFunction(
      (previousCount) => document.querySelectorAll(".message.agent").length > previousCount,
      agentMessageCountBeforeMemoryPrompt,
      { timeout: 15000 }
    );

    const beforeRestart = await page.evaluate((stateKey) => {
      const body = document.body.textContent || "";
      let persistedResults = false;
      try {
        const parsed = JSON.parse(window.localStorage.getItem(stateKey) || "{}");
        persistedResults = Boolean(
          parsed.results?.artifacts?.length ||
            parsed.resultsHistory?.some((snapshot) => snapshot?.payload?.artifacts?.length)
        );
      } catch {
        persistedResults = false;
      }
      const visibleResult =
        document.querySelectorAll(".results-history-open, .inline-result-figures img, .inline-result-tables button, .preview-card .markdown-body").length > 0;
      return {
        chat: body.includes("Please remember this restart persistence smoke chat."),
        source: body.includes("1 source · single"),
        result: visibleResult || /Results\s*[1-9]\d*\s*result item/i.test(body) || persistedResults,
        externalSite:
          body.includes("publication_site") ||
          body.includes("source_site") ||
          body.includes("pubmed_record.html") ||
          body.includes("pubmed_cache") ||
          body.includes("article_archive") ||
          body.includes("cfdna_article_interactive.html"),
      };
    }, uiStateKey);
    assert(beforeRestart.chat, "Persistence setup did not show the smoke chat before restart.");
    assert(beforeRestart.source, "Persistence setup did not attach one source before restart.");
    assert(beforeRestart.result, "Persistence setup did not load generated results before restart.");
    assert(!beforeRestart.externalSite, "Persistence setup leaked external HTML artifacts before restart.");
    await page.waitForFunction(
      (stateKey) => {
        const raw = window.localStorage.getItem(stateKey) || "";
        return raw.includes("Please remember this restart persistence smoke chat.") && raw.includes("activeConversationId");
      },
      uiStateKey,
      { timeout: 8000 }
    );

    await page.evaluate((stateKey) => {
      const raw = window.localStorage.getItem(stateKey);
      const parsed = raw ? JSON.parse(raw) : {};
      const baselinePayload = parsed.results || {
        data_root: "",
        dataset_resolved: "stale_dataset",
        analysis_root: "",
        visualisation_root: "",
        preprocessing_root: "",
        experiments_root: "",
        models_root: "",
      };
      parsed.resultsHistory = [
        {
          id: "stale-external-html-only",
          createdAt: new Date().toISOString(),
          label: "Old external site",
          artifactCount: 2,
          signature: "old-html-site",
          sessionId: parsed.resultsSessionId || null,
          selectedArtifactPath: "stale_dataset/site/index.html",
          payload: {
            ...baselinePayload,
            artifacts: [
              {
                path: "stale_dataset/site/index.html",
                name: "index.html",
                size_bytes: 18,
                modified_time: Date.now() / 1000,
                mime: "text/html",
              },
              {
                path: "stale_dataset/source_site/study_home.htm",
                name: "study_home.htm",
                size_bytes: 18,
                modified_time: Date.now() / 1000,
                mime: "text/html; charset=utf-8",
              },
              {
                path: "stale_dataset/visualisation/cfdna/plot_interactive.html",
                name: "plot_interactive.html",
                size_bytes: 18,
                modified_time: Date.now() / 1000,
                mime: "text/html",
              },
            ],
          },
        },
        ...(Array.isArray(parsed.resultsHistory) ? parsed.resultsHistory : []),
      ];
      window.localStorage.setItem(stateKey, JSON.stringify(parsed));
    }, uiStateKey);

    await page.close();
    await stopServer();
    await startServer();

    const restoredPage = await context.newPage();
    await restoredPage.goto(`${baseUrl}/#/agent`, { waitUntil: "domcontentloaded" });
    await restoredPage.waitForFunction(
      () =>
        document.querySelector(".source-drawer")?.textContent?.includes("1 source · single") &&
        document.querySelectorAll(".results-history-open, .inline-result-figures img, .inline-result-tables button, .preview-card .markdown-body").length > 0,
      null,
      { timeout: 30000 }
    );
    const restored = await restoredPage.evaluate(() => {
      const body = document.body.textContent || "";
      return {
        chat: body.includes("Please remember this restart persistence smoke chat."),
        source: body.includes("1 source · single"),
        plan: /Plan\s*\d+|steps?/i.test(body),
        result: document.querySelectorAll(".results-history-open, .inline-result-figures img, .inline-result-tables button, .preview-card .markdown-body").length > 0,
	        externalSite:
	          body.includes("Old external site") ||
	          body.includes("publication_site") ||
	          body.includes("source_site") ||
	          body.includes("pubmed_record.html") ||
          body.includes("pubmed_cache") ||
          body.includes("article_archive") ||
          body.includes("cfdna_article_interactive.html"),
        resultsCount: (body.match(/Results\d+ result items?/) || [""])[0],
      };
    });
    assert(restored.source, "Restart restore did not reattach the saved source.");
    assert(restored.result, "Restart restore did not reload generated Results.");
    assert(!restored.externalSite, "Restart restore leaked external HTML artifacts into Results.");
    assert(restored.resultsCount !== "Results0 result items", "Restart restore left Results empty after reattaching a source.");
    await restoredPage.waitForFunction(() => document.querySelectorAll(".results-history-open").length > 0, null, { timeout: 8000 });
    await restoredPage.locator(".results-history-open").first().click();
    await restoredPage.waitForFunction(
      () =>
        document.querySelectorAll(".inline-result-figures img, .inline-result-tables button, .preview-card .markdown-body").length > 0,
      null,
      { timeout: 12000 }
    );
    if ((await restoredPage.locator(".inline-result-tables button").count()) > 0) {
      await restoredPage.locator(".inline-result-tables button").first().click();
      await restoredPage.waitForFunction(
        () => document.querySelectorAll(".artifact-table-preview th").length > 0,
        null,
        { timeout: 12000 }
      );
    } else {
      assert(
        (await restoredPage.locator(".preview-card .markdown-body").count()) > 0 ||
        (await restoredPage.locator(".inline-result-figures img").count()) > 0,
        "Restart restore did not show a report or figure when no table artifact was available."
      );
    }
    await restoredPage.close();
  } finally {
    await context.close().catch(() => undefined);
  }
}

async function runMobileAgentSmoke(page) {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${baseUrl}/#/agent`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(500);
  const layout = await page.evaluate(() => {
    const left = document.querySelector(".left-stack")?.getBoundingClientRect();
    const conversation = document.querySelector(".conversation-pane")?.getBoundingClientRect();
    const textarea = document.querySelector('textarea[aria-label="Message LiquidBiopsy"]')?.getBoundingClientRect();
    const model = document.querySelector(".composer-model-button")?.getBoundingClientRect();
    const results = document.querySelector(".results-pane")?.getBoundingClientRect();
    const shell = document.querySelector(".app-shell");
    return {
      leftTop: left ? left.top : 0,
      conversationTop: conversation ? conversation.top : 0,
      conversationBottom: conversation ? conversation.bottom : 0,
      textareaWidth: textarea ? textarea.width : 0,
      textareaVisible: textarea ? textarea.top >= 0 && textarea.bottom <= window.innerHeight : false,
      modelVisible: model ? model.top >= 0 && model.bottom <= window.innerHeight : false,
      resultsBelowWorkspace: Boolean(results && left && results.top >= left.bottom - 1),
      overflowX: shell ? shell.scrollWidth > shell.clientWidth + 1 : false,
      shellCanScroll: shell ? shell.scrollHeight > shell.clientHeight + 80 : false,
    };
  });
  assert(!layout.overflowX, "Mobile Agent layout has horizontal overflow.");
  assert(layout.conversationTop < layout.leftTop, "Mobile Agent should put the conversation before workspace/source controls.");
  assert(layout.textareaVisible, "Mobile Agent composer textarea should be visible in the first viewport.");
  assert(layout.textareaWidth >= 240, "Mobile Agent composer textarea is too narrow for practical typing.");
  assert(layout.modelVisible, "Mobile Agent model selector should stay visible after the mobile composer wraps.");
  assert(layout.resultsBelowWorkspace, "Mobile Agent Results panel should remain reachable below workspace/source controls.");
  assert(layout.shellCanScroll, "Mobile Agent stacked panels should remain scrollable.");
}

async function main() {
  await createSmokeDataset();
  await startServer();
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1365, height: 860 } });
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin: baseUrl });

  await runRouteAudit(page);
  await runPortalSmoke(page);
  await runMobilePortalSmoke(page);
  await runAgentSmoke(page);
  await page.close();
  await seedSmokeResultArtifacts();
  await runAgentRestartPersistenceSmoke();
  const mobileAgentPage = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await runMobileAgentSmoke(mobileAgentPage);
  await mobileAgentPage.close();

  if (failures.length > 0) {
    console.error("\nLiquid Agent web smoke failed:");
    failures.forEach((failure) => console.error(`- ${failure}`));
    process.exitCode = 1;
  } else {
    console.log("\nLiquid Agent web smoke passed.");
  }
}

try {
  await main();
} finally {
  if (browser) await browser.close().catch(() => undefined);
  await stopServer().catch(() => undefined);
  if (keepSmokeArtifacts) {
    console.error(
      [
        "[smoke] keeping temporary artifacts:",
        smokeDataRootDir ? `data_root=${smokeDataRootDir}` : "",
        smokeHomeDir ? `home=${smokeHomeDir}` : "",
        secondDatasetDir ? `second_dataset=${secondDatasetDir}` : "",
        skillRootDir ? `skills=${skillRootDir}` : "",
      ]
        .filter(Boolean)
        .join(" ")
    );
  } else {
    if (smokeDataRootDir) await rm(smokeDataRootDir, { recursive: true, force: true }).catch(() => undefined);
    if (smokeHomeDir) await rm(smokeHomeDir, { recursive: true, force: true }).catch(() => undefined);
    if (secondDatasetDir) await rm(secondDatasetDir, { recursive: true, force: true }).catch(() => undefined);
    if (skillRootDir) await rm(skillRootDir, { recursive: true, force: true }).catch(() => undefined);
  }
}
