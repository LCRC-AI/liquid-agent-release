#!/usr/bin/env node
import { spawn, spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import http from "node:http";
import { basename, dirname, join, delimiter } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const frontendRoot = dirname(here);
const repoRoot = dirname(frontendRoot);
// Conda activation can overwrite a caller's key with a stale environment value.
// Keep it in the child environment, never in command arguments or logs.
if (process.env.LIQUID_AGENT_INHERITED_OPENAI_API_KEY === undefined && process.env.OPENAI_API_KEY !== undefined) {
  process.env.LIQUID_AGENT_INHERITED_OPENAI_API_KEY = process.env.OPENAI_API_KEY;
}
const directPython = process.env.LIQUID_AGENT_PYTHON || "";
const isTty = Boolean(process.stdout.isTTY);
const PYTHON_WARNING_FILTERS = [
  "ignore:resource_tracker:UserWarning:multiprocessing.resource_tracker",
];

const RESET = "\x1b[0m";
const BOLD = "\x1b[1m";
const DIM = "\x1b[2m";
const bold = (text) => (isTty ? `${BOLD}${text}${RESET}` : text);

function condaEnvNameFromPrefix(prefix) {
  if (!prefix) return "";
  const name = basename(prefix);
  if (!name || ["base", "miniconda3", "anaconda3"].includes(name)) return "";
  return name;
}

function condaEnvNameFromBinPath(pathValue) {
  const text = String(pathValue || "");
  const match = text.match(/[\\/]envs[\\/]([^\\/]+)[\\/](?:bin|Scripts)(?:[\\/]|$)/);
  return match ? match[1] : "";
}

function inferKernelEnvName() {
  if (process.env.LIQUID_AGENT_ENV) return process.env.LIQUID_AGENT_ENV;
  if (process.env.CONDA_DEFAULT_ENV && process.env.CONDA_DEFAULT_ENV !== "base") {
    return process.env.CONDA_DEFAULT_ENV;
  }
  return (
    condaEnvNameFromPrefix(process.env.CONDA_PREFIX) ||
    condaEnvNameFromBinPath(process.argv[1]) ||
    condaEnvNameFromBinPath(process.execPath) ||
    process.env.CONDA_DEFAULT_ENV ||
    "base"
  );
}

const envName = inferKernelEnvName();
const publicPortalUrl = process.env.LIQUID_AGENT_PORTAL_URL || "https://lcrc-ai.github.io/liquid-agent-wiki/";

const FONT = {
  " ": ["    ", "    ", "    ", "    ", "    ", "    ", "    ", "    "],
  "-": ["        ", "        ", "        ", " ██████ ", " ██████ ", "        ", "        ", "        "],
  A: ["  ████   ", " ██  ██  ", "██    ██ ", "████████ ", "████████ ", "██    ██ ", "██    ██ ", "        "],
  D: ["██████   ", "██   ██  ", "██    ██ ", "██    ██ ", "██    ██ ", "██   ██  ", "██████   ", "        "],
  E: ["████████ ", "██       ", "██       ", "███████  ", "███████  ", "██       ", "████████ ", "        "],
  G: [" ██████  ", "██       ", "██       ", "██  ████ ", "██    ██ ", "██    ██ ", " ██████  ", "        "],
  I: ["██████ ", "  ██   ", "  ██   ", "  ██   ", "  ██   ", "  ██   ", "██████ ", "       "],
  L: ["██       ", "██       ", "██       ", "██       ", "██       ", "██       ", "████████ ", "        "],
  N: ["██    ██ ", "███   ██ ", "████  ██ ", "██ ██ ██ ", "██  ████ ", "██   ███ ", "██    ██ ", "        "],
  Q: [" ██████  ", "██    ██ ", "██    ██ ", "██    ██ ", "██  █ ██ ", "██   ██  ", " ███████ ", "        "],
  T: ["████████ ", "   ██    ", "   ██    ", "   ██    ", "   ██    ", "   ██    ", "   ██    ", "        "],
  U: ["██    ██ ", "██    ██ ", "██    ██ ", "██    ██ ", "██    ██ ", "██    ██ ", " ██████  ", "        "],
};

const DROP = [
  "    ██    ",
  "   ████   ",
  "  ██  ██  ",
  " ██    ██ ",
  "██      ██",
  "██   ██ ██",
  " ██    ██ ",
  "  ██████  ",
];

function ansiRgb(r, g, b) {
  return `\x1b[38;2;${r};${g};${b}m`;
}

function paintBannerLine(line, rowIndex, totalRows) {
  if (!isTty) return line;
  const start = [70, 145, 255];
  const end = [218, 96, 224];
  const chars = [...line];
  const width = Math.max(chars.length - 1, 1);
  return chars
    .map((char, index) => {
      if (char === " ") return char;
      const t = Math.min(1, Math.max(0, (index / width) * 0.86 + (rowIndex / Math.max(totalRows - 1, 1)) * 0.14));
      const rgb = start.map((value, channel) => Math.round(value + (end[channel] - value) * t));
      if (char === "░") {
        const shadow = rgb.map((value) => Math.max(18, Math.round(value * 0.34)));
        return `${ansiRgb(shadow[0], shadow[1], shadow[2])}${char}`;
      }
      if (char === "▓") {
        const shade = rgb.map((value) => Math.max(28, Math.round(value * 0.62)));
        return `${ansiRgb(shade[0], shade[1], shade[2])}${char}`;
      }
      return `${ansiRgb(rgb[0], rgb[1], rgb[2])}${char}`;
    })
    .join("") + RESET;
}

function renderWordmark(text) {
  const rows = Array.from({ length: 8 }, (_, index) => `${DROP[index]}  `);
  for (const char of text.toUpperCase()) {
    const glyph = FONT[char] || FONT[" "];
    for (let index = 0; index < rows.length; index += 1) {
      rows[index] += glyph[index] || "";
    }
  }
  return rows;
}

function printBanner({ compact = false } = {}) {
  if (process.env.LIQUID_AGENT_NO_BANNER === "1") return;
  const lines = renderWordmark("LIQUID-AGENT");
  console.log();
  for (let index = 0; index < lines.length; index += 1) {
    console.log(paintBannerLine(lines[index], index, lines.length));
  }
  if (!compact) {
    const title = "npm-native command shell for liquid-biopsy workflows";
    const hint = "Python remains the analysis kernel; Node owns the user-facing CLI.";
    console.log(isTty ? `${DIM}${title}${RESET}` : title);
    console.log(isTty ? `${DIM}${hint}${RESET}` : hint);
  }
  console.log();
}

function printHelp() {
  printBanner({ compact: false });
  console.log(bold("Usage"));
  console.log("  liquid-agent                     Open the local Web agent workspace");
  console.log("  liquid-agent --version           Show the installed version");
  console.log("  liquid-agent cli                 Open the terminal agent shell");
  console.log("  liq                              Short alias for liquid-agent");
  console.log("  liquid-agt                       Short alias for liquid-agent");
  console.log("  liquid-agent web [--port 8765] [--no-open]");
  console.log("                                   Open the local Web agent workspace directly");
  console.log("  liquid-agent wiki [--no-open]   Open the public project homepage and Docs");
  console.log("  liquid-agent portal [--no-open] Open the public project homepage and Docs");
  console.log("  liquid-web [--port 8765] [--no-open]");
  console.log("                                   Alias for liquid-agent web");
  console.log("  liquid-agent client [--port 8765] [--no-open]");
  console.log("                                   Open the web agent client directly");
  console.log("  liquid-client [--port 8765] [--no-open]");
  console.log("                                   Open the web agent client alias");
  console.log("  liquid-agent local-models --help Install and manage local model profiles");
  console.log("  liquid-agent uninstall --dry-run Review safe uninstall; add --yes to execute");
  console.log("  liquid-agent update --check     Check for a stable GitHub release");
  console.log("  liquid-agent update             Install the latest stable release");
  console.log("  liquid-agent update --rollback  Restore the previous application version");
  console.log("  liquid-agent llm-status          Show active LLM configuration");
  console.log("  liquid-agent llm-configure       Configure the default LLM");
  console.log("  liquid-agent methods             Recommend mature liquid-biopsy methods/tools");
  console.log("  liquid-agent results <dataset>   List generated agent reports, tables, and figures");
  console.log("  liquid-agent skills              List, ingest, and remember reusable skills");
  console.log("  liquid-agent demo-check          Validate local demo datasets and generated results");
  console.log("  liquid-agent assistant ...       Run assistant subcommands");
  console.log("  liquid-agent assistant plan <dir>");
  console.log("                                   Plan a dataset analysis without executing");
  console.log("  liquid-agent assistant run <dir> Plan and execute the recommended task");
  console.log("  liquid-agent shell ...           Explicitly open the Python-kernel shell");
  console.log();
  console.log(bold("Environment"));
  console.log("  LIQUID_AGENT_ENV=<conda_env>     Use a named conda env");
  console.log("  LIQUID_AGENT_PYTHON=/path/python Use a direct Python kernel instead of conda");
  console.log("  LIQUID_AGENT_NO_BANNER=1         Hide the Node banner");
  console.log("  LIQUID_AGENT_NO_OPEN=1           Do not auto-open the browser for portal/web");
  console.log("  LIQUID_AGENT_STARTUP_VERBOSE=1   Show full shell state/help at CLI startup");
  console.log();
}

function printBrowserHelp({ portal = false } = {}) {
  printBanner({ compact: false });
  if (!portal) {
    console.log(bold("Usage"));
    console.log("  liquid-agent web [--port 8765]");
    console.log("  liquid-web [--port 8765]");
    console.log("  liquid-agent client [--port 8765]");
    console.log("  liquid-client [--port 8765]");
    console.log();
    console.log(bold("What it does"));
    console.log("  Opens the local Web agent client directly at /#/agent.");
    console.log("  Use this when the user is ready to chat, attach sources, run tasks, and inspect Results.");
  } else {
    console.log(bold("Usage"));
    console.log("  liquid-agent wiki [--no-open]");
    console.log("  liquid-agt wiki [--no-open]");
    console.log("  liq wiki [--no-open]");
    console.log("  liquid-agent portal [--no-open]");
    console.log("  liquid-portal [--no-open]");
    console.log();
    console.log(bold("What it does"));
    console.log(`  Opens the public project homepage and Docs at ${publicPortalUrl}`);
  }
  console.log();
  console.log(bold("Options"));
  if (!portal) console.log("  --port <port>                    Bind the local service to another port");
  console.log("  --no-open                        Print the URL instead of opening a browser");
  console.log();
  console.log(bold("Related"));
  console.log("  liquid-agent client              Open the browser agent client directly");
  console.log("  liquid-agent web                 Open the browser agent workspace directly");
  console.log("  liquid-agent wiki                Open the public project homepage and Docs");
  console.log("  liquid-agent portal              Open the public project homepage and Docs");
  console.log("  liquid-agent results <dataset>   List generated reports, tables, and figures");
  console.log("  liquid-agent skills list         Inspect skill memory");
  console.log("  liquid-agent demo-check --strict Validate demo readiness before presenting");
  console.log();
  console.log(bold("Environment"));
  console.log("  LIQUID_AGENT_NO_OPEN=1           Print the URL instead of opening a browser");
  console.log("  LIQUID_AGENT_ENV=<conda_env>     Use a named conda env");
  console.log("  LIQUID_AGENT_PYTHON=/path/python Use a direct Python kernel instead of conda");
  console.log();
}

function mergePythonWarnings(env) {
  return [...PYTHON_WARNING_FILTERS, env.PYTHONWARNINGS].filter(Boolean).join(",");
}

function findConda() {
  const candidates = [
    process.env.CONDA_EXE,
    "/opt/miniconda3/bin/conda",
    `${process.env.HOME || ""}/miniconda3/bin/conda`,
    `${process.env.HOME || ""}/anaconda3/bin/conda`,
  ].filter(Boolean);
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate;
  }
  return "conda";
}

