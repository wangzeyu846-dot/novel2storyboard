import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { backendAddress, assertPortClosed } from "./backend-helpers.mjs";
import { isolatedEnvironment } from "./isolated-environment.mjs";

function exists(pid) {
  try { process.kill(pid, 0); return true; }
  catch (error) { if (error.code === "ESRCH") return false; throw error; }
}

test("中断真实开发脚本后 Electron 和后端端口均退出", { timeout: 20000 }, async () => {
  // npm 与终端都会转发中断信号，必须覆盖真实的终端链路。
  const isolated = await isolatedEnvironment();
  const driver = spawn("npm", ["run", "dev"], {
    cwd: fileURLToPath(new URL("../..", import.meta.url)),
    stdio: ["pipe", "pipe", "pipe"],
    detached: true,
    env: isolated.env,
  });
  let desktopPid;
  try {
    const deadline = Date.now() + 10000;
    while (!desktopPid && Date.now() < deadline) {
      const lines = execFileSync("ps", ["-axo", "pid,ppid,comm"], { encoding: "utf8" });
      const processes = lines.split("\n").map(line => line.trim().split(/\s+/));
      const descendants = new Set([driver.pid]);
      for (let level = 0; level < 4; level++) {
        for (const fields of processes) {
          if (descendants.has(Number(fields[1]))) descendants.add(Number(fields[0]));
        }
      }
      const child = processes.find(fields => descendants.has(Number(fields[0]))
        && fields.slice(2).join(" ").endsWith("/MacOS/Electron"));
      desktopPid = child ? Number(child[0]) : undefined;
      if (!desktopPid) await delay(50);
    }
    assert.ok(desktopPid, "开发脚本应已启动自己的 Electron 子进程");
    const backend = await backendAddress(desktopPid);
    assert.deepEqual(JSON.parse(await readFile(join(isolated.directory, "isolation.json"), "utf8")),
      { directory: isolated.directory, mockEncryption: true });
    const exited = once(driver, "exit");
    process.kill(-driver.pid, "SIGINT");
    await exited;
    const deadlineAfterExit = Date.now() + 1500;
    while (exists(desktopPid) && Date.now() < deadlineAfterExit) await delay(25);
    assert.equal(exists(desktopPid), false, "开发脚本退出后 Electron 不应残留");
    await assertPortClosed(backend.port);
  } finally {
    driver.kill("SIGKILL");
    if (desktopPid && exists(desktopPid)) process.kill(-desktopPid, "SIGKILL");
    await isolated.dispose();
  }
});
