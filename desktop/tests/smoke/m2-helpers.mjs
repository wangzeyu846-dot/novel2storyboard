import assert from "node:assert/strict";
import { readFile, readdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { localModelConfig } from "../packaging/local-model.mjs";

function data(result) {
  assert.equal(result.ok, true, JSON.stringify(result));
  return result.data;
}

async function files(directory) {
  const result = {};
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) {
      for (const [name, content] of Object.entries(await files(path))) result[join(entry.name, name)] = content;
    } else result[entry.name] = await readFile(path, "base64");
  }
  return result;
}

export async function configureM2Model(directory, model, configPath) {
  await writeFile(join(directory, "n2s.toml"), localModelConfig(await readFile(configPath, "utf8"), model.url));
}

async function prepareReview(page, directory, model) {
  const source = await readFile(new URL("../../../tests/fixtures/pipeline/novel_3ch.txt", import.meta.url), "utf8");
  const parameters = data(await page.evaluate(() => window.jingshu.getProjectDefaults()));
  const preview = data(await page.evaluate(text => window.jingshu.previewNovelText(text), source));
  assert.equal(preview.chapterCount, 3);
  const { projectId } = data(await page.evaluate(input => window.jingshu.createProject(input), {
    name: "M2 免费审核验收", previewId: preview.previewId, parameters,
  }));
  const project = join(directory, "projects", projectId);
  const config = await readFile(join(project, "n2s.toml"), "utf8");
  assert.equal(localModelConfig(config, model.url), config, "预置前逐个核对模型地址仅指向本机");
  await page.evaluate(() => window.jingshu.saveSecret("deepseek", "fictional-m2-7391"));
  const quote = data(await page.evaluate(id => window.jingshu.estimateProject(id, { action: "run" }), projectId));
  assert.equal(quote.scope, "review1");
  assert.equal(quote.calls, 5);
  assert.equal(quote.canStart, true);
  const job = data(await page.evaluate(input => window.jingshu.startProjectJob(input), {
    projectId, quoteId: quote.quoteId, requestId: "M2假模型预置", force: false,
  }));
  const final = await page.evaluate(id => new Promise((resolve, reject) => {
    const timer = setTimeout(() => { unsubscribe(); reject(new Error("预置审核草稿超时")); }, 10000);
    const unsubscribe = window.jingshu.watchJob(id, 0, message => {
      const snapshot = message.kind === "event" ? message.event.snapshot : message.snapshot;
      if (snapshot && !["finished", "failed", "cancelled"].includes(snapshot.state)) return;
      clearTimeout(timer);
      unsubscribe();
      if (snapshot) resolve(snapshot);
      else reject(new Error(`预置审核草稿的进度订阅失败：${JSON.stringify(message)}`));
    });
  }), job.jobId);
  assert.equal(final.state, "finished");
  assert.equal(final.stoppedAt, "review1");
  assert.equal(model.calls.length, 5);
  // 从这里起只编辑、确认和报价，无密钥也必须可用；五次本机请求仅用于预置产物。
  assert.equal((await page.evaluate(() => window.jingshu.removeSecret("deepseek"))).configured, false);
  return { projectId, project };
}

