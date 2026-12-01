import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { runInNewContext } from "node:vm";
import { test } from "node:test";
import { fixture } from "./bridge-fixture.mjs";
import { changes, fieldIssue, overview, projectId, reviewSnapshot } from "./review1-fixture.mjs";

const bridge = await import("../dist-electron/review1-ipc.js").catch(error => {
  if (error.code === "ERR_MODULE_NOT_FOUND") return {};
  throw error;
});
function setup(overrides) {
  assert.equal(typeof bridge.registerReview1IPC, "function", "审核写桥接必须注册");
  return fixture(bridge.registerReview1IPC, overrides);
}

for (const change of changes) {
  test(`审核编辑 ${change.kind} 走固定 POST 并保留最新快照`, async () => {
    const sent = [];
    const f = setup({ request: async (...args) => { sent.push(args.slice(1)); return { status: 200, body: reviewSnapshot() }; } });
    assert.deepEqual(await f.invoke("editReview1", projectId, change), { ok: true, data: reviewSnapshot() });
    assert.deepEqual(sent, [["POST", `/projects/${projectId}/review1/edit`, change]]);
  });
}

test("取舍理由省略、清空和修改分别传递，旧点修改保留编号", async () => {
  const sent = [];
  const f = setup({ request: async (...args) => { sent.push(args[3]); return { status: 200, body: reviewSnapshot() }; } });
  for (const extra of [{}, { reason: null }, { reason: "保留线索" }]) {
    const change = { ...changes[5], ...extra };
    assert.equal((await f.invoke("editReview1", projectId, change)).ok, true);
    assert.deepEqual(sent.at(-1), change);
    assert.equal(Object.hasOwn(sent.at(-1), "reason"), Object.hasOwn(extra, "reason"));
  }
  const change = { ...changes[0], plotPointId: "P01-01" };
  assert.equal((await f.invoke("editReview1", projectId, change)).ok, true);
  assert.deepEqual(sent.at(-1), change);
});

test("合同允许显式未定义的可选理由，传输时按省略保留旧理由", async () => {
  let sent;
  const f = setup({ request: async (...args) => { sent = args[3]; return { status: 200, body: reviewSnapshot() }; } });
  const input = { ...changes[5], reason: undefined };
  assert.equal((await f.invoke("editReview1", projectId, input)).ok, true);
  assert.deepEqual(sent, changes[5]);
  assert.equal(Object.hasOwn(sent, "reason"), false);
  assert.equal(Object.hasOwn(input, "reason"), true);
});

test("确认无需付费会话准备，仅返回新总览且不续跑", async () => {
  const sent = [];
  const f = setup({ session: { withCredentials() { assert.fail("审核不能准备付费会话"); } },
    request: async (...args) => { sent.push(args.slice(1)); return { status: 200, body: overview() }; } });
  assert.deepEqual(await f.invoke("approveReview1", projectId), { ok: true, data: overview() });
  assert.deepEqual(sent, [["POST", `/projects/${projectId}/review1/approve`, undefined]]);
});

test("服务端繁忙、字段问题和示例拒写保留原代码及定位", async () => {
  for (const [status, issue] of [
    [409, { code: "project_busy", where: "projectId", message: "作品正在使用中。", target: null }],
    [422, fieldIssue],
    [403, { code: "read_only_example", where: "projectId", message: "示例作品只读。", target: null }],
  ]) {
    const sent = [];
    const f = setup({ request: async (...args) => { sent.push(args.slice(1)); return { status, body: { issues: [issue] } }; } });
    const id = status === 403 ? "example-webnovel" : projectId;
    for (const change of changes) {
      assert.deepEqual(await f.invoke("editReview1", id, change), { ok: false, issues: [issue] });
    }
    assert.deepEqual(await f.invoke("approveReview1", id), { ok: false, issues: [issue] });
    assert.equal(sent.length, 7);
    assert.ok(sent.every(call => call[1].startsWith(`/projects/${id}/review1/`)));
  }
});

test("错误来源及额外参数在准备连接前拒绝", async () => {
  const f = setup({ ready: () => assert.fail("拒绝请求不应启动后端") });
  for (const [method, args] of [["editReview1", [projectId, changes[0]]], ["approveReview1", [projectId]]]) {
    const handler = f.handlers.get(`jingshu:${method}`);
    for (const event of [{ ...f.event, senderFrame: {} }, { ...f.event, sender: {} }]) {
      assert.equal((await handler(event, ...args)).issues[0].code, "untrusted_sender");
    }
    assert.equal((await f.invoke(method, ...args, "多余参数")).issues[0].code, "invalid_input");
    assert.equal((await f.invoke(method)).issues[0].code, "invalid_input");
  }
  assert.equal(f.calls.length, 0);
});

test("路径和 URL 不能作为作品或目标编号传给 HTTP", async () => {
  const f = setup();
  for (const value of ["../secret", "file:///tmp/文件", "http://127.0.0.1:9876", "a?token=x", null]) {
    assert.equal((await f.invoke("approveReview1", value)).issues[0].code, "invalid_input");
    assert.equal((await f.invoke("editReview1", value, changes[0])).issues[0].code, "invalid_input");
    for (const [index, key] of [[1, "plotPointId"], [2, "characterId"], [3, "locationId"], [4, "episodeId"], [5, "plotPointId"]]) {
      assert.equal((await f.invoke("editReview1", projectId, { ...changes[index], [key]: value })).issues[0].code, "invalid_input");
    }
  }
  assert.equal(f.calls.length, 0);
});