function extractPort(args) {
  const nextArgs = [];
  let port = process.env.PORT || "";
  let noOpen = false;
  for (let index = 0; index < args.length; index += 1) {
    const arg = args[index];
    if (arg === "--port" && args[index + 1]) {
      port = args[index + 1];
      index += 1;
      continue;
    }
    if (arg.startsWith("--port=")) {
      port = arg.slice("--port=".length);
      continue;
    }
    if (arg === "--no-open" || arg === "--no-browser") {
      noOpen = true;
      continue;
    }
    nextArgs.push(arg);
  }
  return { args: nextArgs, port, noOpen };
}

function run(command, args, options = {}) {
  const useProcessGroup = Boolean(options.web && process.platform !== "win32");
  const child = spawn(command, args, {
    cwd: options.cwd || repoRoot,
    env: options.env || process.env,
    stdio: "inherit",
    detached: useProcessGroup,
  });
  let stopRequested = false;
  let hardKillTimer = null;

  function stopChild(signal) {
    if (child.exitCode !== null || child.signalCode !== null) return;
    if (useProcessGroup && child.pid) {
      try {
        process.kill(-child.pid, signal);
        return;
      } catch {
        // Fall back to the direct child if the process group is already gone.
      }
    }
    child.kill(signal);
  }

  function requestLocalWebForceShutdown(reason) {
    if (!options.web) return Promise.resolve();
    const port = Number((options.env || process.env).PORT || process.env.PORT || "8765");
    if (!Number.isFinite(port) || port <= 0) return Promise.resolve();
    const body = JSON.stringify({ reason });
    return new Promise((resolve) => {
      const req = http.request(
        {
          host: "127.0.0.1",
          port,
          path: "/api/system/force-shutdown",
          method: "POST",
          timeout: 900,
          headers: {
            "Content-Type": "application/json",
            "Content-Length": Buffer.byteLength(body),
          },
        },
        (res) => {
          res.resume();
          res.on("end", resolve);
        }
      );
      req.on("timeout", () => {
        req.destroy();
        resolve();
      });
      req.on("error", resolve);
      req.write(body);
      req.end();
    });
  }

  function forwardSignal(signal) {
    if (stopRequested) return;
    stopRequested = true;
    console.log(`\n[liquid-agent] ${signal} received; stopping child process.`);
    void requestLocalWebForceShutdown(`outer liquid-agent launcher received ${signal}`);
    const fallbackSignal = options.web ? "SIGKILL" : signal;
    hardKillTimer = setTimeout(() => {
      if (child.exitCode === null && child.signalCode === null) {
        console.log(
          options.web
            ? "[liquid-agent] web backend did not force-exit quickly; killing the local process group."
            : "[liquid-agent] child process did not exit; forcing shutdown."
        );
        stopChild(fallbackSignal);
      }
    }, options.web ? 1200 : 4500);
  }

  process.on("SIGINT", () => forwardSignal("SIGINT"));
  process.on("SIGTERM", () => forwardSignal("SIGTERM"));

  child.on("error", (error) => {
    console.error(`[liquid-agent] failed to start: ${error.message}`);
    process.exit(1);
  });
  child.on("exit", (code, signal) => {
    if (hardKillTimer) clearTimeout(hardKillTimer);
    if (signal && !stopRequested) process.kill(process.pid, signal);
    process.exit(code || 0);
  });
}

