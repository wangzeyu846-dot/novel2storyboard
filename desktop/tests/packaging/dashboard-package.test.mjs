import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdir, mkdtemp, readFile, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { extractFile } from "@electron/asar";
import { openPackage } from "./isolated-package.mjs";

const packaged = process.env.JINGSHU_PACKAGED_APP
  ?? fileURLToPath(new URL("../../release/mac-arm64/镜书.app", import.meta.url));
const approved = new URL("../../../docs/eval/dashboard-summary.json", import.meta.url);
const timeout = 8000;

async function sandbox(t) {
  const root = await realpath(await mkdtemp(join(tmpdir(), "镜书看板包兼容-")));
  t.after(() => rm(root, { recursive: true, force: true }));
  return root;
}

async function dashboard(page) {
  await page.getByRole("button", { name: "数据看板", exact: true }).click();
  return page.getByRole("region", { name: "评测数据", exact: true });
}

async function expectExample(page) {
  await page.getByLabel("选择作品", { exact: true }).selectOption("example-webnovel", { timeout });
  await page.getByText("当前为只读内置示例", { exact: true }).waitFor({ timeout });
  await page.getByRole("heading", { name: "当前快照", exact: true }).waitFor({ timeout });
}

test("原样包无密钥可用随包后端读取固定评测快照和作品", { timeout: 30000 }, async t => {
  const source = await readFile(approved);
  const snapshot = await readFile(join(packaged, "Contents/Resources/reports/dashboard-summary.json"));
  assert.deepEqual(snapshot, source);
  const app = await openPackage(packaged, await sandbox(t));
  try {
    const region = await dashboard(app.page);
    await expectExample(app.page);
    const groups = region.locator("details.evaluation-group");
    await groups.first().waitFor({ timeout });
    const expectedGroups = JSON.parse(source).groups.length;
    assert.ok(expectedGroups > 0);
    assert.equal(await groups.count(), expectedGroups);
  } finally { await app.close(); }
});

for (const variant of ["缺少", "损坏"]) {
  test(`隔离包副本${variant}评测快照时，作品和报告可读，资源保持原状`, { timeout: 30000 }, async t => {
    const root = await sandbox(t);
    const copy = join(root, "镜书.app");
    execFileSync("/usr/bin/ditto", [packaged, copy]);
    const summary = join(copy, "Contents/Resources/reports/dashboard-summary.json");
    assert.deepEqual(await readFile(summary), await readFile(approved));
    const broken = '{"schemaVersion":';
    if (variant === "缺少") await rm(summary);
    else await writeFile(summary, broken);
    const data = join(root, "隔离书架");
    await mkdir(data);
    const app = await openPackage(copy, data);
    try {
      const region = await dashboard(app.page);
      await expectExample(app.page);
      await region.getByRole("heading", { name: "评测数据暂不可用", exact: true }).waitFor({ timeout });
      assert.equal(await region.locator(".evaluation-group").count(), 0);
      await app.page.getByRole("button", { name: "评测报告", exact: true }).click();
      await app.page.getByRole("heading", { name: "本报告目录", exact: true }).waitFor({ timeout });
    } finally { await app.close(); }
    if (variant === "缺少") await assert.rejects(readFile(summary), { code: "ENOENT" });
    else assert.equal(await readFile(summary, "utf8"), broken);
  });
}

test("包内正式页面遇到旧预加载的两项看板方法缺失时明确降级", { timeout: 30000 }, async t => {
  const root = await sandbox(t);
  const archive = join(packaged, "Contents/Resources/app.asar");
  const source = extractFile(archive, "dist-electron/preload.cjs").toString("utf8");
  const expose = 'contextBridge.exposeInMainWorld("jingshu", api);';
  assert.equal(source.split(expose).length, 2);
  const preload = join(root, "旧能力预加载.cjs");
  await writeFile(preload, source.replace(expose,
    'const { getDashboard, getEvaluationDashboard, ...legacy } = api;\ncontextBridge.exposeInMainWorld("jingshu", legacy);'));
  const app = await openPackage(packaged, root);
  try {
    // 同一包的另一个沙箱窗口加载正式页面；兼容性预加载仅放临时目录。
    const loaded = app.page.context().waitForEvent("page", { timeout });
    const files = { preload, html: join(archive, "dist/index.html") };
    await app.evaluate(({ BrowserWindow }, { preload, html }) => {
      const window = new BrowserWindow({
        width: 1360, height: 880,
        webPreferences: { preload, contextIsolation: true, sandbox: true, nodeIntegration: false },
      });
      void window.loadFile(html);
    }, files);
    const page = await loaded;
    await page.getByRole("button", { name: "数据看板", exact: true }).waitFor({ timeout });
    const methods = page => page.evaluate(() => Object.keys(window.jingshu).sort());
    const current = await methods(app.page);
    assert.ok(current.includes("getDashboard") && current.includes("getEvaluationDashboard"));
    assert.deepEqual(await methods(page), current.filter(key => !["getDashboard", "getEvaluationDashboard"].includes(key)));
    const region = await dashboard(page);
    const works = page.getByRole("region", { name: "作品数据", exact: true });
    await works.getByRole("heading", { name: "作品数据暂不可用", exact: true }).waitFor({ timeout });
    // 显式选择全部作品，作品区可独立验证缺方法，不依赖此兼容窗口的书架读取权限。
    await page.getByRole("button", { name: "全部作品", exact: true }).click();
    for (const [area, title] of [[works, "作品数据暂不可用"], [region, "评测数据暂不可用"]]) {
      await area.getByRole("heading", { name: title, exact: true }).waitFor({ timeout });
      await area.getByText("暂不可用：当前应用尚未接通数据看板接口。", { exact: true }).waitFor({ timeout });
    }
    assert.equal(await page.locator(".dashboard-metric-card, .evaluation-group").count(), 0);
  } finally { await app.close(); }
});
