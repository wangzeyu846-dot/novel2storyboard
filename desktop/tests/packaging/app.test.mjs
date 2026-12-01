import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { copyFile, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { assertPortClosed } from "../smoke/backend-helpers.mjs";
import { openPackage, packagedBackend } from "./isolated-package.mjs";
import { startLocalModel } from "./local-model.mjs";
import { configureM2Model, verifyM2Review } from "../smoke/m2-helpers.mjs";
import { configureM3Model, m3ModelReplies } from "../smoke/m3-fixtures.mjs";
import { verifyM3Review } from "../smoke/m3-helpers.mjs";
import { openM4Package } from "./m4-package.mjs";
import { verifyM4Formats, verifyM4Boundaries } from "../smoke/m4-helpers.mjs";

const appPath = process.env.JINGSHU_PACKAGED_APP ?? fileURLToPath(new URL("../../release/mac-arm64/镜书.app", import.meta.url));

test("M4 原样包无密钥三格式与完整报告，旧能力缺失明确失败", { timeout:90000 }, async () => {
  const context = await openM4Package(appPath);
  try { await verifyM4Formats(context); await verifyM4Boundaries(context); }
  finally { await context.close(); }
});

test("M3 原样安装包免费分镜审核与报价覆盖", { timeout: 60000 }, async () => {
  const directory = await mkdtemp(join(tmpdir(), "镜书 M3免费验收-"));
  let model;
  let application;
  try {
    model = await startLocalModel({ replies: await m3ModelReplies() });
    await configureM3Model(directory, model, join(appPath, "Contents/Resources/n2s.example.toml"));
    application = await openPackage(appPath, directory);
    await verifyM3Review(application.page, directory, model);
  } finally {
    try { await application?.close(); } finally {
      try { await model?.close(); } finally { await rm(directory, { recursive: true, force: true }); }
    }
  }
});

test("M2 原样安装包免费编辑确认，占位拒绝带定位，剧本分镜只报价", { timeout: 45000 }, async () => {
  const directory = await mkdtemp(join(tmpdir(), "镜书 M2免费验收-"));
  const model = await startLocalModel();
  let application;
  try {
    await configureM2Model(directory, model, join(appPath, "Contents/Resources/n2s.example.toml"));
    application = await openPackage(appPath, directory);
    await verifyM2Review(application.page, directory, model);
  } finally {
    try { await application?.close(); } finally {
      await model.close();
      await rm(directory, { recursive: true, force: true });
    }
  }
});

test("打包窗口无密钥浏览真实示例，导入三章后停在审核点 1 报价", { timeout: 45000 }, async t => {
  const directory = await mkdtemp(join(tmpdir(), "镜书 三章验收-"));
  let application;
  try {
    application = await openPackage(appPath, directory);
    const { page } = application;
    const sample = await page.evaluate(() => window.jingshu.openExampleProject());
    assert.equal(sample.ok, true);
    const { projectId, readOnly, spentYuan } = sample.data.project;
    assert.equal(readOnly, true);
    assert.equal(spentYuan, null);
    const [episode, script] = await page.evaluate(id => Promise.all([
      window.jingshu.getEpisodeSnapshot(id, "E01"), window.jingshu.getScriptSnapshot(id, "E01"),
    ]), projectId);
    assert.equal(episode.ok && episode.data.available, true);
    assert.equal(script.ok && script.data.available, true);
    assert.deepEqual(script.data.characterNames, episode.data.characterNames);
    assert.equal(episode.data.characterNames.C01, "沈砚");
    assert.equal(episode.data.characterNames.C00, "路人");
    assert.equal(episode.data.shots.length, 29);
    assert.deepEqual(episode.data.shots.filter(card => card.shot.order === 1).map(card => card.sceneNo), [1, 2, 3]);

    const path = join(directory, "三章验收小说.txt");
    await copyFile(new URL("../../../tests/fixtures/pipeline/novel_3ch.txt", import.meta.url), path);
    // 仅代替原生选文件对话框，后续的文件读取、切章和报价均走正式包内的代码。
    await application.evaluate(({ dialog }, file) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [file] });
    }, path);
    const preview = await page.evaluate(() => window.jingshu.selectNovelFile());
    assert.equal(preview.ok, true);
    assert.equal(preview.data.displayName, "三章验收小说.txt");
    assert.equal(preview.data.chapterCount, 3);
    const defaults = await page.evaluate(() => window.jingshu.getProjectDefaults());
    assert.equal(defaults.ok, true);
    const created = await page.evaluate(input => window.jingshu.createProject(input), {
      name: "三章验收", previewId: preview.data.previewId, parameters: defaults.data,
    });
    assert.equal(created.ok, true);
    const id = created.data.projectId;
    const result = await page.evaluate(id => window.jingshu.estimateProject(id, { action: "run" }), id);
    assert.equal(result.ok, true);
    const quote = result.data;
    assert.equal(quote.scope, "review1");
    assert.equal(quote.canStart, false);
    assert.ok(quote.blockedIssues.some(issue => issue.code === "missing_key"));
    assert.deepEqual([quote.calls, quote.maxCalls], [5, 15]);
    assert.deepEqual(quote.lines.map(line => [line.node, line.calls]), [["n1", 3], ["n2", 1], ["n3", 1]]);
    assert.ok(quote.expectedCostYuan > 0 && quote.maxCostYuan > quote.expectedCostYuan);
    const overview = await page.evaluate(id => window.jingshu.getProjectOverview(id), id);
    assert.equal(overview.ok, true);
    assert.deepEqual(overview.data.parameters, defaults.data);
    assert.equal(overview.data.activeJobId, null);
    assert.equal(overview.data.project.spentYuan, 0);
    t.diagnostic(`三章报价：预计 ${quote.expectedCostYuan} 元 / ${quote.calls} 次，最多 ${quote.maxCostYuan} 元 / ${quote.maxCalls} 次。`);
    for (const line of quote.lines) {
      t.diagnostic(`${line.label}（${line.model}）：预计 ${line.calls} 次，最多 ${line.maxCalls} 次。`);
    }
  } finally {
    await application?.close();
    await rm(directory, { recursive: true, force: true });
  }
});

