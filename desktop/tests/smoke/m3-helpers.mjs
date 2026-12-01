import assert from "node:assert/strict";
import { data, files, finishedJob, prepareM3Review } from "./m3-fixtures.mjs";

function values(shot) {
  const { summary, shotSize, cameraAngle, cameraMovement, beat, keyframe, action, durationSec } = shot;
  return { summary, shotSize, cameraAngle, cameraMovement, beat, keyframe, action, durationSec,
    characters: shot.characters.map(({ characterId, expression, posePosition }) => ({ characterId, expression, posePosition })),
    dialogues: shot.dialogues.map(dialogue => dialogue.text) };
}

function issueAt(result, code, target) {
  assert.equal(result.ok, false, "拒绝应通过真实桥接返回失败");
  const issue = result.issues.find(item => item.code === code && item.target?.shotId === target.shotId && item.target?.field === target.field);
  assert.ok(issue, JSON.stringify(result));
  assert.deepEqual(issue.target, target);
  assert.doesNotMatch(issue.message, /summary|keyframe|duration_sec|status|pose_position/);
  assert.match(issue.message, /[\u4e00-\u9fff]/);
}

/** 开发窗口与原样安装包共用真实桥接断言；页面点击及定位效果由 Kimi 走查。 */
export async function verifyM3Review(page, directory, model) {
  assert.deepEqual(await page.evaluate(() => [
    typeof window.jingshu.editEpisodeShot, typeof window.jingshu.markShotHandled,
    typeof window.jingshu.deleteEpisodeShot, typeof window.jingshu.approveEpisode,
  ]), Array(4).fill("function"), "原样 preload 必须提供四个 M3 固定方法");
  const { projectId, project } = await prepareM3Review(page, directory, model);
  const snapshot = async () => data(await page.evaluate(id => window.jingshu.getEpisodeSnapshot(id, "E01"), projectId));
  const overview = async () => data(await page.evaluate(id => window.jingshu.getProjectOverview(id), projectId));
  const edit = (shotId, change) => page.evaluate(({ id, shotId, change }) =>
    window.jingshu.editEpisodeShot(id, "E01", shotId, change), { id: projectId, shotId, change });
  const handle = shotId => page.evaluate(({ id, shotId }) => window.jingshu.markShotHandled(id, "E01", shotId), { id: projectId, shotId });
  const approve = () => page.evaluate(id => window.jingshu.approveEpisode(id, "E01"), projectId);
  const target = (shotId, field) => ({ section: "shot", episodeId: "E01", shotId, ...(field ? { field } : {}) });
  const initial = await snapshot();
  assert.equal(initial.available, true);
  assert.equal(initial.readOnly, false);
  const fallback = initial.shots.filter(card => card.needsHuman);
  assert.equal(fallback.length, 1, "失败回复只让一个镜头保底，其他镜头仍可审核");
  const fallbackId = fallback[0].shot.shotId;
  const baseline = await files(project);
  const spentBefore = (await overview()).project.spentYuan;
  issueAt(await handle(fallbackId), "placeholder", target(fallbackId, "summary"));
  issueAt(await approve(), "needs_human", target(fallbackId));
  assert.deepEqual(await files(project), baseline, "未补全时处理或确认不得写入作品");

  const completed = { ...values(fallback[0].shot), summary: "作者补全的雨夜走廊",
    keyframe: "林晚握着雨伞站在走廊壁灯下", action: "收伞后望向边柜", durationSec: 4,
    characters: fallback[0].shot.characters.map(({ characterId }) => ({ characterId, expression: "警觉", posePosition: "走廊中央" })) };
  const filled = data(await edit(fallbackId, completed));
  assert.equal(filled.shots.find(card => card.shot.shotId === fallbackId).needsHuman, true);
  assert.deepEqual(await snapshot(), filled);
  const beforeHandling = await files(project);
  issueAt(await approve(), "needs_human", target(fallbackId));
  assert.deepEqual(await files(project), beforeHandling, "补全后仍须明确标记已处理");
  const handled = data(await handle(fallbackId));
  const handledCard = handled.shots.find(card => card.shot.shotId === fallbackId);
  assert.equal(handledCard.needsHuman, false);
  assert.equal(handledCard.shot.status, "draft");
  assert.deepEqual(handledCard.placeholders, []);
  assert.deepEqual(await snapshot(), handled);

  const dialogueCard = handled.shots.find(card => card.shot.dialogues.length > 0 && card.shot.shotId !== fallbackId);
  assert.ok(dialogueCard);
  const shotId = dialogueCard.shot.shotId;
  const changed = { ...values(dialogueCard.shot), summary: "作者修改后的发现信封", keyframe: "壁灯映亮信封上的字迹",
    action: "伸手停在信封上方", durationSec: dialogueCard.shot.durationSec + 1,
    dialogues: ["这封信怎么会在这里？", ...dialogueCard.shot.dialogues.slice(1).map(line => line.text)] };
  const edited = data(await edit(shotId, changed));
  const savedShot = edited.shots.find(card => card.shot.shotId === shotId).shot;
  assert.deepEqual(values(savedShot), changed, "全部作者字段应保存，不能只更新摘要");
  for (const field of ["shotId", "lineIds", "sourceRef"]) assert.deepEqual(savedShot[field], dialogueCard.shot[field]);
  assert.deepEqual(savedShot.dialogues.map(({ text, ...metadata }) => metadata),
    dialogueCard.shot.dialogues.map(({ text, ...metadata }) => metadata), "修改台词文字不改说话人、类型与情绪");
  assert.equal(edited.totalSec, handled.totalSec + 1);
  assert.deepEqual(edited.shots.filter(card => card.shot.shotId !== shotId), handled.shots.filter(card => card.shot.shotId !== shotId));
  assert.deepEqual(await snapshot(), edited, "保存后重读要保留内容与台词提示");
  assert.ok(edited.warnings.some(text => text.includes("分镜里的台词和剧本不一致") && text.includes(changed.dialogues[0])));
  const approved = data(await approve());
  assert.ok(approved.shots.every(card => card.shot.status === "approved"));
  assert.deepEqual(await snapshot(), approved);
  let units = (await overview()).units;
  assert.equal(units.find(unit => unit.key === "review2/E01").status, "approved");
  assert.equal(units.find(unit => unit.key === "review2/E02").status, "awaiting_review");

  const beforeInvalid = await files(project);
  const invalid = await edit(shotId, { ...changed, summary: "" });
  assert.equal(invalid.ok, false);
  assert.ok(invalid.issues.length);
  assert.deepEqual(invalid.issues[0].target, target(shotId, "summary"));
  assert.doesNotMatch(invalid.issues[0].message, /summary/);
  assert.deepEqual(await files(project), beforeInvalid, "请求格式拒绝必须保留定位且不改变已确认分镜");
  data(await edit(shotId, { ...changed, keyframe: "【待人工补充】" }));
  units = (await overview()).units;
  assert.equal(units.find(unit => unit.key === "review2/E01").status, "awaiting_review");
  const beforePlaceholder = await files(project);
  issueAt(await approve(), "placeholder", target(shotId, "keyframe"));
  assert.deepEqual(await files(project), beforePlaceholder);
  const restored = data(await edit(shotId, changed));
  const deletedCard = restored.shots.find(card => ![fallbackId, shotId].includes(card.shot.shotId));
  const deletedId = deletedCard.shot.shotId;
  const deleted = data(await page.evaluate(({ id, shotId }) => window.jingshu.deleteEpisodeShot(id, "E01", shotId),
    { id: projectId, shotId: deletedId }));
  assert.equal(deleted.shotCount, restored.shotCount - 1);
  assert.equal(deleted.totalSec, restored.totalSec - deletedCard.shot.durationSec);
  assert.deepEqual(deleted.deleted, [deletedId]);
  assert.deepEqual(deleted.shots.map(card => card.shot.shotId), restored.shots.filter(card => card.shot.shotId !== deletedId).map(card => card.shot.shotId));
  for (const scene of new Set(deleted.shots.map(card => card.sceneNo))) {
    const orders = deleted.shots.filter(card => card.sceneNo === scene).map(card => card.shot.order);
    assert.deepEqual(orders, orders.map((_, index) => index + 1));
  }
  assert.deepEqual(await snapshot(), deleted);
  data(await approve());
  const noWork = data(await page.evaluate(id => window.jingshu.estimateProject(id, { action: "run" }), projectId));
  assert.equal(noWork.calls, 0);
  assert.equal(noWork.canStart, false);
  assert.ok(noWork.blockedIssues.some(issue => issue.code === "nothing_to_run"));
  assert.equal((await overview()).project.spentYuan, spentBefore);
  assert.equal((await overview()).activeJobId, null);
  const afterReview = await files(project);
  assert.deepEqual(Object.keys(afterReview).sort(), Object.keys(baseline).sort());
  for (const [name, content] of Object.entries(baseline)) {
    if (!["n5/E01.json", "state.json"].includes(name)) assert.equal(afterReview[name], content, `审核不能改动 ${name}`);
  }
  assert.equal(model.calls.length, 11, "编辑、处理、删除、确认和报价均未请求模型");

  await page.evaluate(() => window.jingshu.saveSecret("deepseek", "fictional-m3-6824"));
  const quote = async () => data(await page.evaluate(id => window.jingshu.estimateProject(id, { action: "rerun", key: "n5/E01" }), projectId));
  const start = (quotation, requestId, force) => page.evaluate(input => window.jingshu.startProjectJob(input),
    { projectId, quoteId: quotation.quoteId, requestId, force });
  const oldQuote = await quote();
  assert.equal(oldQuote.calls, 1);
  assert.deepEqual(oldQuote.lines.map(line => line.node), ["n5"]);
  assert.equal(oldQuote.canStart, true);
  assert.ok(oldQuote.humanChanges.includes(`第 ${deletedCard.sceneNo} 场 · 镜 ${String(deletedCard.shot.order).padStart(2, "0")}（已删除）`));
  assert.ok(oldQuote.humanChanges.includes(`第 ${dialogueCard.sceneNo} 场 · 镜 ${String(dialogueCard.shot.order).padStart(2, "0")}`));
  assert.ok(oldQuote.humanChanges.every(label => !/E\d+-S|n5\//.test(label)));
  data(await edit(shotId, { ...changed, summary: "同一镜号在报价后又修改" }));
  const beforeRefusal = await files(project);
  const stale = await start(oldQuote, "旧报价不能强行覆盖", true);
  assert.equal(stale.ok, false);
  assert.equal(stale.issues[0].code, "quote_changed");
  const currentQuote = await quote();
  assert.notEqual(currentQuote.quoteId, oldQuote.quoteId);
  assert.deepEqual(currentQuote.humanChanges, oldQuote.humanChanges, "即使显示镜号相同，旧报价也必须作废");
  const unconfirmed = await start(currentQuote, "尚未确认覆盖清单", false);
  assert.equal(unconfirmed.ok, false);
  assert.equal(unconfirmed.issues[0].code, "human_changes");
  assert.deepEqual(await files(project), beforeRefusal);
  assert.equal(model.calls.length, 11, "拒绝启动不能请求模型");
  const job = data(await start(currentQuote, "已确认覆盖清单", true));
  const final = await finishedJob(page, job.jobId);
  assert.deepEqual(final.ran, ["n5/E01"]);
  assert.equal(data(await start(currentQuote, "已确认覆盖清单", true)).jobId, job.jobId);
  assert.equal(model.calls.length, 12, "只有一次明确确认的本机重生成，重复请求不再次执行");
  const regenerated = await snapshot();
  assert.equal(regenerated.shotCount, initial.shotCount);
  assert.deepEqual(regenerated.deleted, []);
  assert.ok(regenerated.shots.every(card => !card.needsHuman && !card.edited && card.shot.status === "draft"));
  assert.equal(regenerated.shots.find(card => card.shot.shotId === shotId).shot.summary, dialogueCard.shot.summary);
  assert.equal((await overview()).units.find(unit => unit.key === "review2/E01").status, "awaiting_review");
  const afterRerun = await files(project);
  for (const [name, content] of Object.entries(baseline)) {
    if (/^(source\.json|review1\/|n[1234]\/|n5\/E02)/.test(name)) assert.equal(afterRerun[name], content, `重生成单集不能改动 ${name}`);
  }
}
