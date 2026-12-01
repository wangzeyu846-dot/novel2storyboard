import { once } from "node:events";
import { createServer } from "node:http";
import { mkdtemp, readFile, realpath, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { openPackage } from "./isolated-package.mjs";
import { localModelConfig } from "./local-model.mjs";
import { immutableSnapshot, repository, runPython } from "../smoke/m4-fixtures.mjs";

export async function openM4Package(appPath) {
  const directory = await realpath(await mkdtemp(join(tmpdir(), "jingshu-m4-package-")));
  const output = await realpath(await mkdtemp(join(tmpdir(), "jingshu-m4-saved-")));
  const resources = join(appPath, "Contents/Resources");
  const example = join(resources, "examples/webnovel");
  const modelRequests = [];
  const trap = createServer((req, res) => { modelRequests.push(req.url); res.writeHead(503).end(); });
  trap.listen(0, "127.0.0.1"); await once(trap, "listening");
  let application;
  async function close() {
    try { await application?.close(); } finally {
      trap.closeAllConnections(); await new Promise(resolve => trap.close(resolve));
      await rm(directory, { recursive:true, force:true }); await rm(output, { recursive:true, force:true });
    }
  }
  try {
    await writeFile(join(directory, "n2s.toml"), localModelConfig(await readFile(join(resources, "n2s.example.toml"), "utf8"),
      `http://127.0.0.1:${trap.address().port}/v1`));
    // 宿主 Python 仅准备公开夹具；正式运行始终使用原样包的内置后端。
    const seed = runPython("m4_seed.py", [directory]);
    const before = await immutableSnapshot(directory, example);
    application = await openPackage(appPath, directory);
    await application.evaluate(({ app, shell }) => {
      app.m4RevealRequests = []; shell.showItemInFolder = path => { app.m4RevealRequests.push(path); };
    });
    return { ...seed, application, page:application.page, directory, output, modelRequests, before, example,
      reportSource:join(resources, "reports/report.md"), evidence:join(repository, "desktop/test-results/m4-package"), close };
  } catch (error) { await close(); throw error; }
}
