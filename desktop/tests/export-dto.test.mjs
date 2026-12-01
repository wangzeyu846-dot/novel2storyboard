import assert from "node:assert/strict";
import { test } from "node:test";
import { parseBackendData } from "../dist-electron/backend-dto.js";
import { preview, document, binary, report, selection, request } from "./export-fixture.mjs";
const input = await import("../dist-electron/export-input.js").catch(() => ({}));

test("M4 请求仅接受固定选集、版本与编号，拒绝路径和稀疏列表", () => {
  assert.equal(typeof input.exportSelection, "function");
  assert.deepEqual(input.exportSelection(selection), selection);
  assert.deepEqual(input.exportRequest(request), request);
  for (const bad of [{ ...selection, path: "/秘密" }, { ...selection, episodeIds: ["E01", "E01"] },
    { ...selection, episodeIds: new Array(1) }, { ...selection, episodeIds: ["../../x"] },
    { ...selection, format: "html" }, { ...selection, includeUnconfirmed: 1 }]) assert.throws(() => input.exportSelection(bad));
  assert.throws(() => input.exportRequest({ ...request, revision: "" }));
});

test("M4 三格式及预览严格解码，原始字节摘要和长度必须一致", () => {
  assert.deepEqual(parseBackendData("getExportPreview", preview()), preview());
  for (const kind of ["xlsx", "json"]) assert.deepEqual(parseBackendData("prepareExport", binary(kind)), binary(kind));
  const pdf = { kind: "pdf", document: document(), fileName: "雨夜.pdf", episodeCount: 1, warnings: [] };
  assert.deepEqual(parseBackendData("prepareExport", pdf), pdf);
  for (const changes of [{ byteLength: 1 }, { sha256: "0".repeat(64) }, { contentBase64: "@@" },
    { contentBase64: binary().contentBase64 + "\n" }, { fileName: "../雨夜.xlsx" }, { path: "/秘密" },
    { byteLength: 16 * 1024 * 1024 + 1 }]) assert.throws(() => parseBackendData("prepareExport", { ...binary(), ...changes }));
  assert.throws(() => parseBackendData("prepareExport", { ...pdf, document: { ...document(), aspectRatio: "1:1" } }));
  assert.throws(() => parseBackendData("getExportPreview", { ...preview(), selection: { ...selection, episodeIds: null } }));
  const invalid = preview(); invalid.episodes[0].totalDurationSeconds = NaN;
  assert.throws(() => parseBackendData("getExportPreview", invalid));
});

test("报告递归白名单保留正文、拒绝可执行字段及深度和数量超限", () => {
  assert.deepEqual(parseBackendData("getEvaluationReport", report()), report());
  for (const bad of [{ kind: "html", text: "恶意" }, { kind: "paragraph", content: [{ kind: "text", text: "字", href: "file:///秘密" }] },
    { kind: "heading", level: 7, content: [] }, { kind: "list", ordered: false, start: 0, items: [] }]) {
    assert.throws(() => parseBackendData("getEvaluationReport", { ...report(), blocks: [bad] }));
  }
  let node = { kind: "rule" }; for (let i = 0; i < 31; i++) node = { kind: "quote", children: [node] };
  assert.equal(parseBackendData("getEvaluationReport", { ...report(), blocks: [node] }).blocks.length, 1);
  assert.throws(() => parseBackendData("getEvaluationReport", { ...report(), blocks: [{ kind: "quote", children: [node] }] }));
  assert.throws(() => parseBackendData("getEvaluationReport", { ...report(), blocks: Array.from({ length: 50001 }, () => ({ kind: "rule" })) }));
  assert.throws(() => parseBackendData("getEvaluationReport", { ...report(), path: "/秘密" }));
});
