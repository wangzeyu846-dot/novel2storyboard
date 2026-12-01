import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { runInNewContext } from "node:vm";
import { test } from "node:test";
import { fixture } from "./bridge-fixture.mjs";
import { episodeId, episodeSnapshot, fieldIssue, operations, projectId, shotId, values } from "./review2-fixture.mjs";

const bridge = await import("../dist-electron/review2-ipc.js").catch(error => {
  if (error.code === "ERR_MODULE_NOT_FOUND") return {};
  throw error;
});
function setup(overrides) {
  assert.equal(typeof bridge.registerReview2IPC, "function", "四个分镜方法必须注册真实桥接");
  return fixture(bridge.registerReview2IPC, overrides);
}
async function preload(invoke) {
  let api;
  runInNewContext(await readFile(new URL("../dist-electron/preload.cjs", import.meta.url), "utf8"), {
    exports: {}, require: name => {
      assert.equal(name, "electron");
      return { contextBridge: { exposeInMainWorld: (_name, value) => { api = value; } }, ipcRenderer: { invoke } };
    },
  });
  return api;
}

for (const [method, args, suffix, body] of operations) {
  test(`${method} 固定往返完整快照，不准备密钥、报价或任务`, async () => {
    const sent = [];
    const f = setup({ session: { withCredentials() { assert.fail("免费审核不得准备付费会话"); } },
      request: async (...args) => { sent.push(args.slice(1)); return { status: 200, body: episodeSnapshot() }; } });
    const api = await preload((channel, ...args) => f.handlers.get(channel)(f.event, ...args));
    assert.equal(typeof api[method], "function");
    assert.deepEqual(await api[method](projectId, ...args), { ok: true, data: episodeSnapshot() });
    assert.deepEqual(sent, [["POST", `/projects/${projectId}/episodes/${episodeId}/${suffix}`, body]]);
    for (const name of ["invoke", "request", "readFile", "writeFile", "regenerateEpisode"]) assert.equal(api[name], undefined);
  });
}

test("四方法保留逐条中文问题、集和镜头定位，示例与忙作品不伪装成功", async () => {
  for (const [status, issues] of [
    [422, [fieldIssue, { code: "needs_human", where: shotId, message: "请补全内容后点‘标记为已处理’。", target: { section: "shot", episodeId, shotId } }]],
    [409, [{ code: "project_busy", where: "projectId", message: "作品正在使用中。", target: null }]],
    [409, [{ code: "episode_shot_missing", where: episodeId, message: "目标镜头已不存在，请刷新。", target: { section: "episode", episodeId } }]],
    [409, [{ code: "project_unreadable", where: episodeId, message: "作品文件无法读取，请检查。", target: { section: "episode", episodeId } }]],
    [403, [{ code: "read_only_example", where: "projectId", message: "示例作品只读。", target: null }]],
  ]) {
    const f = setup({ request: async () => ({ status, body: { issues } }) });
    const api = await preload((channel, ...args) => f.handlers.get(channel)(f.event, ...args));
    for (const [method, args] of operations) {
      assert.deepEqual(await api[method](status === 403 ? "example-webnovel" : projectId, ...args), { ok: false, issues });
    }
  }
});

test("请求格式业务范围由 Python 定位，作者正文不得清洗或截断", async () => {
  const sent = [];
  const f = setup({ request: async (...args) => { sent.push(args[3]); return { status: 422, body: { issues: [fieldIssue] } }; } });
  for (const change of [
    { summary: "长".repeat(31) }, { keyframe: "" }, { durationSec: 0.5 }, { durationSec: -1 },
    { action: "故事正文包含 https://example.org 与 /Users/虚构" },
    { characters: [] }, { characters: [{ characterId: "C00", expression: "", posePosition: "" }] },
    { characters: [{ characterId: "未知角色", expression: "自然", posePosition: "画面内" }] },
    { dialogues: ["", "额外台词仍交核心按原顺序处理"] },
  ]) {
    const input = { ...values, ...change };
    assert.deepEqual(await f.invoke("editEpisodeShot", projectId, episodeId, shotId, input), { ok: false, issues: [fieldIssue] });
    assert.deepEqual(sent.at(-1), input);
  }
});

