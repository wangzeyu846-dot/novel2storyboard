import assert from "node:assert/strict";
import { readFile, readdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { localModelConfig } from "../packaging/local-model.mjs";

const fixtures = new URL("../../../tests/fixtures/pipeline/", import.meta.url);
const reply = name => readFile(new URL(`${name}_reply.json`, fixtures), "utf8");

/** 仅第一镜缺必填内容，三次修复失败后由真实流水线保底；最后一条供确认覆盖后重生成。 */
export async function m3ModelReplies() {
  const broken = JSON.parse(await reply("n5_E01"));
  broken.scenes[0].shots[0].summary = null;
  return [
    ...await Promise.all(["n1_ch01", "n1_ch02", "n1_ch03", "n2", "n3", "n4_E01"].map(reply)),
    ...Array(3).fill(JSON.stringify(broken)),
    ...await Promise.all(["n4_E02", "n5_E02", "n5_E01"].map(reply)),
  ];
}

export function data(result) {
  assert.equal(result.ok, true, JSON.stringify(result));
  return result.data;
}

export async function files(directory) {
  const result = {};
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) {
      for (const [name, content] of Object.entries(await files(path))) result[join(entry.name, name)] = content;
    } else result[entry.name] = await readFile(path, "base64");
  }
  return result;
}

export async function configureM3Model(directory, model, configPath) {
  await writeFile(join(directory, "n2s.toml"), localModelConfig(await readFile(configPath, "utf8"), model.url));
}

export async function finishedJob(page, jobId) {
  const final = await page.evaluate(id => new Promise((resolve, reject) => {
    const timer = setTimeout(() => { unsubscribe(); reject(new Error("本机假模型任务超时")); }, 15000);
    const unsubscribe = window.jingshu.watchJob(id, 0, message => {
      const snapshot = message.kind === "event" ? message.event.snapshot : message.snapshot;
      if (snapshot && !["finished", "failed", "cancelled"].includes(snapshot.state)) return;
      clearTimeout(timer);
      unsubscribe();
      if (snapshot) resolve(snapshot);
      else reject(new Error(`本机任务订阅失败：${JSON.stringify(message)}`));
    });
  }), jobId);
  assert.equal(final.state, "finished", JSON.stringify(final));
  return final;
}

export async function prepareM3Review(page, directory, model) {
  const source = await readFile(new URL("novel_3ch.txt", fixtures), "utf8");
  const parameters = data(await page.evaluate(() => window.jingshu.getProjectDefaults()));
  const preview = data(await page.evaluate(text => window.jingshu.previewNovelText(text), source));
  assert.equal(preview.chapterCount, 3);
  const { projectId } = data(await page.evaluate(input => window.jingshu.createProject(input), {
    name: "M3 免费分镜审核", previewId: preview.previewId, parameters,
  }));
  const project = join(directory, "projects", projectId);
  const config = await readFile(join(project, "n2s.toml"), "utf8");
  assert.equal(localModelConfig(config, model.url), config, "确认报价前逐个核对供应商仅指向本机");
  await page.evaluate(() => window.jingshu.saveSecret("deepseek", "fictional-m3-6824"));
  for (const [scope, calls] of [["review1", 5], ["review2", 4]]) {
    const quote = data(await page.evaluate(id => window.jingshu.estimateProject(id, { action: "run" }), projectId));
    assert.equal(quote.scope, scope);
    assert.equal(quote.calls, calls);
    assert.equal(quote.canStart, true);
    const job = data(await page.evaluate(input => window.jingshu.startProjectJob(input), {
      projectId, quoteId: quote.quoteId, requestId: `M3本机预置${scope}`, force: false,
    }));
    assert.equal((await finishedJob(page, job.jobId)).stoppedAt, scope);
    if (scope === "review1") data(await page.evaluate(id => window.jingshu.approveReview1(id), projectId));
  }
  assert.equal(model.calls.length, 11, "五次前段请求，加两集 N4/N5 和两次内容修复");
  assert.equal((await page.evaluate(() => window.jingshu.removeSecret("deepseek"))).configured, false);
  return { projectId, project };
}
