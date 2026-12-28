const { app, BrowserWindow, Menu, dialog, ipcMain, shell } = require("electron");
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const net = require("net");
const path = require("path");

// Keep all runtime data in an ASCII path to avoid encoding issues with bundled Python/SQLite tooling.
const ASCII_USER_DATA = path.join(app.getPath("appData"), "AITravelPlanner");
app.setPath("userData", ASCII_USER_DATA);
app.setAppUserModelId("com.aitravelplanner.desktop");

const PREFERRED_PORT = 8765;
let backendProcess = null;
let mainWindow = null;
let backendPort = PREFERRED_PORT;
let isQuitting = false;

const LOG_DIR = path.resolve(ASCII_USER_DATA, "logs");
const LOG_FILE = path.resolve(LOG_DIR, "desktop.log");

function logLine(message) {
  try {
    fs.mkdirSync(LOG_DIR, { recursive: true });
    const target = path.resolve(LOG_DIR, "desktop.log");
    if (target !== LOG_FILE || path.dirname(target) !== LOG_DIR) return;
    const text = String(message).replace(/[\r\n]+/g, " ").slice(0, 2000);
    fs.appendFileSync(LOG_FILE, `[${new Date().toISOString()}] ${text}\n`);
  } catch (_) {
    /* ignore logging failures */
  }
}

function findFreePort(preferred) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.once("error", () => {
      const fallback = net.createServer();
      fallback.once("error", () => resolve(preferred));
      fallback.listen(0, "0.0.0.0", () => {
        const port = fallback.address().port;
        fallback.close(() => resolve(port));
      });
    });
    server.once("listening", () => {
      server.close(() => resolve(preferred));
    });
    server.listen(preferred, "0.0.0.0");
  });
}

function resolvePaths() {
  const packaged = app.isPackaged;
  const resources = process.resourcesPath;
  const backendDir = packaged ? path.join(resources, "backend") : path.join(__dirname, "..", "backend", "dist");
  const staticDir = packaged ? path.join(resources, "frontend") : path.join(__dirname, "..", "frontend", "dist");
  const dataDir = path.join(ASCII_USER_DATA, "data");
  const iconPath = packaged ? path.join(resources, "icon.png") : path.join(__dirname, "build", "icon.png");
  return { backendDir, staticDir, dataDir, iconPath, packaged };
}

function attachBackendLogs(child, outStream) {
  child.stdout.on("data", (chunk) => outStream.write(chunk));
  child.stderr.on("data", (chunk) => {
    outStream.write(chunk);
    logLine(`[backend stderr] ${String(chunk).trim().slice(0, 500)}`);
  });
  child.on("error", (err) => {
    logLine(`Backend spawn error: ${err.message}`);
    if (!isQuitting) {
      const logDir = path.join(ASCII_USER_DATA, "logs");
      dialog.showErrorBox("启动失败", `无法启动本地服务：${err.message}\n日志目录：${logDir}`);
      app.quit();
    }
  });
  child.on("exit", (code, signal) => {
    logLine(`Backend exited code=${code} signal=${signal}`);
    if (!isQuitting && code !== 0) {
      const logDir = path.join(ASCII_USER_DATA, "logs");
      dialog.showErrorBox("本地服务已退出", `本地服务异常退出（code=${code}）。\n请查看日志：${path.join(logDir, "backend.log")}`);
      app.quit();
    }
  });
}

