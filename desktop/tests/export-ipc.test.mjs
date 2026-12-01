import assert from "node:assert/strict";
import { mkdtemp, realpath, rm, readFile, readdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { runInNewContext } from "node:vm";
import { test } from "node:test";
import { fixture } from "./bridge-fixture.mjs";
import { projectId, selection, request, preview, binary, report, document } from "./export-fixture.mjs";
const module = await import("../dist-electron/export-ipc.js").catch(() => ({}));
async function setup(t, overrides = {}) {
  assert.equal(typeof module.registerExportIPC, "function");
  const root = await realpath(await mkdtemp(join(tmpdir(), "jingshu-export-ipc-")));
  t.after(() => rm(root, { recursive: true, force: true }));
  const target = join(root, "分镜.xlsx"), calls = [], reveals = [];
  const f = fixture(module.registerExportIPC, {
    request: async (_connection, method, path, body) => {
      calls.push({ method, path, body });
      return { status: 200, body: path.endsWith("preview") ? preview() : path.endsWith("prepare") ? binary() : report() };
    },
    selectSaveFile: async options => { calls.push({ dialog: options }); return target; },
    protectedRoots: [join(root, "作品")], locations: { home: root, desktop: join(root, "桌面"), downloads: join(root, "下载") },
    reveal: path => reveals.push(path), printPdf: async () => Buffer.from("%PDF-测试"), ...overrides,
  });
  return { ...f, root, target, requests: calls, reveals };
}
test("真实 preload 四方法只转发固定 IPC，额外参数仍交主进程拒绝", async () => {
  let api; const calls = [];
  runInNewContext(await readFile(new URL("../dist-electron/preload.cjs", import.meta.url), "utf8"), {
    exports: {}, require: () => ({ contextBridge: { exposeInMainWorld: (_key, value) => { api = value; } },
      ipcRenderer: { invoke: (...args) => { calls.push(args); return Promise.resolve(); } }, webUtils: {} }),
  });
  for (const [name, args] of [["getExportPreview", [projectId, selection]], ["exportProject", [projectId, request]],
    ["revealExport", ["标识"]], ["getEvaluationReport", []]]) {
    assert.equal(typeof api[name], "function"); await api[name](...args, "额外参数");
    assert.deepEqual(calls.at(-1), [`jingshu:${name}`, ...args, "额外参数"]);
  }
});
test("保存成功仅返回标识与显示标签，访达只凭标识且可重复请求", async t => {
  const f = await setup(t);
  const saved = await f.invoke("exportProject", projectId, request);
  assert.equal(saved.ok, true); assert.equal(saved.data.status, "saved");
  assert.equal(saved.data.fileName, "分镜.xlsx"); assert.equal(saved.data.saveLocationLabel, "~");
  assert.equal(await readFile(f.target, "utf8"), "实际文件");
  assert.equal(JSON.stringify(saved).includes(f.root), false);
  const http = f.requests.filter(c => c.path); assert.equal(http.length, 2);
  assert.deepEqual(http.map(c => c.path), [`/projects/${projectId}/exports/preview`, `/projects/${projectId}/exports/prepare`]);
  assert.equal(JSON.stringify(http).includes(f.root), false);
  for (let i = 0; i < 2; i++) assert.deepEqual(await f.invoke("revealExport", saved.data.exportId), { ok: true, data: { status: "requested" } });
  assert.deepEqual(f.reveals, [f.target, f.target]);
  assert.equal((await f.invoke("revealExport", saved.data.exportId, f.target)).ok, false);
  f.sender.emit("destroyed"); assert.equal((await f.invoke("revealExport", saved.data.exportId)).ok, false);
});
test("取消保存不准备文件；旧版本、不可导出和错误后缀均不写入", async t => {
  const cancelled = await setup(t, { selectSaveFile: async () => null });
  assert.deepEqual(await cancelled.invoke("exportProject", projectId, request), { ok: true, data: { status: "cancelled" } });
  assert.equal(cancelled.requests.filter(c => c.path?.endsWith("prepare")).length, 0);
  const stale = await setup(t);
  assert.equal((await stale.invoke("exportProject", projectId, { ...request, revision: "旧版本" })).issues[0].code, "export_changed");
  assert.equal(stale.requests.some(c => c.dialog), false);
  const wrong = await setup(t, { selectSaveFile: async () => join(tmpdir(), "分镜.txt") });
  assert.equal((await wrong.invoke("exportProject", projectId, request)).issues[0].code, "export_location_invalid");
  assert.equal(wrong.requests.some(c => c.path?.endsWith("prepare")), false);
});
test("可信框架、参数数量和请求白名单在调用后端前检查", async t => {
  const f = await setup(t);
  const handler = f.handlers.get("jingshu:exportProject");
  assert.equal((await handler({ ...f.event, senderFrame: {} }, projectId, request)).issues[0].code, "untrusted_sender");
  for (const args of [[projectId], [projectId, request, "/秘密"], [projectId, { ...request, path: "/秘密" }]]) {
    assert.equal((await f.invoke("exportProject", ...args)).ok, false);
  }
  assert.equal((await f.invoke("getEvaluationReport", "/秘密")).ok, false);
  assert.deepEqual(f.requests, []);
  assert.deepEqual(await f.invoke("getEvaluationReport"), { ok: true, data: report() });
});
test("重复导出拒绝，退出取消保存等待且迟到结果不创建文件", async t => {
  let finish; const pending = new Promise(resolve => { finish = resolve; });
  const f = await setup(t, { selectSaveFile: () => pending });
  const first = f.invoke("exportProject", projectId, request);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal((await f.invoke("exportProject", projectId, request)).issues[0].code, "export_busy");
  await f.registered.stop(); assert.equal((await first).issues[0].code, "export_cancelled");
  finish(f.target); await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(await readdir(f.root), []);
});
test("准备失败保留问题，PDF取消后的迟到结果不能写入", async t => {
  const issue = { code: "export_changed", where: "export", message: "内容已变化，请刷新预览。" };
  const changed = await setup(t, { request: async (_c, _m, path) => path.endsWith("prepare")
    ? { status: 409, body: { issues: [issue] } } : { status: 200, body: preview() } });
  assert.deepEqual(await changed.invoke("exportProject", projectId, request), { ok: false, issues: [issue] });
  assert.deepEqual(await readdir(changed.root), []);
  let finish, started; const printed = new Promise(resolve => { started = resolve; });
  const f = await setup(t, { selectSaveFile: async () => join(f.root, "分镜.pdf"),
    request: async (_c, _m, path) => ({ status: 200, body: path.endsWith("preview") ? { ...preview(), selection: { ...selection, format: "pdf" }, suggestedFileName: "分镜.pdf" }
      : { kind: "pdf", document: document(), fileName: "分镜.pdf", episodeCount: 1, warnings: [] } }),
    printPdf: (_document, signal) => { assert.equal(signal.aborted, false); started(); return new Promise(resolve => { finish = resolve; }); },
  });
  const result = f.invoke("exportProject", projectId, { ...request, format: "pdf" });
  await printed; await f.registered.stop(); assert.equal((await result).issues[0].code, "export_cancelled");
  finish(Buffer.from("%PDF-迟到")); await new Promise(resolve => setImmediate(resolve)); assert.deepEqual(await readdir(f.root), []);
});