function checkPythonKernel(conda) {
  const env = { ...process.env, PYTHONPATH: [join(repoRoot, "src"), process.env.PYTHONPATH].filter(Boolean).join(delimiter) };
  const result = directPython
    ? spawnSync(directPython, ["-c", "import liquidbiopsy_agent"], { cwd: repoRoot, env, stdio: "ignore" })
    : alreadyInKernelEnv
      ? spawnSync("python", ["-c", "import liquidbiopsy_agent"], { cwd: repoRoot, env, stdio: "ignore" })
    : spawnSync(conda, ["run", "--no-capture-output", "-n", envName, "python", "-c", "import liquidbiopsy_agent"], {
        cwd: repoRoot,
        env,
        stdio: "ignore",
      });
  return result.status === 0;
}

const rawArgs = process.argv.slice(2);
const command = rawArgs[0] || "";
const invokedAs = process.env.LIQUID_AGENT_INVOKED_AS || basename(process.argv[1] || "");
const conda = findConda();
const alreadyInKernelEnv =
  Boolean(directPython) ||
  process.env.LIQUID_AGENT_ALREADY_IN_ENV === "1" ||
  process.env.CONDA_DEFAULT_ENV === envName ||
  Boolean(process.env.CONDA_PREFIX && process.env.CONDA_PREFIX.endsWith(`/envs/${envName}`));