test("四方法校验主框架和参数个数，真实 preload 不静默丢掉多余参数", async () => {
  const f = setup({ ready: () => assert.fail("无效请求不应准备连接") });
  const api = await preload((channel, ...args) => f.handlers.get(channel)(f.event, ...args));
  for (const [method, args] of operations) {
    const handler = f.handlers.get(`jingshu:${method}`);
    for (const event of [{ ...f.event, senderFrame: {} }, { ...f.event, sender: {} }]) {
      assert.equal((await handler(event, projectId, ...args)).issues[0].code, "untrusted_sender");
    }
    assert.equal((await api[method](projectId, ...args, "额外参数")).issues[0].code, "invalid_input");
    assert.equal((await api[method](projectId)).issues[0].code, "invalid_input");
  }
  assert.equal(f.calls.length, 0);
});

test("非法作品、集和镜头编号及跨集镜头在请求前拒绝", async () => {
  const f = setup({ ready: () => assert.fail("非法编号不应准备连接") });
  for (const bad of ["../secret", "file:///tmp/文件", "http://127.0.0.1:9", "E01?run=1", null, undefined]) {
    for (const [method, args] of operations) {
      assert.equal((await f.invoke(method, bad, ...args)).issues[0].code, "invalid_input");
      assert.equal((await f.invoke(method, projectId, bad, ...args.slice(1))).issues[0].code, "invalid_input");
    }
    assert.equal((await f.invoke("deleteEpisodeShot", projectId, episodeId, bad)).issues[0].code, "invalid_input");
  }
  for (const sid of ["E02-S01-K02", "E01-S1-K02", "E01-S01-002", "E01-S01-K" + "1".repeat(100)]) {
    assert.equal((await f.invoke("deleteEpisodeShot", projectId, episodeId, sid)).issues[0].code, "invalid_input");
  }
  assert.equal(f.calls.length, 0);
});

test("完整作者字段白名单拒绝缺项、受保护字段、稀疏数组和非有限数", async () => {
  const f = setup({ ready: () => assert.fail("非法形状不应准备连接") });
  const bad = [null, [], {}, { ...values, status: "approved" }, { ...values, force: true }];
  for (const key of Object.keys(values)) {
    const missing = { ...values }; delete missing[key]; bad.push(missing);
  }
  for (const field of ["summary", "keyframe", "action"]) bad.push({ ...values, [field]: 1 });
  for (const field of ["shotSize", "cameraAngle", "cameraMovement", "beat"]) bad.push({ ...values, [field]: "unknown" });
  for (const durationSec of [NaN, Infinity, -Infinity, "3", null, true]) bad.push({ ...values, durationSec });
  for (const field of ["characters", "dialogues"]) bad.push({ ...values, [field]: new Array(2) });
  bad.push({ ...values, dialogues: [1] });
  for (const change of [{ outfitId: "O02" }, { expression: 1 }, { characterId: 1 }, { posePosition: null }]) {
    bad.push({ ...values, characters: [{ ...values.characters[0], ...change }] });
  }
  for (const input of bad) assert.equal((await f.invoke("editEpisodeShot", projectId, episodeId, shotId, input)).issues[0].code, "invalid_input");
  assert.equal(f.calls.length, 0);
});

test("四类写请求超时各只发送一次，并隐藏内部异常", async () => {
  for (const [method, args] of operations) {
    let calls = 0;
    const f = setup({ request: async () => { calls++; throw new Error("超时 /private/fictional token=fictional"); } });
    const result = await f.invoke(method, projectId, ...args);
    assert.equal(result.issues[0].code, "backend_request_failed");
    assert.doesNotMatch(JSON.stringify(result), /private|fictional/);
    assert.equal(calls, 1);
  }
});
