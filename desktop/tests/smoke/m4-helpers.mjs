import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { chmod, copyFile, mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { assertUnchanged, immutableSnapshot, example, evidence as defaultEvidence, repository, runPython, selectDestination } from "./m4-fixtures.mjs";

const methods = ["getExportPreview", "exportProject", "revealExport", "getEvaluationReport"];
export async function requireM4(page) {
  const missing = await page.evaluate(names => names.filter(name => typeof window.jingshu?.[name] !== "function"), methods);
  assert.deepEqual(missing, [], `缺少 M4 真实桥接方法：${missing.join("、")}`);
}
export function data(result) { assert.equal(result.ok, true, JSON.stringify(result)); return result.data; }
export async function preview(context, format, includeUnconfirmed = false, episodeIds = null, projectId = context.projectId) {
  return data(await context.page.evaluate(({ projectId, selection }) => window.jingshu.getExportPreview(projectId, selection),
    { projectId, selection: { format, includeUnconfirmed, episodeIds } }));
}
export async function save(context, value, projectId = context.projectId) {
  return context.page.evaluate(({ projectId, request }) => window.jingshu.exportProject(projectId, request),
    { projectId, request: { ...value.selection, revision:value.revision } });
}
export function rejected(result, code) {
  assert.equal(result.ok, false, JSON.stringify(result));
  assert.ok(result.issues.some(issue => issue.code === code), JSON.stringify(result));
  assert.equal(JSON.stringify(result).includes("/private/"), false);
}
export async function inspectSaved(context, format, target, project, expected) {
  const evidence = context.evidence ?? defaultEvidence;
  if (format !== "pdf") return runPython("m4_check_export.py", [format, target, project, JSON.stringify(expected)]);
  if (!context.pdfTool) {
    context.pdfTool = join(context.output, "核对PDF");
    execFileSync("swiftc", ["-module-cache-path", join(tmpdir(), "jingshu-m4-swift-cache"),
      join(repository, "desktop/tests/smoke/inspect-pdf.swift"), "-o", context.pdfTool], { timeout:30000 });
  }
  const folder = `${target}.检查`;
  execFileSync(context.pdfTool, [target, folder], { timeout:20000 });
  const result = JSON.parse(await readFile(join(folder, "PDF核对.json"), "utf8"));
  await mkdir(evidence, { recursive:true });
  await copyFile(target, join(evidence, target.split("/").at(-1)));
  await copyFile(join(folder, "PDF核对.json"), join(evidence, `${target.split("/").at(-1)}.json`));
  assert.equal(result.title, "镜书 · 分镜脚本");
  assert.ok(result.fonts.length && result.fonts.every(font => font.embedded));
  // PDFKit 的字符串按字体子集排列；用实际版面坐标恢复同一行的从左至右顺序。
  const text = result.pages.flatMap(page => page.lines.toSorted((a,b) => Math.abs(a.y-b.y) < 1 ? a.x-b.x : b.y-a.y)
    .map(line => line.text)).join("\n").replace(/\s/g, "");
  for (const eid of expected.ids) {
    const document = JSON.parse(await readFile(join(project, `n5/${eid}.json`), "utf8"));
    const heading = `第${Number(eid.slice(1))}集·${document.episode.title}`.replace(/\s/g, "");
    assert.ok(text.includes(heading), JSON.stringify({ target, expected:heading, actual:text.slice(0,500) }));
  }
  if (!expected.example) {
    assert.ok(text.includes("画幅16:9")); assert.ok(text.includes("近似追溯"));
    if (!expected.unconfirmed) assert.equal(text.includes("第2集·"), false);
    else for (const value of ["未确认", "需人工处理（保底）", "待补全"]) assert.ok(text.includes(value));
  }
  for (const page of result.pages) {
    assert.ok(page.text.includes("镜书 · 分镜脚本"));
    assert.ok(page.text.includes(`第 ${page.number} 页 / 共 ${result.pageCount} 页`));
  }
  return { format, pages:result.pageCount, episodeCount:expected.ids.length, bytes:(await readFile(target)).length };
}
export async function verifyM4Formats(context) {
  const evidence = context.evidence ?? defaultEvidence;
  await requireM4(context.page);
  const outcomes = [];
  for (const format of ["xlsx", "pdf", "json"]) {
    for (const includeUnconfirmed of [false, true]) {
      const value = await preview(context, format, includeUnconfirmed);
      const ids = includeUnconfirmed ? ["E01", "E02"] : ["E01"];
      assert.equal(value.canExport, true); assert.deepEqual(value.selection.episodeIds, ids);
      assert.equal(value.episodes[0].reviewState, "confirmed");
      assert.equal(value.episodes[1].reviewState, "unconfirmed"); assert.equal(value.episodes[1].needsHuman, true);
      const name = `${includeUnconfirmed ? "含未确认" : "默认"}.${format === "json" ? "zip" : format}`;
      const path = join(context.output, name); await selectDestination(context, path);
      const saved = data(await save(context, value));
      assert.equal(saved.status, "saved"); assert.equal(saved.episodeCount, ids.length);
      assert.equal(saved.fileName, name); assert.equal(saved.format, format);
      assert.match(saved.exportId, /^[0-9a-f-]{36}$/);
      assert.equal(JSON.stringify(saved).includes(context.output), false);
      assert.equal(data(await context.page.evaluate(id => window.jingshu.revealExport(id), saved.exportId)).status, "requested");
      assert.equal(await context.application.evaluate(({ app }) => app.m4RevealRequests.at(-1)), path);
      outcomes.push({ name, ...await inspectSaved(context, format, path, context.project,
        { ids, unconfirmed:includeUnconfirmed, example:false }) });
      await mkdir(evidence, { recursive:true }); await copyFile(path, join(evidence, name));
      await assertUnchanged(context, context.before);
    }
    const value = await preview(context, format, true, ["E01"], "example-webnovel");
    assert.equal(value.isExample, true); assert.equal(value.canExport, true);
    const name = `内置示例.${format === "json" ? "zip" : format}`;
    const path = join(context.output, name); await selectDestination(context, path);
    assert.equal(data(await save(context, value, "example-webnovel")).status, "saved");
    outcomes.push({ name, ...await inspectSaved(context, format, path, context.example ?? example, { ids:["E01"], unconfirmed:true, example:true }) });
    await copyFile(path, join(evidence, name)); await assertUnchanged(context, context.before);
  }
  await writeFile(join(evidence, "三格式结果.json"), JSON.stringify({ outcomes, modelRequests:context.modelRequests.length,
    before:context.before, after:await immutableSnapshot(context.directory, context.example), fixtureReplies:context.fixtureReplies }, null, 2));
}

export async function verifyM4Boundaries(context) {
  const evidence = context.evidence ?? defaultEvidence;
  await requireM4(context.page);
  const outcomes = [];
  for (const format of ["xlsx", "pdf", "json"]) {
    const suffix = format === "json" ? "zip" : format;
    const path = join(context.output, `取消.${suffix}`);
    await selectDestination(context, path);
    const empty = await preview(context, format, false, []);
    assert.equal(empty.canExport, false); rejected(await save(context, empty), "export_empty");
    assert.equal(await context.application.evaluate(({ app }) => app.m4DialogCalls), 0);
    await selectDestination(context, null);
    const value = await preview(context, format);
    assert.deepEqual(data(await save(context, value)), { status:"cancelled" });
    assert.equal(await context.application.evaluate(({ app }) => app.m4DialogCalls), 1);
    const denied = join(context.output, `不可写-${format}`); await mkdir(denied);
    const old = join(denied, `旧文件.${suffix}`); await writeFile(old, "保留旧文件");
    await selectDestination(context, old); await chmod(denied, 0o500);
    try { rejected(await save(context, value), "export_save_failed"); }
    finally { await chmod(denied, 0o700); }
    assert.equal(await readFile(old, "utf8"), "保留旧文件"); assert.deepEqual(await readdir(denied), [`旧文件.${suffix}`]);
    await assertUnchanged(context, context.before); outcomes.push({ format, empty:true, cancelled:true, writeFailurePreserved:true });
  }
  const report = data(await context.page.evaluate(() => window.jingshu.getEvaluationReport()));
  const reportSource = await readFile(context.reportSource ?? join(repository, "docs/eval/report.md"));
  assert.equal(report.sourceSha256, createHash("sha256").update(reportSource).digest("hex"));
  assert.equal(report.metadataLabel, "第一版 · 2026-11-20 · 已审定");
  assert.equal(report.blocks.some(block => block.kind === "heading" && block.level === 1), false);
  const body = [];
  function walk(value) {
    if (Array.isArray(value)) value.forEach(walk);
    else if (value && typeof value === "object") for (const [key, item] of Object.entries(value)) {
      assert.equal(["href", "src", "attrs", "html", "onload", "onerror"].includes(key), false);
      if (key === "text") body.push(item); else walk(item);
    }
  }
  walk(report.blocks);
  for (const text of ["AI 助手代为完成", "不是作者本人", "只跑了 1 次", "Prompt 版本不一致", "16.94", "67%", "97%",
    "report-data.md", "calibration-notes.md", "评测设计文档"]) assert.ok(body.join("").includes(text), text);
  assert.equal(body.join("").includes("../specs/2026-11-17-evaluation-design.md"), false);
  assert.ok(report.notices.includes("这是随应用附带的历史评测报告")); assert.ok(report.notices.includes("引用文件未随应用收录"));
  await assertUnchanged(context, context.before);

  // 修改发生在系统对话框等待期间；修改本身是测试的明确写操作，拒绝导出以修改后为零变更基线。
  // 同一作品捕获持有互斥锁；三种格式按真实用户调用顺序读取。
  const oldPreviews = [];
  for (const format of ["xlsx", "pdf", "json"]) oldPreviews.push(await preview(context, format));
  const value = oldPreviews[2], path = join(context.output, "旧预览.zip");
  await selectDestination(context, path, { wait:true });
  const pending = save(context, value);
  for (let i=0;i<100 && !await context.application.evaluate(({ app }) => app.m4DialogWaiting);i++) await new Promise(resolve => setTimeout(resolve,20));
  assert.equal(await context.application.evaluate(({ app }) => app.m4DialogWaiting), true);
  const source = join(context.project, "n5/E01.json");
  const doc = JSON.parse(await readFile(source, "utf8")); doc.episode.scenes[0].shots[0].summary = "隔离作者在保存前修改镜头";
  await writeFile(source, JSON.stringify(doc, null, 2));
  const afterEdit = await immutableSnapshot(context.directory, context.example);
  await context.application.evaluate(({ app }) => app.m4ReleaseDialog());
  rejected(await pending, "export_changed");
  assert.equal((await readdir(context.output)).includes("旧预览.zip"), false);
  for (const oldPreview of oldPreviews) {
    await selectDestination(context, path); rejected(await save(context, oldPreview), "export_changed");
    assert.equal(await context.application.evaluate(({ app }) => app.m4DialogCalls), 0);
  }
  assert.equal((await preview(context, "json")).canExport, false);
  await assertUnchanged(context, afterEdit);
  await mkdir(evidence, { recursive:true });
  await writeFile(join(evidence, "边界与报告结果.json"), JSON.stringify({ outcomes, oldPreviewRejected:["xlsx", "pdf", "json"], report:report.sourceSha256,
    modelRequests:context.modelRequests.length, initial:context.before, afterExplicitEdit:afterEdit,
    after:await immutableSnapshot(context.directory, context.example) }, null, 2));
}