if (process.env.LIQUID_AGENT_LAUNCH_DEBUG === "1") {
  console.log(
    JSON.stringify(
      {
        envName,
        directPythonConfigured: Boolean(directPython),
        alreadyInKernelEnv,
        invokedAs,
        node: process.execPath,
        entrypoint: process.argv[1] || "",
      },
      null,
      2
    )
  );
  process.exit(0);
}

function isHelpArg(arg) {
  return ["--help", "-h", "help"].includes(arg);
}

function normalizeKernelArgs(args) {
  if (args[0] === "cli") return ["shell", ...args.slice(1)];
  if (!(args[0] === "assistant" && ["plan", "run"].includes(args[1] || ""))) {
    return args;
  }
  const mode = args[1];
  const valueOptions = new Set([
    "--input",
    "--goal",
    "--fasta-path",
    "--llm-provider",
    "--llm-model",
    "--llm-base-url",
    "--llm-model-path",
  ]);
  const normalized = ["assistant"];
  let sawInput = false;
  let sawExecute = false;
  let sawPrintOnly = false;
  let awaitingValueFor = "";

  for (const arg of args.slice(2)) {
    if (awaitingValueFor) {
      normalized.push(arg);
      awaitingValueFor = "";
      continue;
    }
    if (arg === "--no-execute") {
      normalized.push("--print-only");
      sawPrintOnly = true;
      continue;
    }
    if (arg === "--execute") {
      sawExecute = true;
      normalized.push(arg);
      continue;
    }
    if (arg === "--print-only") {
      sawPrintOnly = true;
      normalized.push(arg);
      continue;
    }
    if (arg === "--input" || arg.startsWith("--input=")) {
      sawInput = true;
      normalized.push(arg);
      if (arg === "--input") awaitingValueFor = arg;
      continue;
    }
    if (valueOptions.has(arg)) {
      normalized.push(arg);
      awaitingValueFor = arg;
      continue;
    }
    if (arg.startsWith("-")) {
      normalized.push(arg);
      continue;
    }
    if (!sawInput) {
      normalized.push("--input", arg);
      sawInput = true;
      continue;
    }
    normalized.push(arg);
  }

  if (mode === "run" && !sawExecute) normalized.push("--execute");
  if (mode === "plan" && !sawExecute && !sawPrintOnly) normalized.push("--print-only");
  return normalized;
}

