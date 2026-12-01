import assert from "node:assert/strict";
import { test } from "node:test";
import { fixture } from "./bridge-fixture.mjs";


test("作品接口只接受主框架，选择取消不读文件不请求服务", async () => {
  const f = fixture();
  assert.deepEqual(await f.invoke("selectNovelFile"), { ok: true, data: null });
  for (const handler of f.handlers.values()) {
    const result = await handler({ ...f.event, senderFrame: {} });
    assert.equal(result.ok, false);
    assert.equal(result.issues[0].code, "untrusted_sender");
  }
  assert.equal(f.calls.length, 0);
});

test("作品固定路由拒绝路径、端口、非法枚举与多余参数", async () => {
  const f = fixture();
  for (const id of ["../other", "http://127.0.0.1:9876", "x?token=bad", null]) {
    assert.equal((await f.invoke("getProjectParameters", id)).ok, false);
  }
  const id = "550e8400-e29b-41d4-a716-446655440000";
  assert.equal((await f.invoke("updateProjectParameters", id, {
    durationSec: [60, 90], shots: [15, 25], aspectRatio: "1:1", styleNote: "", maxCostPerRun: 10,
  })).ok, false);
  assert.equal((await f.invoke("listProjects", "任意路径")).ok, false);
  assert.equal(f.calls.length, 0);
  assert.deepEqual(await f.invoke("listProjects"), { ok: true, data: [] });
  assert.deepEqual(f.calls[0].slice(1), ["GET", "/projects", undefined]);
});

test("未知后端读取接口明确报不可用，原始异常不会穿透", async () => {
  const f = fixture(undefined, { request: async () => ({ status: 404, body: {
    issues: [{ code: "http_error", where: "request", message: "未找到请求的接口。" }],
  } }) });
  const result = await f.invoke("getProjectOverview", "550e8400-e29b-41d4-a716-446655440000");
  assert.equal(result.ok, false);
  assert.equal(result.issues[0].code, "m1_unavailable");
  const broken = fixture(undefined, { request: async () => { throw new Error("secret /private/file"); } });
  assert.doesNotMatch(JSON.stringify(await broken.invoke("listProjects")), /secret|private/);
});

test("首次读取等待当前后端启动，M0 包明确回退不可用", async () => {
  let ready = false;
  let finish;
  const boot = new Promise(done => { finish = done; });
  const connection = { signal: new AbortController().signal };
  const f = fixture(undefined, { connection: () => ready ? connection : undefined, ready: () => boot });
  const response = f.invoke("listProjects");
  assert.equal(f.calls.length, 0);
  ready = true;
  finish();
  assert.deepEqual(await response, { ok: true, data: [] });
  const m0 = fixture(undefined, { enabled: false });
  assert.equal((await m0.invoke("listProjects")).issues[0].code, "m1_unavailable");
  assert.equal(m0.calls.length, 0);
});
