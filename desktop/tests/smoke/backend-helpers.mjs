import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { connect } from "node:net";
import { setTimeout as delay } from "node:timers/promises";

export async function backendAddress(parentPid) {
  const deadline = Date.now() + 10000;
  while (Date.now() < deadline) {
    // 仅查询进程关系和监听端口，不读取进程环境或启动令牌。
    const lines = execFileSync("ps", ["-axo", "pid,ppid,comm"], { encoding: "utf8" });
    const fields = lines.split("\n").map(line => line.trim().split(/\s+/));
    const child = fields.find(row => Number(row[1]) === parentPid && /python|jingshu-server/i.test(row.slice(2).join(" ")));
    if (child) {
      const pid = Number(child[0]);
      try {
        const sockets = execFileSync("lsof", ["-nP", "-a", "-p", String(pid), "-iTCP", "-sTCP:LISTEN", "-Fn"], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] });
        const port = sockets.match(/n127\.0\.0\.1:(\d+)/)?.[1];
        if (port) return { pid, port: Number(port) };
      } catch { /* 子进程刚启动时还未监听，继续等待实际监听结果。 */ }
    }
    await delay(40);
  }
  assert.fail("Electron 应启动自己的本地后端并完成监听");
}

export async function assertPortClosed(port) {
  const deadline = Date.now() + 6000;
  while (Date.now() < deadline) {
    const open = await new Promise(resolve => {
      const socket = connect({ host: "127.0.0.1", port });
      socket.once("connect", () => { socket.destroy(); resolve(true); });
      socket.once("error", () => resolve(false));
      socket.setTimeout(500, () => { socket.destroy(); resolve(true); });
    });
    if (!open) return;
    await delay(40);
  }
  assert.fail("应用退出后，本次后端的监听端口应关闭");
}
