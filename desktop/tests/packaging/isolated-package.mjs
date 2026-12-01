import assert from "node:assert/strict";
import { spawn, execFileSync } from "node:child_process";
import { once } from "node:events";
import { readFile, realpath } from "node:fs/promises";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

async function bounded(promise, label, milliseconds = 8000) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(`测试等待超时：${label}`)), milliseconds);
    })]);
  } finally { clearTimeout(timer); }
}

// 打包版不支持开发模式的 -r。先在应用入口暂停，完成隔离后才允许执行。
export async function openPackage(appPath, directory) {
  appPath = await realpath(appPath);
  const child = spawn(join(appPath, "Contents/MacOS/镜书"), [
    "--inspect-brk=0", "--remote-debugging-port=0", "--use-mock-keychain",
    "--disable-background-networking",
  ], {
    cwd: directory, detached: true,
    env: { PATH: "/usr/bin:/bin:/usr/sbin:/sbin", HOME: directory, TMPDIR: directory,
      LANG: "en_US.UTF-8", JINGSHU_TEST_USER_DATA: directory },
    stdio: ["ignore", "ignore", "pipe"],
  });
  let spawnError;
  const exited = new Promise(resolve => {
    child.once("exit", resolve);
    child.once("error", error => { spawnError = error; resolve(); });
  });
  let output = "";
  child.stderr.on("data", chunk => { output += chunk.toString(); });
  async function endpoint(pattern) {
    for (let attempt = 0; attempt < 200; attempt++) {
      const match = output.match(pattern);
      if (match) return match[1];
      if (spawnError) throw spawnError;
      if (child.exitCode !== null || child.signalCode !== null) break;
      await delay(50);
    }
    throw new Error("打包应用未提供测试调试连接");
  }
  let socket;
  let browser;
  function kill() {
    if (child.pid && child.exitCode === null && child.signalCode === null) {
      try { process.kill(-child.pid, "SIGKILL"); } catch (error) { if (error.code !== "ESRCH") throw error; }
    }
  }
  try {
    socket = new WebSocket(await endpoint(/Debugger listening on (ws:\/\/[^\s]+)/));
    await bounded(once(socket, "open"), "调试连接");
    let sequence = 0;
    const pending = new Map();
    const events = new Map();
    const scripts = new Map();
    events.set("Debugger.scriptParsed", script => scripts.set(script.scriptId, script.url));
    function rejectPending() {
      for (const request of pending.values()) request.reject(new Error("测试调试连接已断开"));
      pending.clear();
    }
    socket.addEventListener("close", rejectPending);
    socket.addEventListener("error", rejectPending);
    socket.addEventListener("message", event => {
      const message = JSON.parse(event.data);
      if (message.id) {
        const request = pending.get(message.id);
        pending.delete(message.id);
        if (message.error) request?.reject(new Error(message.error.message));
        else request?.resolve(message.result);
      } else events.get(message.method)?.(message.params);
    });
    async function send(method, params = {}) {
      const id = ++sequence;
      const result = new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
      socket.send(JSON.stringify({ id, method, params }));
      return bounded(result, method);
    }
    async function expression(source) {
      // 入口暂停时不能等待微任务；这里仅执行同步的隔离与窗口操作。
      const result = await send("Runtime.evaluate", { expression: source, returnByValue: true, awaitPromise: false });
      assert.equal(result.exceptionDetails, undefined, "主进程测试表达式执行成功");
      return result.result.value;
    }
    const evaluate = (fn, argument) => expression(`(${fn.toString()})(process.getBuiltinModule('module').createRequire(process.execPath)('electron'), ${JSON.stringify(argument) ?? "undefined"})`);
    await send("Runtime.enable");
    await send("Debugger.enable");
    const paused = new Promise(resolve => events.set("Debugger.paused", resolve));
    await send("Runtime.runIfWaitingForDebugger");
    const pause = await bounded(paused, "应用入口暂停");
    assert.equal(pause.reason, "Break on start");
    // ESM 先执行入口的首个依赖 window.js；它的顶层仅定义函数，早于主入口读取设置。
    assert.match(scripts.get(pause.callFrames[0].location.scriptId), /app\.asar\/dist-electron\/(?:window|main)\.js$/);
    const fixture = await readFile(new URL("../smoke/isolated-app.cjs", import.meta.url), "utf8");
    await expression(`(() => { const require = process.getBuiltinModule('module').createRequire(process.execPath); ${fixture}\n })()`);
    assert.equal(await evaluate(({ app }) => app.getPath("userData")), directory);
    assert.equal(await evaluate(({ app }) => app.getPath("sessionData")), directory);
    assert.equal(await evaluate(({ app }) => app.isPackaged), true);
    assert.equal(await evaluate(({ app }) => app.getAppPath()), join(appPath, "Contents/Resources/app.asar"));
    const isolation = JSON.parse(await readFile(join(directory, "isolation.json"), "utf8"));
    assert.deepEqual(isolation, { directory, mockEncryption: true });
    await send("Debugger.resume");
    browser = await chromium.connectOverCDP(await endpoint(/DevTools listening on (ws:\/\/[^\s]+)/), { timeout: 10000 });
    const context = browser.contexts()[0];
    const page = context.pages()[0] ?? await context.waitForEvent("page", { timeout: 10000 });
    await page.getByText("本地服务已连接", { exact: false }).waitFor({ timeout: 10000 });
    async function finish(fn) {
      try {
        if (child.exitCode === null && child.signalCode === null) await evaluate(fn);
        socket.close();
        await bounded(exited, "应用退出");
      } finally {
        socket.close();
        kill();
        await bounded(exited, "测试进程清理");
        await browser.close();
      }
    }
    return {
      page, evaluate, pid: child.pid,
      async close() {
        await finish(({ app }) => { app.quit(); });
      },
      async closeWindow() {
        await finish(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
      },
    };
  } catch (error) {
    // 隔离失败绝不恢复入口；只结束本测试创建的进程组。
    socket?.close();
    kill();
    await bounded(exited, "失败进程清理");
    await browser?.close();
    throw error;
  }
}

export function packagedBackend(parentPid) {
  const rows = execFileSync("ps", ["-axo", "pid,ppid,comm"], { encoding: "utf8" })
    .split("\n").map(line => line.trim().split(/\s+/));
  const parents = new Set([parentPid]);
  // PyInstaller 单文件有引导器和实际服务两个进程，端口在后者。
  for (let depth = 0; depth < 3; depth++) {
    for (const row of rows) {
      if (!parents.has(Number(row[1])) || !row.slice(2).join(" ").endsWith("jingshu-server")) continue;
      const pid = Number(row[0]);
      parents.add(pid);
      try {
        const sockets = execFileSync("lsof", ["-nP", "-a", "-p", String(pid), "-iTCP", "-sTCP:LISTEN", "-Fn"],
          { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] });
        const port = sockets.match(/n127\.0\.0\.1:(\d+)/)?.[1];
        if (port) return { pid, port: Number(port), processes: [...parents].filter(id => id !== parentPid) };
      } catch { /* 引导器本身不监听端口。 */ }
    }
  }
  assert.fail("打包版应运行自己的随包后端");
}
