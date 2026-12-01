import { once } from "node:events";
import { fileURLToPath } from "node:url";
import electron from "electron";
import { createServer } from "vite";
import { forceStopChildren, startChild, stopChildren } from "./processes.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const children = new Set();
let server;
let stopping = false;

async function shutdown(code) {
  if (stopping) return;
  stopping = true;
  try {
    await stopChildren(children);
    await server?.close();
  } finally {
    process.exit(code);
  }
}

// npm 与终端可能重复转发信号，清理期间仍需保留监听，避免第二次直接结束父进程。
process.on("SIGINT", () => void shutdown(0));
process.on("SIGTERM", () => void shutdown(0));
// Vite 也会响应退出信号；即使它先结束 Node，也不能留下独立的 Electron 进程组。
process.once("exit", () => forceStopChildren(children));

try {
  const compiler = startChild(children, process.execPath, [
    fileURLToPath(new URL("../node_modules/typescript/bin/tsc", import.meta.url)),
    "-p", "tsconfig.electron.json",
  ], { cwd: root });
  const [compileCode] = await once(compiler, "close");
  children.delete(compiler);
  if (compileCode !== 0) throw new Error("桌面主进程编译失败");

  server = await createServer({ root });
  // listen 完成后才启动窗口，避免固定等待时间导致偶发白屏。
  await server.listen();
  const address = server.httpServer?.address();
  if (!address || typeof address === "string") throw new Error("界面开发服务没有就绪");
  const url = `http://127.0.0.1:${address.port}`;
  console.log(`镜书界面开发服务已就绪：${url}`);

  const env = { ...process.env, JINGSHU_DEV_URL: url };
  // 编辑器可能自身由 Electron 运行，这个变量会让子应用变成 Node 命令行。
  delete env.ELECTRON_RUN_AS_NODE;
  const evaluationRoot = fileURLToPath(new URL("../../docs/eval", import.meta.url));
  const desktop = startChild(children, electron, [
    root, `--evaluation-resource-root=${evaluationRoot}`,
  ], { cwd: root, env });
  const [code, signal] = await once(desktop, "close");
  if (signal) console.error("镜书窗口进程意外中断，正在清理开发服务");
  await shutdown(code ?? 1);
} catch (error) {
  if (!stopping) console.error(`镜书开发启动失败：${error.message}`);
  await shutdown(1);
}