if (command === "--version") {
  console.log(JSON.parse(readFileSync(join(frontendRoot, "package.json"), "utf8")).version);
  process.exit(0);
}

if (isHelpArg(command)) {
  printHelp();
  process.exit(0);
}

const implicitWeb = !command || command === "--port" || command.startsWith("--port=") || command === "--no-open";
const wantsClient =
  (implicitWeb && invokedAs !== "liquid-portal") ||
  invokedAs === "liquid-web" ||
  invokedAs === "liquid-client" ||
  ["web", "app", "ui", "gui", "browser", "client", "console", "workspace", "agent-client", "web-client"].includes(command);
const wantsPortal =
  invokedAs === "liquid-portal" ||
  ["wiki", "portal", "home", "site"].includes(command);

if (wantsPortal) {
  const isAlias = invokedAs === "liquid-portal";
  const portalArgs = isAlias ? rawArgs : rawArgs.slice(1);
  if (portalArgs.some(isHelpArg)) {
    printBrowserHelp({ portal: true });
    process.exit(0);
  }
  const unknown = portalArgs.filter((arg) => arg !== "--no-open");
  if (unknown.length) {
    console.error(`[liquid-agent] unknown portal arguments: ${unknown.join(" ")}`);
    process.exit(2);
  }
  printBanner({ compact: true });
  const noOpen = portalArgs.includes("--no-open") || process.env.LIQUID_AGENT_NO_OPEN === "1";
  if (noOpen) {
    console.log(`[liquid-agent] open ${publicPortalUrl}`);
    process.exit(0);
  }
  const platform = process.platform;
  const opener = platform === "darwin" ? "open" : platform === "win32" ? "cmd" : "xdg-open";
  const openerArgs = platform === "win32" ? ["/c", "start", "", publicPortalUrl] : [publicPortalUrl];
  console.log(`[liquid-agent] opening browser: ${publicPortalUrl}`);
  const child = spawn(opener, openerArgs, { detached: true, stdio: "ignore" });
  child.on("error", () => console.log(`[liquid-agent] open this URL in your browser: ${publicPortalUrl}`));
  child.unref();
  process.exit(0);
}

