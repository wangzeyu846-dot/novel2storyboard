import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "node:test";
import { _electron as electron } from "playwright";
import { localModelConfig, startLocalModel } from "../packaging/local-model.mjs";
import { isolatedEnvironment } from "./isolated-environment.mjs";

function data(result) {
  assert.ok(result.ok, JSON.stringify(result.issues));
  return result.data;
}

async function quote(page, projectId) {
  return data(await page.evaluate(id => window.jingshu.estimateProject(id, { action: "run" }), projectId));
}

async function start(page, projectId, quoteId, requestId) {
  return data(await page.evaluate(input => window.jingshu.startProjectJob(input),
    { projectId, quoteId, requestId, force: false }));
}

// 通过正式订阅读取回放和终态。即使假模型很快，也要收到每个已保存产物的进度。
async function completedEvents(page, jobId) {
  return page.evaluate(id => new Promise((resolve, reject) => {
    const events = [];
    const timer = setTimeout(() => { unsubscribe(); reject(new Error("等待任务进度超时")); }, 10000);
    const unsubscribe = window.jingshu.watchJob(id, 0, message => {
      if (message.kind === "event") {
        events.push(message.event);
        if (!["cancelled", "finished", "failed"].includes(message.event.type)) return;
      }
      clearTimeout(timer);
      unsubscribe();
      if (message.kind === "event") resolve(events);
      else reject(new Error("未收到三章任务的完整进度"));
    });
  }), jobId);
}

test("窗口在首章落盘后停止，重新报价续跑到审核点 1，重开仍能读取", { timeout: 40000 }, async t => {
  const isolated = await isolatedEnvironment();
  const release = Promise.withResolvers();
  const model = await startLocalModel({ beforeReply: i => i === 0 ? release.promise : undefined });
  const launch = () => electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });
  let app;
  try {
    const publicConfig = await readFile(new URL("../../../n2s.example.toml", import.meta.url), "utf8");
    await writeFile(join(isolated.directory, "n2s.toml"), localModelConfig(publicConfig, model.url));
    app = await launch();
    const page = await app.firstWindow();
    const source = await readFile(new URL("../../../tests/fixtures/pipeline/novel_3ch.txt", import.meta.url), "utf8");
    const parameters = data(await page.evaluate(() => window.jingshu.getProjectDefaults()));
    const preview = data(await page.evaluate(text => window.jingshu.previewNovelText(text), source));
    assert.equal(preview.chapterCount, 3);
    const { projectId } = data(await page.evaluate(input => window.jingshu.createProject(input),
      { name: "三章续跑验收", previewId: preview.previewId, parameters }));
    const config = await readFile(join(isolated.directory, "projects", projectId, "n2s.toml"), "utf8");
    const urls = [...config.matchAll(/^base_url = "([^"]+)"$/gm)].map(match => match[1]);
    assert.ok(urls.length > 0 && urls.every(url => url === model.url));
    await page.evaluate(() => window.jingshu.saveSecret("deepseek", "fictional-pipeline-9201"));
    const first = await quote(page, projectId);
    assert.equal(first.calls, 5);
    assert.equal(model.calls.length, 0);
    const started = await start(page, projectId, first.quoteId, "三章停止");
    await t.waitFor(() => assert.equal(model.calls.length, 1), { timeout: 8000 });
    const stopped = data(await page.evaluate(id => window.jingshu.stopJob(id), started.jobId));
    assert.equal(stopped.state, "stop_requested");
    release.resolve();
    const cancelled = (await completedEvents(page, started.jobId)).at(-1).snapshot;
    assert.equal(cancelled.state, "cancelled");
    assert.deepEqual(cancelled.ran, ["n1/ch01"]);

    const remaining = await quote(page, projectId);
    assert.equal(remaining.calls, 4);
    assert.equal(model.calls.length, 1);
    const resumed = await start(page, projectId, remaining.quoteId, "三章续跑");
    const events = await completedEvents(page, resumed.jobId);
    const keys = ["n1/ch02", "n1/ch03", "n2/bible_draft", "n3/plan_draft"];
    assert.deepEqual(events.filter(event => event.type === "start").map(event => event.snapshot.currentKey), keys);
    const final = events.at(-1).snapshot;
    assert.equal(final.state, "finished");
    assert.equal(final.stoppedAt, "review1");
    assert.deepEqual(final.ran, keys);
    await app.close();
    app = await launch();
    const reopened = await app.firstWindow();
    const overview = data(await reopened.evaluate(id => window.jingshu.getProjectOverview(id), projectId));
    assert.equal(overview.project.stage, "review1");
    const review = data(await reopened.evaluate(id => window.jingshu.getReview1Snapshot(id), projectId));
    assert.equal(review.chapters.length, 3);
    assert.ok(review.characters.length > 0 && review.episodes.length > 0);
    assert.equal(model.calls.length, 5);
  } catch (error) {
    // 失败时任务可能仍在运行，避免清理被原生的退出确认阻塞。
    if (app?.process().exitCode === null && app.process().signalCode === null) app.process().kill("SIGTERM");
    throw error;
  } finally {
    release.resolve();
    try { await app?.close(); } finally {
      await model.close();
      await isolated.dispose();
    }
  }
});