test("六种联合拒绝未知字段、缺失字段和错误类型", async () => {
  const f = setup();
  const bad = [null, [], {}, { kind: "writeFile", path: "/tmp/文件" }];
  for (const change of changes) {
    bad.push({ ...change, path: "任意路径" });
    for (const key of Object.keys(change)) {
      const missing = { ...change }; delete missing[key]; bad.push(missing);
    }
    if (change.values) {
      bad.push({ ...change, values: { ...change.values, hidden: true } });
      for (const key of Object.keys(change.values)) {
        const values = { ...change.values }; delete values[key]; bad.push({ ...change, values });
      }
    }
  }
  for (const values of [
    { ...changes[0].values, paragraphs: [1] }, { ...changes[0].values, paragraphs: [1, 1.5] },
    { ...changes[0].values, importance: "unknown" }, { ...changes[0].values, characters: [7] },
    { ...changes[0].values, location: 7 },
  ]) bad.push({ ...changes[0], values });
  bad.push({ ...changes[0], chapter: NaN }, { ...changes[1], chapter: "1" },
    { ...changes[2], values: { ...changes[2].values, role: "unknown" } },
    { ...changes[2], values: { ...changes[2].values, appearanceBasis: "unknown" } },
    { ...changes[3], values: { ...changes[3].values, descriptionBasis: "unknown" } },
    { ...changes[4], values: { ...changes[4].values, plotPointIds: ["../other"] } },
    { ...changes[5], decision: "unknown" }, { ...changes[5], mergedInto: "http://evil/" },
    { ...changes[5], reason: 5 });
  for (const change of bad) assert.equal((await f.invoke("editReview1", projectId, change)).issues[0].code, "invalid_input");
  assert.equal(f.calls.length, 0);
});

test("正文、占位、空集合和业务冲突交给 Python 裁决", async () => {
  const sent = [];
  const f = setup({ request: async (...args) => { sent.push(args[3]); return { status: 422, body: { issues: [fieldIssue] } }; } });
  for (const change of [
    { ...changes[0], values: { ...changes[0].values, summary: "故事中的 https://example.org 与 /Users/虚构 是正文", paragraphs: [9, 1], characters: [] } },
    { ...changes[2], characterId: "C00", values: { ...changes[2].values, role: "extra", appearance: "" } },
    { ...changes[4], values: { ...changes[4].values, plotPointIds: [] } },
    { ...changes[5], decision: "merge", mergedInto: null },
  ]) {
    assert.deepEqual(await f.invoke("editReview1", projectId, change), { ok: false, issues: [fieldIssue] });
    assert.deepEqual(sent.at(-1), change);
  }
});

test("稀疏数组在发送前拒绝，不能被 JSON 偷换成 null", async () => {
  const f = setup();
  const holes = new Array(2);
  for (const change of [
    { ...changes[0], values: { ...changes[0].values, paragraphs: holes } },
    { ...changes[0], values: { ...changes[0].values, characters: holes } },
    { ...changes[2], values: { ...changes[2].values, aliases: holes } },
    { ...changes[4], values: { ...changes[4].values, plotPointIds: holes } },
  ]) assert.equal((await f.invoke("editReview1", projectId, change)).issues[0].code, "invalid_input");
  assert.equal(f.calls.length, 0);
});

test("写请求超时或响应失效不自动重发且不泄漏异常", async () => {
  for (const method of ["editReview1", "approveReview1"]) {
    let calls = 0;
    const f = setup({ request: async () => { calls++; throw new Error("超时 /private/fictional token=fictional"); } });
    const result = await f.invoke(method, projectId, ...(method === "editReview1" ? [changes[0]] : []));
    assert.equal(result.issues[0].code, "backend_request_failed");
    assert.doesNotMatch(JSON.stringify(result), /private|fictional/);
    assert.equal(calls, 1);
  }
});

test("编译后的 preload 暴露两个固定审核方法并完整回传问题", async () => {
  const calls = [];
  let api;
  const source = await readFile(new URL("../dist-electron/preload.cjs", import.meta.url), "utf8");
  runInNewContext(source, { exports: {}, require: name => {
    assert.equal(name, "electron");
    return { contextBridge: { exposeInMainWorld: (name, value) => { assert.equal(name, "jingshu"); api = value; } },
      ipcRenderer: { invoke: async (...args) => { calls.push(args); return { ok: false, issues: [fieldIssue] }; } } };
  } });
  assert.equal(typeof api.editReview1, "function");
  assert.equal(typeof api.approveReview1, "function");
  assert.deepEqual(await api.editReview1(projectId, changes[5]), { ok: false, issues: [fieldIssue] });
  assert.deepEqual(await api.approveReview1(projectId), { ok: false, issues: [fieldIssue] });
  assert.deepEqual(calls, [["jingshu:editReview1", projectId, changes[5]], ["jingshu:approveReview1", projectId]]);
  for (const name of ["request", "invoke", "readFile", "writeFile"]) assert.equal(api[name], undefined);
});

test("页面调用审核方法时多传参数也被拒绝，不能静默执行写入", async () => {
  const f = setup();
  let api;
  runInNewContext(await readFile(new URL("../dist-electron/preload.cjs", import.meta.url), "utf8"), {
    exports: {}, require: () => ({ contextBridge: { exposeInMainWorld: (_name, value) => { api = value; } },
      ipcRenderer: { invoke: (channel, ...args) => f.handlers.get(channel)(f.event, ...args) } }),
  });
  for (const [method, args] of [["editReview1", [projectId, changes[0]]], ["approveReview1", [projectId]]]) {
    const result = await api[method](...args, "不允许的参数");
    assert.equal(result.issues[0].code, "invalid_input");
  }
  assert.equal(f.calls.length, 0);
});