/** 开发窗口与原样安装包共用；只验证真实桥接和落盘，不冒充页面点击定位。 */
export async function verifyM2Review(page, directory, model) {
  assert.deepEqual(await page.evaluate(() => [typeof window.jingshu.editReview1, typeof window.jingshu.approveReview1]),
    ["function", "function"], "原样 preload 必须提供两个固定审核入口");
  const { projectId, project } = await prepareReview(page, directory, model);
  const snapshot = async () => data(await page.evaluate(id => window.jingshu.getReview1Snapshot(id), projectId));
  const overview = async () => data(await page.evaluate(id => window.jingshu.getProjectOverview(id), projectId));
  const edit = async change => data(await page.evaluate(({ id, change }) => window.jingshu.editReview1(id, change),
    { id: projectId, change }));
  const approve = () => page.evaluate(id => window.jingshu.approveReview1(id), projectId);
  const before = await snapshot();
  assert.equal(before.readOnly, false);
  assert.equal(before.chapters.length, 3);
  assert.ok(before.chapters[0].points[0].paragraphText);
  assert.ok(before.episodes.every(episode => episode.estimatedSec > 0));
  const card = before.characters.find(item => item.card.characterId === "C01").card;
  const { characterId, ...values } = card;
  const appearance = "作者确认的银色短发";
  const change = { kind: "updateCharacter", characterId, values: { ...values, appearance } };
  const callsBefore = await files(join(project, "calls"));
  const sourceBefore = await readFile(join(project, "source.json"), "utf8");
  const spentBefore = (await overview()).project.spentYuan;

  const saved = await edit(change);
  assert.equal(saved.characters.find(item => item.card.characterId === characterId).card.appearance, appearance);
  assert.deepEqual(await snapshot(), saved, "重读真实草稿应保留作者修改");
  const approved = data(await approve());
  assert.equal(approved.steps.find(step => step.id === "review1").status, "approved");
  assert.deepEqual(await overview(), approved);
  const official = await files(join(project, "review1"));
  assert.deepEqual(Object.keys(official).sort(), ["bible.json", "plan.json", "points.json"]);
  const bible = JSON.parse(await readFile(join(project, "review1/bible.json"), "utf8"));
  assert.equal(bible.characters.find(item => item.character_id === characterId).appearance, appearance);

  const placeholder = await edit({ ...change, values: { ...change.values, appearance: "【待人工补充】" } });
  assert.equal(placeholder.characters.find(item => item.card.characterId === characterId).card.appearance, "【待人工补充】");
  assert.deepEqual(await snapshot(), placeholder);
  const reopened = await overview();
  const gate = reopened.units.find(unit => unit.key === "review1");
  assert.equal(gate.status, "awaiting_review");
  assert.match(gate.staleReason, /重新审核/);
  const beforeRefusal = await files(project);
  const rejected = await approve();
  assert.equal(rejected.ok, false, "不能把上一次确认成功当成占位修改后的成功");
  const target = { section: "characters", characterId: "C01", field: "appearance" };
  assert.deepEqual(rejected.issues.find(issue => issue.code === "placeholder")?.target, target);
  assert.deepEqual(placeholder.issues.find(issue => issue.code === "placeholder")?.target, target);
  assert.deepEqual(await files(project), beforeRefusal, "拒绝确认不写作品文件");
  assert.deepEqual(await files(join(project, "review1")), official, "旧正式产物不能被占位覆盖");

  await edit(change);
  assert.equal(data(await approve()).steps.find(step => step.id === "review1").status, "approved");
  const quote = data(await page.evaluate(id => window.jingshu.estimateProject(id, { action: "run" }), projectId));
  assert.equal(quote.scope, "review2");
  assert.deepEqual(quote.lines.map(line => line.node), ["n4", "n5"]);
  assert.equal(quote.calls, 4);
  assert.equal(quote.canStart, false);
  assert.ok(quote.blockedIssues.some(issue => issue.code === "missing_key"));
  assert.equal((await overview()).activeJobId, null);

  const example = data(await page.evaluate(() => window.jingshu.getReview1Snapshot("example-webnovel")));
  assert.equal(example.readOnly, true);
  const denied = await page.evaluate(change => Promise.all([
    window.jingshu.editReview1("example-webnovel", change), window.jingshu.approveReview1("example-webnovel"),
  ]), change);
  for (const result of denied) {
    assert.equal(result.ok, false);
    assert.equal(result.issues[0].code, "read_only_example");
  }
  assert.deepEqual(data(await page.evaluate(() => window.jingshu.getReview1Snapshot("example-webnovel"))), example);
  assert.deepEqual(await files(join(project, "calls")), callsBefore);
  assert.equal(await readFile(join(project, "source.json"), "utf8"), sourceBefore);
  assert.equal((await overview()).project.spentYuan, spentBefore);
  assert.equal(model.calls.length, 5, "编辑、确认、拒绝与报价没有新增模型请求");
  for (const node of ["n4", "n5"]) await assert.rejects(readdir(join(project, node)), { code: "ENOENT" });
}
