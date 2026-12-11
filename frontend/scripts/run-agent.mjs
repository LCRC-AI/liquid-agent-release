#!/usr/bin/env node
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import http from "node:http";
import net from "node:net";
import { dirname, join, delimiter } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const frontendRoot = dirname(here);
const repoRoot = dirname(frontendRoot);
const port = process.env.PORT || "8765";
const python = process.env.PYTHON || "python";
const serviceUrl = `http://127.0.0.1:${port}`;
const openPath = process.env.LIQUID_AGENT_OPEN_PATH || "/#/agent";
const pythonPath = [join(repoRoot, "src"), process.env.PYTHONPATH].filter(Boolean).join(delimiter);
const parentOwnsProcessGroup = process.env.LIQUID_AGENT_PARENT_PROCESS_GROUP === "1";
const serverOwnsProcessGroup = process.platform !== "win32" && !parentOwnsProcessGroup;

function targetUrl() {
  const fresh = `fresh=${Date.now()}`;
  if (openPath === "/#/agent") return `${serviceUrl}/?${fresh}#/agent`;
  if (openPath === "/" || openPath === "") return `${serviceUrl}/?${fresh}`;
  const separator = openPath.includes("?") ? "&" : "?";
  return `${serviceUrl}${openPath}${separator}${fresh}`;
}

function run(command, args, options = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd: options.cwd || frontendRoot,
      env: process.env,
      stdio: options.stdio || "inherit",
      shell: options.shell || false,
    });
    child.on("error", reject);
    child.on("exit", (code) => {
      if (code === 0) resolve();
      else reject(new Error(`${command} ${args.join(" ")} exited with ${code}`));
    });
  });
}

function isPortOpen(host, portNumber) {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host, port: Number(portNumber) });
    socket.setTimeout(400);
    socket.once("connect", () => {
      socket.destroy();
      resolve(true);
    });
    socket.once("timeout", () => {
      socket.destroy();
      resolve(false);
    });
    socket.once("error", () => resolve(false));
  });
}

function getJson(path) {
  return new Promise((resolve, reject) => {
    const req = http.get(
      {
        host: "127.0.0.1",
        port: Number(port),
        path,
        timeout: 800,
      },
      (res) => {
        let body = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => {
          body += chunk;
        });
        res.on("end", () => {
          if (res.statusCode !== 200) {
            reject(new Error(`HTTP ${res.statusCode}`));
            return;
          }
          try {
            resolve(JSON.parse(body));
          } catch (error) {
            reject(error);
          }
        });
      }
    );
    req.on("timeout", () => {
      req.destroy(new Error("request timed out"));
    });
    req.on("error", reject);
  });
}

function postJson(path, payload = {}) {
  return new Promise((resolve, reject) => {
    const body = JSON.stringify(payload);
    const req = http.request(
      {
        host: "127.0.0.1",
        port: Number(port),
        path,
        method: "POST",
        timeout: 1200,
        headers: {
          "Content-Type": "application/json",
          "Content-Length": Buffer.byteLength(body),
        },
      },
      (res) => {
        let responseBody = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => {
          responseBody += chunk;
        });
        res.on("end", () => {
          if (res.statusCode !== 200) {
            reject(new Error(`HTTP ${res.statusCode}`));
            return;
          }
          try {
            resolve(JSON.parse(responseBody || "{}"));
          } catch (error) {
            reject(error);
          }
        });
      }
    );
    req.on("timeout", () => {
      req.destroy(new Error("request timed out"));
    });
    req.on("error", reject);
    req.write(body);
    req.end();
  });
}

async function isLiquidAgentWebHealthy() {
  try {
    const payload = await getJson("/api/system/health");
    return payload?.status === "ok" && payload?.app === "liquidbiopsy-agent-web";
  } catch {
    return false;
  }
}

async function enableExitOnPageClose() {
  if (process.env.LIQUID_AGENT_EXIT_ON_PAGE_CLOSE === "0") return;
  try {
    const payload = await postJson("/api/system/page-close-mode", { enabled: true });
    if (payload?.page_close_exit_enabled) {
      console.log("[liquid-agent] page-close shutdown is enabled.");
    }
  } catch {
    console.log("[liquid-agent] page-close shutdown endpoint is unavailable; continuing with the existing service mode.");
  }
}

function openBrowser(targetUrl) {
  if (process.env.LIQUID_AGENT_NO_OPEN === "1") {
    console.log(`[liquid-agent] browser auto-open disabled; open ${targetUrl}`);
    return;
  }
  const platform = process.platform;
  const command = platform === "darwin" ? "open" : platform === "win32" ? "cmd" : "xdg-open";
  const args = platform === "win32" ? ["/c", "start", "", targetUrl] : [targetUrl];
  console.log(`[liquid-agent] opening browser: ${targetUrl}`);
  const child = spawn(command, args, { detached: true, stdio: "ignore" });
  child.on("error", () => {
    console.log(`[liquid-agent] open this URL in your browser: ${targetUrl}`);
  });
  child.unref();
}

function stopProcessTree(child, signal) {
  if (child.exitCode !== null || child.signalCode !== null) return;
  if (serverOwnsProcessGroup && child.pid) {
    try {
      process.kill(-child.pid, signal);
      return;
    } catch {
      // The server may already be gone; fall back to the direct child.
    }
  }
  child.kill(signal);
}

function nowLabel() {
  return new Date().toLocaleTimeString([], { hour12: false });
}

async function printAttachedStatus(reason = "running") {
  const healthy = await isLiquidAgentWebHealthy();
  const state = healthy ? "healthy" : "unhealthy";
  console.log(`[liquid-agent] ${nowLabel()} web console ${reason}: ${state} at ${serviceUrl}`);
}