test("Mac 真实键盘输入的虚构密钥保存完整四位尾号，重开仍一致", { timeout: 45000 }, async () => {
  const directory = await mkdtemp(join(tmpdir(), "镜书键盘 尾号-"));
  let application;
  try {
    application = await openPackage(appPath, directory);
    const { page } = application;
    await page.getByRole("button", { name: "设置", exact: true }).click();
    for (const [provider, name] of [["deepseek", "DeepSeek"], ["qwen", "通义千问"]]) {
      const card = page.getByRole("region", { name, exact: true });
      await card.getByRole("button", { name: "添加", exact: true }).click();
      const input = page.getByLabel(`${name} 密钥`, { exact: true });
      await input.click();
      await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].focus());
      // 从系统发按键，覆盖 fill 会绕过的输入事件；仅向已确认隔离的本次进程输入虚构值。
      execFileSync("/usr/bin/osascript", ["-e", `tell application "System Events"
        tell (first application process whose unix id is ${application.pid})
          set frontmost to true
          keystroke "m0-demo-7391"
        end tell
      end tell`], { timeout: 10000 });
      await page.waitForFunction(id => document.getElementById(id)?.value === "m0-demo-7391", `${provider}-key`);
      assert.equal(await input.inputValue(), "m0-demo-7391");
      await card.getByRole("button", { name: "保存", exact: true }).click();
      await card.getByText("尾号 7391", { exact: true }).waitFor();
      const record = JSON.parse(await readFile(join(directory, "secrets", `${provider}.json`), "utf8"));
      assert.equal(record.lastFour, "7391");
      await input.waitFor({ state: "hidden" });
      await card.getByRole("button", { name: "更换", exact: true }).click();
      assert.equal(await input.inputValue(), "");
      await card.getByRole("button", { name: "取消", exact: true }).click();
    }
    for (const width of [1280, 1360]) {
      await application.evaluate(({ BrowserWindow }, width) => BrowserWindow.getAllWindows()[0].setSize(width, 800), width);
      const tails = await page.locator(".key").evaluateAll(elements => elements.map(element => {
        const box = element.getBoundingClientRect();
        const row = element.closest(".secret-row").getBoundingClientRect();
        return { text: element.textContent, fits: element.scrollWidth <= element.clientWidth
          && box.left >= row.left && box.right <= row.right && box.right <= innerWidth };
      }));
      assert.deepEqual(tails, [{ text: "尾号 7391", fits: true }, { text: "尾号 7391", fits: true }]);
    }
    await application.close();
    application = await openPackage(appPath, directory);
    await application.page.getByRole("button", { name: "设置", exact: true }).click();
    for (const name of ["DeepSeek", "通义千问"]) {
      await application.page.getByRole("region", { name, exact: true })
        .getByText("尾号 7391", { exact: true }).waitFor();
    }
  } finally {
    await application?.close();
    await rm(directory, { recursive: true, force: true });
  }
});

