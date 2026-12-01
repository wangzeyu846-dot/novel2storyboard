import assert from "node:assert/strict";
import { test } from "node:test";
import { mkdir, writeFile, readFile, stat } from "node:fs/promises";
import { join } from "node:path";
import { _electron as electron } from "playwright";
import { isolatedEnvironment } from "./isolated-environment.mjs";

test("启动时密文损坏，作者在设置修正后可以直接回到书架", { timeout: 20000 }, async () => {
  const isolated = await isolatedEnvironment();
  let application;
  try {
    const directory = join(isolated.directory, "secrets");
    await mkdir(directory);
    await writeFile(join(directory, "deepseek.json"), "模拟损坏的记录");
    application = await electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });
    const window = await application.firstWindow();
    const before = await window.evaluate(() => window.jingshu.listProjects());
    assert.equal(before.ok, false);
    await window.evaluate(() => window.jingshu.saveSecret("deepseek", "fictional-recovery-3171"));
    const after = await window.evaluate(() => window.jingshu.listProjects());
    assert.equal(after.ok, true, JSON.stringify(after));
    assert.ok(after.data.some(project => project.projectId === "example-webnovel"));
  } finally { await application?.close(); await isolated.dispose(); }
});

test("隔离窗口通过真实 preload 导入小说、保存参数与免费报价", { timeout: 30000 }, async () => {
  const isolated = await isolatedEnvironment();
  const path = join(isolated.directory, "导入小说.txt");
  await writeFile(path, "\uFEFF第一章 雨夜\n沈砚推开门。\n第二章 来信\n桌上放着一封信。");
  const application = await electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });
  try {
    const window = await application.firstWindow();
    // 首屏可以早于后端启动完成，第一次真实读取应等待启动结果。
    const shelf = await window.evaluate(() => window.jingshu.listProjects());
    assert.equal(shelf.ok, true, JSON.stringify(shelf));
    assert.equal(shelf.data.length, 1);
    assert.equal(shelf.data[0].projectId, "example-webnovel");
    assert.equal(shelf.data[0].readOnly, true);
    const example = await window.evaluate(() => Promise.all([
      window.jingshu.openExampleProject(),
      window.jingshu.getProjectOverview("example-webnovel"),
      window.jingshu.getProjectSource("example-webnovel"),
      window.jingshu.getReview1Snapshot("example-webnovel"),
      window.jingshu.getEpisodeSnapshot("example-webnovel", "E01"),
      window.jingshu.getScriptSnapshot("example-webnovel", "E01"),
      window.jingshu.getEpisodeSnapshot("example-webnovel", "E03"),
      window.jingshu.getEpisodeSnapshot("example-webnovel", "E04"),
    ]));
    assert.equal(example.every(result => result.ok), true, JSON.stringify(example.filter(result => !result.ok)));
    assert.equal(example[0].data.project.costSource, "unavailable");
    assert.equal(example[0].data.project.spentYuan, null);
    assert.equal(example[1].data.steps.length, 7);
    assert.equal(example[2].data.chapters.length, 6);
    assert.equal(example[3].data.episodes.length, 12);
    assert.equal(example[4].data.available, true);
    assert.equal(example[4].data.shots[0].trace.approximate, true);
    assert.equal(example[5].data.available, true);
    const { characterNames, shots } = example[4].data;
    assert.equal(characterNames.C00, "路人");
    assert.equal(characterNames.C01, "沈砚");
    assert.deepEqual(example[5].data.characterNames, characterNames);
    assert.deepEqual(shots.filter(card => card.shot.order === 1).map(card => card.sceneNo), [1, 2, 3]);
    assert.ok(example[6].data.shots.some(shot => shot.needsHuman));
    assert.equal(example[7].data.available, false);
    assert.match(example[7].data.message, /示例未收录/);
    await window.evaluate(() => {
      const input = document.createElement("input"); input.type = "file"; input.id = "真实小说导入测试";
      document.body.append(input);
    });
    await window.locator("#真实小说导入测试").setInputFiles(path);
    const preview = await window.evaluate(() => window.jingshu.previewNovelFile(document.querySelector("#真实小说导入测试").files[0]));
    assert.equal(preview.ok, true, JSON.stringify(preview));
    assert.equal(preview.data.displayName, "导入小说.txt");
    assert.equal(preview.data.chapterCount, 2);
    assert.doesNotMatch(JSON.stringify(preview), /\/Users\/|\/private\/|Bearer/);
    const fake = await window.evaluate(() => Promise.all([
      window.jingshu.previewNovelFile("/tmp/伪造.txt"),
      window.jingshu.previewNovelFile(new File(["小说"], "伪造.txt")),
    ]));
    assert.equal(fake.every(item => !item.ok && item.issues[0].code === "invalid_file"), true);
    const defaults = await window.evaluate(() => window.jingshu.getProjectDefaults());
    assert.equal(defaults.ok, true);
    const project = await window.evaluate(({ previewId, parameters }) => window.jingshu.createProject({
      name: "隔离作品", previewId, parameters,
    }), { previewId: preview.data.previewId, parameters: defaults.data });
    assert.equal(project.ok, true, JSON.stringify(project));
    const projectId = project.data.projectId;
    const changed = { ...defaults.data, styleNote: "隔离测试说明" };
    assert.deepEqual(await window.evaluate(({ projectId, changed }) => window.jingshu.updateProjectParameters(projectId, changed), { projectId, changed }),
      { ok: true, data: changed });
    const quote = await window.evaluate(id => window.jingshu.estimateProject(id, { action: "run" }), projectId);
    assert.equal(quote.ok, true, JSON.stringify(quote));
    assert.equal(quote.data.calls, 4);
    assert.equal(quote.data.canStart, false);
    assert.ok(quote.data.blockedIssues.some(issue => issue.code === "missing_key"));
    // 只走免费报价，核对同一窗口内保存、移除密钥均能进入真实 Python 后端。
    const saved = await window.evaluate(() => window.jingshu.saveSecret("deepseek", "fictional-smoke-7391"));
    assert.deepEqual(saved, { configured: true, lastFour: "7391" });
    const withKey = await window.evaluate(id => window.jingshu.estimateProject(id, { action: "run" }), projectId);
    assert.equal(withKey.data.canStart, true);
    assert.equal((await window.evaluate(() => window.jingshu.removeSecret("deepseek"))).configured, false);
    const withoutKey = await window.evaluate(id => window.jingshu.estimateProject(id, { action: "run" }), projectId);
    assert.ok(withoutKey.data.blockedIssues.some(issue => issue.code === "missing_key"));
    const overview = await window.evaluate(id => window.jingshu.getProjectOverview(id), projectId);
    assert.equal(overview.ok, true, JSON.stringify(overview));
    assert.equal(overview.data.steps.length, 7);
    assert.equal(overview.data.canRun, true);
    const emptyReads = await window.evaluate(id => Promise.all([
      window.jingshu.getProjectSource(id), window.jingshu.getReview1Snapshot(id),
      window.jingshu.getEpisodeSnapshot(id, "E01"), window.jingshu.getScriptSnapshot(id, "E01"),
    ]), projectId);
    assert.equal(emptyReads.every(result => result.ok), true, JSON.stringify(emptyReads));
    assert.equal(emptyReads[0].data.chapters.length, 2);
    assert.equal(emptyReads[1].data.chapters.length, 0);
    assert.equal(emptyReads[2].data.available, false);
    assert.equal(emptyReads[3].data.available, false);
    const stream = await window.evaluate(() => new Promise(resolve => {
      const unsubscribe = window.jingshu.watchJob("550e8400-e29b-41d4-a716-446655440001", 0, (...args) => {
        unsubscribe(); resolve(args);
      });
    }));
    assert.equal(stream.length, 1);
    assert.equal(stream[0].kind, "error");
    assert.doesNotMatch(JSON.stringify(stream), /sender|Bearer|127\.0\.0\.1|token/);
    const removed = await window.evaluate(id => window.jingshu.removeProjectFromShelf(id), projectId);
    assert.equal(removed.data.removed, true);
    assert.equal((await stat(join(isolated.directory, "projects", projectId))).isDirectory(), true);
    // 后端使用的是隔离目录及公开模板，没有借用当前用户已有作品。
    assert.ok((await readFile(join(isolated.directory, "projects", projectId, "n2s.toml"), "utf8")).includes("deepseek"));
  } finally { await application.close(); await isolated.dispose(); }
});
