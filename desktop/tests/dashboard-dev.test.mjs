import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { copyFile, mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { promisify } from "node:util";
import { backendCommand } from "../dist-electron/backend.js";

test("开发脚本将本仓评测目录作为一个参数传给 Electron 和 Python", async t => {
  const repo = await realpath(await mkdtemp(join(tmpdir(), "镜书 开发测试-")));
  t.after(() => rm(repo, { recursive: true, force: true }));
  const desktop = join(repo, "desktop");
  const scripts = join(desktop, "scripts");
  await mkdir(scripts, { recursive: true });
  for (const name of ["dev.mjs", "processes.mjs"]) {
    await copyFile(new URL(`../scripts/${name}`, import.meta.url), join(scripts, name));
  }
  // 真实运行开发脚本和子进程传参，编译器、窗口与界面服务器使用隔离替身。
  for (const [name, code] of [
    ["node_modules/typescript/bin/tsc", ""],
    ["node_modules/vite/index.js", "exports.createServer = () => ({ listen() {}, close() {}, httpServer: { address: () => ({port: 1234}) } });"],
    ["node_modules/electron/index.js", "module.exports = process.execPath;"],
    ["index.js", "console.log(JSON.stringify(process.argv.slice(2)));"],
  ]) {
    const file = join(desktop, name);
    await mkdir(dirname(file), { recursive: true });
    await writeFile(file, code);
  }
  const { stdout } = await promisify(execFile)(process.execPath, [join(scripts, "dev.mjs")], {
    cwd: tmpdir(), env: { PATH: "/usr/bin:/bin" }, timeout: 10000,
  });
  const args = JSON.parse(stdout.trim().split("\n").at(-1));
  const resourceRoot = join(repo, "docs", "eval");
  assert.deepEqual(args, [`--evaluation-resource-root=${resourceRoot}`]);
  const command = backendCommand(false, desktop, "/隔离资源", args);
  assert.deepEqual(command.args, ["-m", "novel2storyboard.server", "--watch-stdin",
    "--evaluation-resource-root", resourceRoot]);
});

test("开发模式拒绝未配置或错误目录，打包模式始终只用包内报告目录", () => {
  const desktop = "/隔离仓库/desktop";
  const expected = ["-m", "novel2storyboard.server", "--watch-stdin"];
  const option = "--evaluation-resource-root=";
  for (const args of [undefined, [], [option], [option + "docs/eval"], [option + "/任意路径"]]) {
    assert.deepEqual(backendCommand(false, desktop, "/应用资源", args).args, expected);
  }
  assert.deepEqual(backendCommand(true, desktop, "/应用资源", [option + "/隔离仓库/docs/eval"]), {
    file: "/应用资源/backend/jingshu-server", cwd: "/应用资源", args: ["--watch-stdin", "--evaluation-resource-root", "/应用资源/reports"],
  });
});