async function attachToExistingService() {
  console.log("[liquid-agent] attached to the existing web console.");
  console.log("[liquid-agent] Request logs are shown in the terminal that originally started the backend.");
  console.log("[liquid-agent] Press Ctrl+C to stop the local service; closing the last browser page also stops it.");
  await printAttachedStatus("running");
  let lastStatusAt = Date.now();
  const timer = setInterval(async () => {
    if (!(await isPortOpen("127.0.0.1", port))) {
      clearInterval(timer);
      console.log("[liquid-agent] existing web console stopped.");
      process.exit(0);
    }
    if (Date.now() - lastStatusAt >= 30000) {
      lastStatusAt = Date.now();
      await printAttachedStatus("still running");
    }
  }, 1000);

  let stoppingExisting = false;
  async function stopExistingService(signal = "SIGINT") {
    if (stoppingExisting) return;
    stoppingExisting = true;
    clearInterval(timer);
    console.log(`\n[liquid-agent] ${signal} received; stopping the existing local web console.`);
    try {
      await postJson("/api/system/force-shutdown", { reason: `attached launcher received ${signal}` });
    } catch {
      // The backend often closes the connection while forcing shutdown.
    }
    const deadline = Date.now() + 5000;
    while (Date.now() < deadline) {
      if (!(await isPortOpen("127.0.0.1", port))) break;
      await new Promise((resolve) => setTimeout(resolve, 150));
    }
    process.exit(0);
  }

  process.on("SIGINT", () => {
    void stopExistingService("SIGINT");
  });
  process.on("SIGTERM", () => {
    clearInterval(timer);
    void stopExistingService("SIGTERM");
  });
}

if (await isPortOpen("127.0.0.1", port)) {
  if (await isLiquidAgentWebHealthy()) {
    console.log(`[liquid-agent] local web console is already running at ${serviceUrl}`);
    console.log("[liquid-agent] If you just installed a new version, close the earlier workbench and start again.");
    await enableExitOnPageClose();
    openBrowser(targetUrl());
    // An interactive CLI wiki request opens a page and leaves the CLI usable.
    if (process.env.LIQUID_AGENT_RETURN_AFTER_OPEN !== "1") await attachToExistingService();
  } else {
    console.error(`[liquid-agent] port ${port} is already in use, but it is not the current LiquidBiopsy web service.`);
    console.error(`[liquid-agent] Stop the process using port ${port}, or start with: liquid-agent web --port <other-port>`);
    process.exit(1);
  }
} else {
  if (!existsSync(join(frontendRoot, "dist", "index.html"))) {
    console.log("[liquid-agent] frontend/dist is missing; building the local UI first...");
    await run(process.platform === "win32" ? "npm.cmd" : "npm", ["run", "build"], { shell: process.platform === "win32" });
  } else if (!existsSync(join(frontendRoot, "dist", "docs", "en", "index.html"))) {
    console.log("[liquid-agent] building the local documentation...");
    await run(python, [join(repoRoot, "scripts", "build_docs.py")]);
  }

  console.log(`[liquid-agent] starting local web console at http://127.0.0.1:${port}`);
  console.log("[liquid-agent] Python kernel:", python);

  const server = spawn(
    python,
    ["-m", "uvicorn", "liquidbiopsy_agent.web.app:app", "--host", "127.0.0.1", "--port", port],
    {
      cwd: repoRoot,
      env: {
        ...process.env,
        PYTHONPATH: pythonPath,
        LIQUID_AGENT_EXIT_ON_PAGE_CLOSE: process.env.LIQUID_AGENT_EXIT_ON_PAGE_CLOSE || "1",
        LIQUID_AGENT_KILL_PROCESS_GROUP: "1",
      },
      stdio: "inherit",
      detached: serverOwnsProcessGroup,
    }
  );
  // The first Python startup can take a while to prepare fonts and imports.
  // Wait for the actual workbench before opening the user's browser.
  async function openWhenReady() {
    while (server.exitCode === null && server.signalCode === null && !shuttingDown) {
      if (await isLiquidAgentWebHealthy()) {
        openBrowser(targetUrl());
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 350));
    }
  }

  let shuttingDown = false;
  void openWhenReady();
  let hardKillTimer = null;

  async function terminateServer(signal = "SIGTERM") {
    if (shuttingDown) return;
    shuttingDown = true;
    console.log(`\n[liquid-agent] ${signal} received; stopping local web backend and active jobs.`);
    try {
      await postJson("/api/system/force-shutdown", { reason: `launcher received ${signal}` });
    } catch {
      // The backend may already be exiting or may close the socket while forcing shutdown.
    }
    if (server.exitCode === null && server.signalCode === null) {
      hardKillTimer = setTimeout(() => {
        if (server.exitCode === null && server.signalCode === null) {
          console.log("[liquid-agent] backend did not force-exit quickly; killing the local process group.");
          stopProcessTree(server, "SIGKILL");
        }
      }, 1200);
    }
  }

  process.on("SIGINT", () => {
    void terminateServer("SIGINT");
  });
  process.on("SIGTERM", () => {
    void terminateServer("SIGTERM");
  });

  server.on("error", (error) => {
    console.error("[liquid-agent] failed to start Python backend:", error.message);
    process.exit(1);
  });

  server.on("exit", (code, signal) => {
    if (hardKillTimer) clearTimeout(hardKillTimer);
    if (signal && !shuttingDown) process.kill(process.pid, signal);
    process.exit(code || 0);
  });
}
