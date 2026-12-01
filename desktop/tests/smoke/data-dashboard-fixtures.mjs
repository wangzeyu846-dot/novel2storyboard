import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { cp, lstat, mkdir, mkdtemp, readFile, readdir, realpath, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";
import { localModelConfig } from "../packaging/local-model.mjs";
import { isolatedEnvironment } from "./isolated-environment.mjs";

const desktop = fileURLToPath(new URL("../..", import.meta.url));
const repository = dirname(desktop);
const python = join(repository, ".venv/bin/python");
const approvedEvaluation = join(repository, "docs/eval");
const resultDirectory = join(desktop, "test-results/data-dashboard-bridge");
const seedHelper = fileURLToPath(new URL("./dashboard_seed.py", import.meta.url));

async function fingerprintTree(path) {
  const info = await lstat(path, { bigint: true }).catch(error => {
    if (error.code !== "ENOENT") throw error;
    return null;
  });
  if (info === null) return { kind: "absent" };
  const attributes = { mode: Number(info.mode), modified: info.mtimeNs.toString() };
  if (info.isFile()) return {
    kind: "file", ...attributes, sha256: createHash("sha256").update(await readFile(path)).digest("hex"),
  };
  assert.ok(info.isDirectory(), "隔离统计证据只允许普通文件与目录");
  const children = [];
  for (const name of (await readdir(path)).sort()) children.push([name, await fingerprintTree(join(path, name))]);
  return { kind: "directory", ...attributes, children };
}

async function withoutDashboardMethods(preload) {
  const source = await readFile(preload, "utf8");
  const original = 'contextBridge.exposeInMainWorld("jingshu", api);';
  assert.equal(source.split(original).length, 2, "复制的预加载只有一个对外接口声明");
  // 只在测试副本中模拟尚未提供的方法，其余预加载逻辑仍走正式实现。
  await writeFile(preload, source.replace(original,
    'const { getDashboard, getEvaluationDashboard, ...legacyApi } = api;\ncontextBridge.exposeInMainWorld("jingshu", legacyApi);'));
}

async function prepareLayout(root, variant) {
  const app = join(root, "desktop");
  const evaluation = join(root, "docs/eval");
  const example = join(app, "packaging/examples/webnovel");
  const home = join(root, "home");
  const temporary = join(root, "temporary");
  const output = join(root, "outputs");
  const session = join(root, "chromium");
  const logs = join(root, "chromium-logs");
  const configureSession = join(root, "dashboard-session.cjs");
  const launchPython = join(root, ".venv/bin/python");
  await Promise.all([app, evaluation, example, home, temporary, output, session, logs, dirname(launchPython)]
    .map(path => mkdir(path, { recursive: true })));
  const metadata = JSON.parse(await readFile(join(desktop, "package.json"), "utf8"));
  const { name, main, type, version, productName } = metadata;
  const escapedPython = `'${python.replaceAll("'", "'\\''")}'`;
  await Promise.all([
    writeFile(join(app, "package.json"), JSON.stringify({ name, main, type, version, productName })),
    writeFile(launchPython, `#!/bin/sh\nexec ${escapedPython} -B "$@"\n`, { mode: 0o700 }),
    writeFile(configureSession, `if (process.versions.electron && process.type === "browser") {
  const { app } = require("electron");
  app.setPath("sessionData", ${JSON.stringify(session)});
  app.setAppLogsPath(${JSON.stringify(logs)});
}\n`),
    cp(join(desktop, "dist-electron"), join(app, "dist-electron"), { recursive: true }),
    cp(join(desktop, "dist"), join(app, "dist"), { recursive: true }),
    cp(join(desktop, "packaging/examples/webnovel"), example, { recursive: true }),
    cp(join(approvedEvaluation, "report.md"), join(evaluation, "report.md")),
  ]);
  if (variant === "legacy") await withoutDashboardMethods(join(app, "dist-electron/preload.cjs"));
  return { app, evaluation, example, home, temporary, output, session, configureSession };
}

function launchEnvironment(isolated, layout) {
  const retained = ["PATH", "LANG", "LC_ALL", "LC_CTYPE"];
  const env = Object.fromEntries(retained.filter(key => typeof isolated.env[key] === "string")
    .map(key => [key, isolated.env[key]]));
  return { ...env, HOME: layout.home, TMPDIR: layout.temporary, JINGSHU_TEST_USER_DATA: isolated.directory };
}

function seedDashboard(directory, evaluation, env) {
  const stdout = execFileSync(python, ["-B", seedHelper, directory, evaluation], {
    cwd: directory, timeout: 30_000, encoding: "utf8",
    env: { PATH: env.PATH, HOME: env.HOME, TMPDIR: env.TMPDIR, PYTHONPATH: join(repository, "src") },
  });
  return JSON.parse(stdout);
}

async function waitForDashboardNavigation(page) {
  await page.getByRole("button", { name: "数据看板", exact: true }).click();
  await page.getByRole("region", { name: "作品数据", exact: true }).waitFor();
}

export async function openDashboardIntegration({ variant = "normal", theme = "light" } = {}) {
  assert.ok(["normal", "legacy", "badEvaluation", "missingEvaluation"].includes(variant));
  assert.ok(["light", "dark"].includes(theme));
  const isolated = await isolatedEnvironment();
  const layoutRoot = await mkdtemp(join(tmpdir(), "jingshu-dashboard-app-"));
  const modelRequests = [];
  const trap = createServer((request, response) => {
    modelRequests.push({ method: request.method, path: request.url });
    response.writeHead(503).end();
  });
  let application;
  async function close() {
    try { await application?.close(); } finally {
      trap.closeAllConnections();
      if (trap.listening) await new Promise((resolve, reject) => trap.close(error => error ? reject(error) : resolve()));
      await Promise.all([isolated.dispose(), rm(layoutRoot, { recursive: true, force: true })]);
    }
  }
  try {
    const directory = await realpath(isolated.directory);
    const root = await realpath(layoutRoot);
    const layout = await prepareLayout(root, variant);
    const env = launchEnvironment(isolated, layout);
    env.JINGSHU_TEST_USER_DATA = directory;
    trap.listen(0, "127.0.0.1");
    await once(trap, "listening");
    const config = localModelConfig(await readFile(join(repository, "n2s.example.toml"), "utf8"),
      `http://127.0.0.1:${trap.address().port}/v1`);
    await Promise.all([
      writeFile(join(root, "n2s.example.toml"), config),
      writeFile(join(directory, "n2s.toml"), config),
      writeFile(join(directory, "appearance.json"), JSON.stringify({ theme })),
    ]);
    const seed = seedDashboard(directory, layout.evaluation, env);
    const summary = join(layout.evaluation, "dashboard-summary.json");
    if (variant === "badEvaluation") await writeFile(summary, '{"schemaVersion":');
    if (variant === "missingEvaluation") await rm(summary);
    const roots = {
      directory, index: join(directory, "projects.json"), projectDirectory: join(directory, "projects"),
      observations: join(directory, "observations"), example: layout.example, evaluation: layout.evaluation,
    };
    async function fingerprint() {
      // Chromium 缓存单独放置。外观可有意改动，已知浏览器锁也不属于统计资料。
      const ignored = new Set(["appearance.json", "SingletonCookie", "SingletonLock", "SingletonSocket"]);
      const entries = (await readdir(directory)).sort().filter(name => !ignored.has(name));
      const paths = { index: roots.index, projects: roots.projectDirectory, example: roots.example,
        observations: roots.observations, evaluation: roots.evaluation,
        config: join(directory, "n2s.toml"), secrets: join(directory, "secrets") };
      const known = new Set(Object.values(paths));
      const additionalPaths = entries.map(name => join(directory, name)).filter(path => !known.has(path));
      const tree = Object.fromEntries(await Promise.all(Object.entries(paths)
        .map(async ([name, path]) => [name, await fingerprintTree(path)])));
      const additional = await Promise.all(additionalPaths.map(async path =>
        [path.slice(directory.length + 1), await fingerprintTree(path)]));
      return { ...tree, applicationData: { entries, additional } };
    }
    await mkdir(resultDirectory, { recursive: true });
    const evidence = await mkdtemp(join(resultDirectory, `${variant}-${theme}-`));
    application = await electron.launch({
      args: [...isolated.args.slice(0, 2), "-r", layout.configureSession, layout.app,
        `--evaluation-resource-root=${layout.evaluation}`],
      env, timeout: 15_000,
    });
    assert.equal(await application.evaluate(({ app }) => app.getPath("userData")), directory);
    assert.equal(await application.evaluate(({ app }) => app.getAppPath()), layout.app);
    assert.equal(await application.evaluate(({ app }) => app.getPath("sessionData")), layout.session);
    const page = await application.firstWindow();
    const waitReady = () => page.getByText("本地服务已连接", { exact: false }).first().waitFor({ timeout: 15_000 });
    const waitTheme = requested => page.waitForFunction(value => document.documentElement.dataset.theme === value, requested);
    await waitReady();
    await waitTheme(theme);
    const before = await fingerprint();
    assert.ok(before.observations.children?.length, "只读基线必须包含预置的独立观察记录目录");
    const goToDashboard = () => waitForDashboardNavigation(page);
    async function setTheme(requested) {
      assert.ok(["light", "dark"].includes(requested));
      const inDashboard = await page.getByRole("region", { name: "作品数据", exact: true }).isVisible();
      assert.equal(await page.evaluate(value => window.jingshu.setAppearance(value), requested), requested);
      await page.reload();
      await waitReady();
      await waitTheme(requested);
      if (inDashboard) await goToDashboard();
    }
    return { ...seed, seed, application, page, directory, roots, evidence, output: layout.output,
      modelRequests, before, close, goToDashboard, setTheme, fingerprint };
  } catch (error) {
    await close();
    throw error;
  }
}