if (wantsClient) {
  const isAlias = invokedAs === "liquid-web" || invokedAs === "liquid-portal" || invokedAs === "liquid-client";
  const webArgs = isAlias || implicitWeb ? rawArgs : rawArgs.slice(1);
  if (webArgs.some(isHelpArg)) {
    printBrowserHelp({ portal: false });
    process.exit(0);
  }
  const { args, port, noOpen } = extractPort(webArgs);
  if (args.length) {
    console.error(`[liquid-agent] unknown browser arguments: ${args.join(" ")}`);
    console.error("[liquid-agent] supported: liquid-agent web|wiki|client [--port 8765] [--no-open]");
    process.exit(2);
  }
  printBanner({ compact: true });
  const openPath = "/#/agent";
  const env = {
    ...process.env,
    PORT: port || process.env.PORT || "8765",
    PYTHONPATH: [join(repoRoot, "src"), process.env.PYTHONPATH].filter(Boolean).join(delimiter),
    PYTHONWARNINGS: mergePythonWarnings(process.env),
    LIQUID_AGENT_ENV: envName,
    LIQUID_AGENT_NODE_ENTRY: "1",
    LIQUID_AGENT_PARENT_PROCESS_GROUP: process.platform === "win32" ? "0" : "1",
    LIQUID_AGENT_OPEN_PATH: openPath,
    ...(noOpen ? { LIQUID_AGENT_NO_OPEN: "1" } : {}),
    ...(directPython ? { PYTHON: directPython } : {}),
  };
  if (directPython || alreadyInKernelEnv) {
    run("node", ["scripts/run-agent.mjs"], { cwd: frontendRoot, env, web: true });
  } else {
    run(conda, ["run", "--no-capture-output", "-n", envName, "node", "scripts/run-agent.mjs"], {
      cwd: frontendRoot,
      env,
      web: true,
    });
  }
} else {
  if (isTty) printBanner({ compact: false });
  const kernelArgs = normalizeKernelArgs(rawArgs.length ? rawArgs : ["shell"]);
  if (!checkPythonKernel(conda)) {
    console.error(`[liquid-agent] Python kernel is not importable in conda env '${envName}'.`);
    console.error("[liquid-agent] Install it once with: python -m pip install -e .");
    process.exit(1);
  }
  const env = {
    ...process.env,
    PYTHONPATH: [join(repoRoot, "src"), process.env.PYTHONPATH].filter(Boolean).join(delimiter),
    PYTHONWARNINGS: mergePythonWarnings(process.env),
    LIQUID_AGENT_ENV: envName,
    LIQUID_AGENT_NODE_ENTRY: "1",
    LIQUID_AGENT_SUPPRESS_PY_BANNER: "1",
  };
  if (directPython) {
    run(directPython, ["-m", "liquidbiopsy_agent.cli", ...kernelArgs], { cwd: repoRoot, env });
  } else if (alreadyInKernelEnv) {
    run("python", ["-m", "liquidbiopsy_agent.cli", ...kernelArgs], { cwd: repoRoot, env });
  } else {
    run(conda, ["run", "--no-capture-output", "-n", envName, "python", "-m", "liquidbiopsy_agent.cli", ...kernelArgs], {
      cwd: repoRoot,
      env,
    });
  }
}
