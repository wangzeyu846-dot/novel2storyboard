// 独立运行：node tests/packaging/dashboard-acceptance.mjs 原样应用路径 新证据目录
import assert from "node:assert/strict";
import { once } from "node:events";
import { createHash } from "node:crypto";
import { createServer } from "node:http";
import { lstat, mkdir, mkdtemp, readFile, readdir, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { repository, runPython } from "../smoke/m4-fixtures.mjs";
import { openPackage, packagedBackend } from "./isolated-package.mjs";
import { localModelConfig } from "./local-model.mjs";
import { inspectTheme, inspectReopen } from "./dashboard-page-steps.mjs";
import { checkOfflineExport } from "./dashboard-offline-export.mjs";

const [applicationPath, evidencePath] = process.argv.slice(2);
assert.ok(applicationPath && evidencePath, "请同时传入只读挂载后复制的原样应用和本次证据目录");
const resources = join(resolve(applicationPath), "Contents/Resources");
assert.deepEqual(await readFile(join(resources, "reports/dashboard-summary.json")),
  await readFile(join(repository, "docs/eval/dashboard-summary.json")), "原样包应收录完整的批准快照");

const evidence = resolve(evidencePath);
await mkdir(evidence, { recursive: true });
assert.deepEqual(await readdir(evidence), [], "请使用新的证据目录，以保留旧结果");
const scratch = await realpath(await mkdtemp(join(tmpdir(), "jingshu-dashboard-package-")));
const data = join(scratch, "书架");
await mkdir(data);
const requests = [];
const trap = createServer((request, response) => {
  requests.push({ method: request.method });
  response.writeHead(503).end();
});
const results = [];
const processes = [];
let application;
let failure;
let before;
let readsUnchanged = false;
const writeJSON = (file, payload) => writeFile(join(evidence, file), JSON.stringify(payload, null, 2));

async function tree(path) {
  const st = await lstat(path, { bigint: true });
  assert.ok(st.isFile() || st.isDirectory(), "只允许隔离目录和包内业务资源里的常规条目");
  if (st.isFile()) {
    return { type: "file", bytes: Number(st.size), mtimeNs: String(st.mtimeNs),
      sha256: createHash("sha256").update(await readFile(path)).digest("hex") };
  }
  const entries = {};
  for (const name of (await readdir(path)).sort()) entries[name] = await tree(join(path, name));
  return { type: "directory", entries };
}
function fingerprint() {
  // 原生 Chromium 会写会话缓存；这里只审计统计业务输入和原样包的示例与两份报告。
  const paths = { projects: join(data, "projects"), index: join(data, "projects.json"),
    observations: join(data, "observations"), config: join(data, "n2s.toml"),
    example: join(resources, "examples/webnovel"), reports: join(resources, "reports") };
  return Promise.all(Object.entries(paths).map(async ([label, path]) => [label, await tree(path)])).then(Object.fromEntries);
}

async function record(number, expected, actual, screenshots, theme = "") {
  results.push({ number, theme, expected, actual, screenshots, passed: true });
  await writeJSON("结果.json", { results, modelRequests: requests.length, processes });
  console.log("已核对", number, theme, actual);
}

async function launch() {
  application = await openPackage(resolve(applicationPath), data);
  application.page.setDefaultTimeout(12000);
  const packaged = packagedBackend(application.pid);
  processes.push({ desktop: application.pid, backend: packaged.pid });
}

try {
  trap.listen(0, "127.0.0.1");
  await once(trap, "listening");
  await writeFile(join(data, "n2s.toml"), localModelConfig(await readFile(join(resources, "n2s.example.toml"), "utf8"),
    `http://127.0.0.1:${trap.address().port}/v1`));
  // 新评测夹具写临时目录；原样包始终读取自己固定的 66 组随附快照。
  const seed = runPython("dashboard_seed.py", [data, join(scratch, "未用于验收的临时评测")]);
  before = await fingerprint();
  await writeJSON("隔离业务指纹-读取前.json", before);
  await launch();
  for (const theme of ["浅色", "深色"]) await inspectTheme(application.page, evidence, seed, theme, record);
  await inspectReopen({
    page: () => application.page,
    async reopen() {
      await application.closeWindow();
      application = undefined;
      await launch();
      assert.notEqual(processes[0].desktop, processes[1].desktop);
    },
  }, evidence, seed, record);
  const lastStep = await checkOfflineExport(application.page, { evidence, application, seed });
  await writeJSON("第八步独立核验.json", lastStep);
  await record(8, "渲染器断网时仍能浏览随包看板与原报告，通过原生对话框导出并验证原样 ZIP",
    lastStep.actual, lastStep.screenshots, "深色");
} catch (error) {
  failure = error;
  if (application) await application.page.screenshot({ path: join(evidence, "停点.png"), timeout: 3000 }).catch(() => {});
} finally {
  try {
    if (application) await application.close();
    if (before) {
      const after = await fingerprint();
      await writeJSON("隔离业务指纹-读取后.json", after);
      assert.deepEqual(before, after, "隔离业务输入在读取、重开和导出后应一致");
      readsUnchanged = true;
    }
    assert.deepEqual(requests, [], "本地拒绝服务应收到零次模型请求");
  } catch (error) {
    failure = failure ? new AggregateError([failure, error], "页面与结束核验均有异常") : error;
  } finally {
    trap.closeAllConnections();
    if (trap.listening) await new Promise(resolveClose => trap.close(resolveClose));
  }
  const completed = !failure && new Set(results.map(item => item.number)).size === 8;
  await writeJSON("结果.json", { completed, results, processes, unchanged: readsUnchanged,
    modelRequests: requests.length, actualCostYuan: 0, failure: failure?.stack });
  const lines = ["| 步骤 | 预期 | 实际 | 是否通过 | 截图 |", "|---|---|---|---|---|"];
  for (let number = 1; number <= 8; number++) {
    const rows = results.filter(r => r.number === number);
    const expectedRuns = number <= 6 ? 2 : 1;
    lines.push(`| ${number} | ${rows[0]?.expected ?? "见验收清单"} | ${rows.map(r => r.theme + "：" + r.actual).join("<br>") || "尚无完整实测记录"} | ${rows.length === expectedRuns ? "通过" : "未完成"} | ${rows.flatMap(r => r.screenshots).map(name => "[" + name + "](" + name + ")").join(" ")} |`);
  }
  lines.push("", `隔离业务指纹一致：${readsUnchanged}；本地模型地址请求 ${requests.length} 次；费用 0 元。网络重试沿用预制虚构汇总。离线指渲染器模拟断网，未断开整机网络。`);
  if (failure) lines.push("", "停点：" + failure.message);
  await writeFile(join(evidence, "结果表.md"), lines.join("\n") + "\n");
  if (completed) await rm(scratch, { recursive: true, force: true });
  else console.error("当前隔离夹具保留在", scratch);
}
if (failure) throw failure;
