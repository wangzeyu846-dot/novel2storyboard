import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { createServer } from "node:http";
import { mkdtemp, realpath, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";
import { isolatedEnvironment } from "./isolated-environment.mjs";
import { localModelConfig } from "../packaging/local-model.mjs";

export const repository = fileURLToPath(new URL("../../../", import.meta.url));
export const example = join(repository, "desktop/packaging/examples/webnovel");
export const evidence = join(repository, "desktop/test-results/m4-bridge");
export const python = join(repository, ".venv/bin/python");
export function m4Environment(source) {
  const names = ["PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "JINGSHU_TEST_USER_DATA"];
  return Object.fromEntries(names.filter(name => typeof source[name] === "string").map(name => [name, source[name]]));
}
export function runPython(script, args) {
  return JSON.parse(execFileSync(python, [join(repository, "desktop/tests/smoke", script), ...args],
    { cwd: repository, encoding: "utf8", timeout: 20000, env: { PATH: process.env.PATH, PYTHONPATH: join(repository, "src") } }));
}
export async function fingerprints(directory) {
  const result = {};
  for (const item of (await readdir(directory, { withFileTypes: true })).sort((a,b) => a.name.localeCompare(b.name))) {
    const path = join(directory, item.name);
    assert.equal(item.isSymbolicLink(), false);
    if (item.isDirectory()) {
      for (const [name, value] of Object.entries(await fingerprints(path))) result[`${item.name}/${name}`] = value;
    } else result[item.name] = createHash("sha256").update(await readFile(path)).digest("hex");
  }
  return result;
}
export async function immutableSnapshot(directory, exampleDirectory = example) {
  return { index: (await readFile(join(directory, "projects.json"))).toString("base64"),
    projects: await fingerprints(join(directory, "projects")), example: await fingerprints(exampleDirectory) };
}
export async function assertUnchanged(context, before) {
  assert.deepEqual(await immutableSnapshot(context.directory, context.example), before, "导出、定位和报告不能改作品、索引、调用记录或示例");
  assert.equal(context.modelRequests.length, 0, "本轮不应产生任何模型 HTTP 请求");
}

export async function openM4Integration({ native = false } = {}) {
  const isolated = await isolatedEnvironment();
  const directory = await realpath(isolated.directory);
  const output = await realpath(await mkdtemp(join(tmpdir(), "jingshu-m4-export-")));
  const modelRequests = [];
  const trap = createServer((req, res) => { modelRequests.push(req.url); res.writeHead(503).end(); });
  trap.listen(0, "127.0.0.1"); await once(trap, "listening");
  let application;
  try {
    const config = localModelConfig(await readFile(join(repository, "n2s.example.toml"), "utf8"), `http://127.0.0.1:${trap.address().port}/v1`);
    await writeFile(join(directory, "n2s.toml"), config);
    const seed = runPython("m4_seed.py", [directory]);
    const before = await immutableSnapshot(directory);
    application = await electron.launch({ args: isolated.args, env: m4Environment(isolated.env), timeout:10000 });
    const page = await application.firstWindow();
    await page.getByText("本地服务已连接", { exact: false }).waitFor({ timeout:15000 });
    if (!native) await application.evaluate(({ app, shell }) => {
      app.m4RevealRequests = [];
      shell.showItemInFolder = path => { app.m4RevealRequests.push(path); };
    });
    return { ...seed, application, page, directory, output, modelRequests, before,
      close: async () => {
        try { await application.close(); } finally {
          trap.closeAllConnections(); await new Promise(resolve => trap.close(resolve));
          await isolated.dispose(); await rm(output, { recursive:true, force:true });
        }
      } };
  } catch (error) {
    await application?.close(); trap.closeAllConnections(); await new Promise(resolve => trap.close(resolve));
    await isolated.dispose(); await rm(output, { recursive:true, force:true }); throw error;
  }
}

export async function selectDestination(context, path, { wait = false } = {}) {
  await context.application.evaluate(({ app, dialog }, { path, wait }) => {
    app.m4DialogCalls = 0; app.m4DialogWaiting = false;
    dialog.showSaveDialog = async () => {
      app.m4DialogCalls++;
      if (wait) { app.m4DialogWaiting = true; await new Promise(resolve => { app.m4ReleaseDialog = resolve; }); }
      return path === null ? { canceled:true } : { canceled:false, filePath:path };
    };
  }, { path, wait });
}