test("打包应用从隔离目录启动，关闭窗口清理随包后端", { timeout: 30000 }, async () => {
  const directory = await mkdtemp(join(tmpdir(), "镜书安装包 验证-"));
  let application;
  try {
    application = await openPackage(appPath, directory);
    await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setSize(1280, 800));
    assert.equal(await application.page.title(), "镜书 · 小说分镜工作台");
    assert.equal(await application.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    const backend = packagedBackend(application.pid);
    await application.closeWindow();
    await assertPortClosed(backend.port);
    for (const pid of backend.processes) assert.throws(() => process.kill(pid, 0));
  } finally {
    await application?.close();
    await rm(directory, { recursive: true, force: true });
  }
});

test("打包设置保存虚构值并清空输入，重启保留主题和尾号，随后移除", { timeout: 45000 }, async () => {
  const directory = await mkdtemp(join(tmpdir(), "镜书安装包 设置-"));
  let application;
  try {
    application = await openPackage(appPath, directory);
    let page = application.page;
    await page.getByRole("button", { name: "设置", exact: true }).click();
    await page.getByRole("button", { name: "浅色", exact: true }).click();
    let card = page.getByRole("region", { name: "DeepSeek", exact: true });
    const fictional = "m0-packaged-fictional-7391";
    await card.getByRole("button", { name: "添加", exact: true }).click();
    await page.getByLabel("DeepSeek 密钥", { exact: true }).fill(fictional);
    await card.getByRole("button", { name: "保存", exact: true }).click();
    await card.getByText(/7391/).waitFor();
    await page.getByLabel("DeepSeek 密钥", { exact: true }).waitFor({ state: "hidden" });
    await card.getByRole("button", { name: "更换", exact: true }).click();
    assert.equal(await page.getByLabel("DeepSeek 密钥", { exact: true }).inputValue(), "");
    await card.getByRole("button", { name: "取消", exact: true }).click();
    assert.ok(!(await readFile(join(directory, "secrets/deepseek.json"), "utf8")).includes(fictional));
    await application.close();
    application = await openPackage(appPath, directory);
    page = application.page;
    await page.waitForFunction(() => document.documentElement.dataset.theme === "light");
    await page.getByRole("button", { name: "设置", exact: true }).click();
    card = page.getByRole("region", { name: "DeepSeek", exact: true });
    await card.getByText(/7391/).waitFor();
    await page.getByLabel("DeepSeek 密钥", { exact: true }).waitFor({ state: "hidden" });
    await card.getByRole("button", { name: "更换", exact: true }).click();
    assert.equal(await page.getByLabel("DeepSeek 密钥", { exact: true }).inputValue(), "");
    await card.getByRole("button", { name: "取消", exact: true }).click();
    await card.getByRole("button", { name: "移除", exact: true }).click();
    const confirmation = card.getByRole("group", { name: "移除 DeepSeek 密钥", exact: true });
    await confirmation.waitFor();
    await confirmation.getByRole("button", { name: "确认移除", exact: true }).click();
    await card.getByText("未设置", { exact: true }).waitFor();
    const backend = packagedBackend(application.pid);
    await application.close();
    await assertPortClosed(backend.port);
  } finally {
    await application?.close();
    await rm(directory, { recursive: true, force: true });
  }
});