function startBackend() {
  const { backendDir, staticDir, dataDir, packaged } = resolvePaths();
  fs.mkdirSync(dataDir, { recursive: true });
  const logDir = path.join(ASCII_USER_DATA, "logs");
  fs.mkdirSync(logDir, { recursive: true });
  const outStream = fs.createWriteStream(path.join(logDir, "backend.log"), { flags: "a" });
  const env = { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8" };
  const portArg = String(backendPort);
  const bundledExe = path.join(backendDir, "aitravel-backend.exe");

  if (fs.existsSync(bundledExe)) {
    logLine(`Starting bundled backend on port ${portArg}`);
    // Constant executable name + working directory; no shell, no user-controlled command.
    process.chdir(backendDir);
    backendProcess = spawn("aitravel-backend.exe", ["--host", "0.0.0.0", "--port", portArg, "--data-dir", dataDir, "--static-dir", staticDir], {
      cwd: backendDir, windowsHide: true, shell: false, stdio: ["ignore", "pipe", "pipe"], env,
    });
  } else if (!packaged) {
    // Development fallback: run the FastAPI backend with the local Python interpreter (fixed program name).
    logLine(`Starting backend via python fallback on port ${portArg}`);
    backendProcess = spawn("python", ["-m", "app.main", "--host", "0.0.0.0", "--port", portArg, "--data-dir", dataDir, "--static-dir", staticDir], {
      cwd: path.join(__dirname, "..", "backend"), windowsHide: true, shell: false, stdio: ["ignore", "pipe", "pipe"], env,
    });
  } else {
    throw new Error(`未找到后端程序：${bundledExe}\n请重新安装应用。`);
  }
  attachBackendLogs(backendProcess, outStream);
}

function waitForHealth(timeoutMs = 60000) {
  const startedAt = Date.now();
  return new Promise((resolve, reject) => {
    const attempt = () => {
      if (isQuitting) return reject(new Error("quitting"));
      const req = http.get({ host: "127.0.0.1", port: backendPort, path: "/api/health", timeout: 1500 }, (res) => {
        res.resume();
        if (res.statusCode === 200) return resolve();
        retry();
      });
      req.on("timeout", () => { req.destroy(); retry(); });
      req.on("error", () => retry());
    };
    const retry = () => {
      if (Date.now() - startedAt > timeoutMs) return reject(new Error("本地服务启动超时"));
      setTimeout(attempt, 350);
    };
    attempt();
  });
}

function stopBackend() {
  if (!backendProcess || backendProcess.killed) return;
  const pid = backendProcess.pid;
  logLine(`Stopping backend pid=${pid}`);
  try {
    if (process.platform === "win32" && pid) {
      // Kill the PyInstaller bootloader and its child process tree; constant program, no shell.
      spawn("taskkill", ["/pid", String(pid), "/T", "/F"], { windowsHide: true, shell: false, stdio: "ignore" });
    } else {
      backendProcess.kill("SIGTERM");
    }
  } catch (err) {
    logLine(`stopBackend error: ${err.message}`);
  }
  backendProcess = null;
}

function createWindow() {
  const { iconPath } = resolvePaths();
  mainWindow = new BrowserWindow({
    width: 1460,
    height: 930,
    minWidth: 1040,
    minHeight: 680,
    show: false,
    title: "AI 智能旅游规划",
    backgroundColor: "#f2f5fa",
    icon: fs.existsSync(iconPath) ? iconPath : undefined,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      spellcheck: false,
    },
  });
  const allowedOrigin = `http://127.0.0.1:${backendPort}`;
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  mainWindow.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith(allowedOrigin) && !url.startsWith(`http://localhost:${backendPort}`)) {
      event.preventDefault();
      if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    }
  });
  mainWindow.webContents.on("before-input-event", (event, input) => {
    if (input.type === "keyDown" && input.key === "F12") {
      mainWindow.webContents.toggleDevTools();
      event.preventDefault();
    }
  });
  mainWindow.once("ready-to-show", () => mainWindow.show());
  mainWindow.on("closed", () => { mainWindow = null; });
  mainWindow.loadURL(allowedOrigin + "/");
}

async function boot() {
  try {
    backendPort = await findFreePort(PREFERRED_PORT);
    logLine(`App boot, port=${backendPort}, packaged=${app.isPackaged}`);
    startBackend();
    await waitForHealth();
    createWindow();
  } catch (err) {
    logLine(`Boot failed: ${err.message}`);
    if (!isQuitting) {
      dialog.showErrorBox("AI 智能旅游规划启动失败", `${err.message}\n\n日志目录：${path.join(ASCII_USER_DATA, "logs")}`);
      app.quit();
    }
  }
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
    }
  });

  app.whenReady().then(() => {
    Menu.setApplicationMenu(null);
    ipcMain.handle("atp:open-external", async (_event, url) => {
      if (!/^https?:\/\//i.test(String(url))) return false;
      await shell.openExternal(String(url));
      return true;
    });
    boot();
  });

  app.on("before-quit", () => {
    isQuitting = true;
    stopBackend();
  });
  app.on("window-all-closed", () => {
    isQuitting = true;
    stopBackend();
    app.quit();
  });
  process.on("exit", () => stopBackend());
}
