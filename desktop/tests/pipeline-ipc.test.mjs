import assert from "node:assert/strict";
import { test } from "node:test";
import { registerPipelineIPC } from "../dist-electron/pipeline-ipc.js";
import { fixture } from "./bridge-fixture.mjs";

const jobId = "550e8400-e29b-41d4-a716-446655440001";
const projectId = "550e8400-e29b-41d4-a716-446655440002";
const snapshot = { jobId, projectId, action: "run", state: "running", currentKey: "n1/ch01", lastSeq: 1,
  ran: [], skipped: [], spentYuan: 0, stoppedAt: null, message: "正在运行", issues: [] };

test("分镜重生成沿原报价与启动方法，中文覆盖项和同一次确认原样绑定", async () => {
  const quote = { quoteId: jobId, projectId, request: { action: "rerun", key: "n5/E01" }, scope: "unit",
    calls: 1, maxCalls: 3, expectedCostYuan: 0.01, maxCostYuan: 0.03, runLimitYuan: 10, lines: [],
    detail: "将重新生成本集。", humanChanges: ["第 1 场 · 镜 02", "第 1 场 · 镜 01（已删除）"], canStart: true, blockedIssues: [] };
  const sent = [];
  const nextQuoteId = "550e8400-e29b-41d4-a716-446655440003";
  let estimates = 0;
  const issue = code => ({ code, where: "quoteId", message: code === "human_changes" ? "请确认覆盖人工修改。" : "作品已变化，请重新报价。" });
  const f = fixture(registerPipelineIPC, { request: async (_connection, method, path, body) => {
    sent.push([method, path, body]);
    if (path.endsWith("/estimate")) return { status: 200, body: { ...quote, quoteId: estimates++ === 0 ? jobId : nextQuoteId } };
    if (!body.force) return { status: 409, body: { issues: [issue("human_changes")] } };
    if (body.quoteId !== nextQuoteId) return { status: 409, body: { issues: [issue("quote_changed")] } };
    return { status: 200, body: { ...snapshot, action: "rerun", currentKey: "n5/E01" } };
  } });
  assert.deepEqual(await f.invoke("estimateProject", projectId, quote.request), { ok: true, data: quote });
  assert.equal(sent.length, 1, "报价不能自动启动");
  const input = { projectId, quoteId: quote.quoteId, requestId: "同一次确认", force: false };
  assert.deepEqual((await f.invoke("startProjectJob", input)).issues, [issue("human_changes")]);
  assert.deepEqual((await f.invoke("startProjectJob", { ...input, force: true })).issues, [issue("quote_changed")]);
  const refreshed = await f.invoke("estimateProject", projectId, quote.request);
  assert.deepEqual(refreshed, { ok: true, data: { ...quote, quoteId: nextQuoteId } });
  const confirmed = { ...input, quoteId: refreshed.data.quoteId, requestId: "更新报价后的确认", force: true };
  const first = await f.invoke("startProjectJob", confirmed);
  assert.equal(first.ok, true);
  assert.deepEqual(await f.invoke("startProjectJob", confirmed), first);
  assert.equal(sent.filter(([, path]) => path.endsWith("/jobs")).length, 3);
  assert.deepEqual(sent.at(-1), ["POST", `/projects/${projectId}/jobs`, { quoteId: nextQuoteId, requestId: confirmed.requestId, force: true }]);
  f.registered.observe({ ...first.data, state: "finished" });
});

test("启动请求发出前占位，同一请求复用等待，其他请求不发送", async () => {
  let finish;
  const f = fixture(registerPipelineIPC, { request: (...args) => { f.calls.push(args); return new Promise(done => { finish = done; }); } });
  const input = { projectId, quoteId: jobId, requestId: "作者的一次确认", force: false };
  const first = f.invoke("startProjectJob", input);
  const repeat = f.invoke("startProjectJob", input);
  assert.equal((await f.invoke("startProjectJob", { ...input, requestId: "另一次" })).issues[0].code, "job_busy");
  assert.equal(f.calls.length, 1);
  finish({ status: 200, body: snapshot });
  assert.deepEqual(await first, { ok: true, data: snapshot });
  assert.deepEqual(await repeat, { ok: true, data: snapshot });
  assert.deepEqual(f.calls[0].slice(1), ["POST", `/projects/${projectId}/jobs`, {
    quoteId: jobId, requestId: input.requestId, force: false,
  }]);
});

test("运行只允许固定动作和产物键，不接受额外金额或任意地址", async () => {
  const f = fixture(registerPipelineIPC);
  for (const request of [{ action: "exec", command: "x" }, { action: "run", maxCost: 0 }, { action: "rerun", key: "../file" }]) {
    assert.equal((await f.invoke("estimateProject", projectId, request)).ok, false);
  }
  assert.equal((await f.invoke("stopJob", "http://127.0.0.1:1")).ok, false);
  assert.equal(f.calls.length, 0);
});

test("订阅只转发指定任务的合法数据，退订和窗口销毁释放连接", () => {
  const streams = [];
  const f = fixture(registerPipelineIPC, { subscribe: (_connection, id, after, message, error) => {
    const stream = { id, after, message, error, closed: false };
    streams.push(stream);
    return () => { stream.closed = true; };
  } });
  const watch = f.listeners.get("jingshu:watchJob");
  const unwatch = f.listeners.get("jingshu:unwatchJob");
  watch(f.event, "sub-1", jobId, 0);
  watch(f.event, "sub-2", projectId, 0);
  streams[0].message({ kind: "event", event: { jobId, seq: 1, type: "start", snapshot } });
  assert.equal(f.calls[0][1], "jingshu:job-stream:sub-1");
  assert.deepEqual(f.calls[0][2], { kind: "event", event: { jobId, seq: 1, type: "start", snapshot } });
  streams[1].message({ kind: "snapshot", snapshot });
  assert.equal(f.calls[1][2].kind, "error");
  assert.equal(streams[1].closed, true);
  unwatch(f.event, "sub-1");
  assert.equal(streams[0].closed, true);
  watch(f.event, "sub-3", jobId, 0);
  f.sender.emit("destroyed");
  assert.equal(streams[2].closed, true);
  assert.equal(f.calls.some(call => JSON.stringify(call).includes("虚构令牌")), false);
});

test("后端换代释放订阅，子框架与非法游标不能建立连接", () => {
  const abort = new AbortController();
  const connection = { port: 1234, token: "虚构令牌", signal: abort.signal };
  let opened = 0;
  let closed = 0;
  const f = fixture(registerPipelineIPC, { connection: () => connection, subscribe: () => { opened++; return () => closed++; } });
  const watch = f.listeners.get("jingshu:watchJob");
  watch({ ...f.event, senderFrame: {} }, "sub-1", jobId, 0);
  watch(f.event, "sub-2", jobId, -1);
  assert.equal(opened, 0);
  watch(f.event, "sub-3", jobId, 0);
  abort.abort();
  assert.equal(closed, 1);
});

test("游标已经包含终态时，SSE 正常结束通过查询补权威快照", async () => {
  let lost;
  const f = fixture(registerPipelineIPC, {
    request: async () => ({ status: 200, body: { ...snapshot, state: "finished", message: "已完成" } }),
    subscribe: (_connection, _job, _after, _message, error) => { lost = error; return () => {}; },
  });
  f.listeners.get("jingshu:watchJob")(f.event, "sub-finished", jobId, 1);
  lost();
  await new Promise(done => setImmediate(done));
  assert.equal(f.calls.length, 1);
  assert.equal(f.calls[0][2].kind, "snapshot");
  assert.equal(f.calls[0][2].snapshot.state, "finished");
});

const input = { projectId, quoteId: jobId, requestId: "同一次确认", force: false };
test("活动占位持续到权威终态，启动中的停止等待编号并只请求一次", async () => {
  const start = Promise.withResolvers();
  const cancel = Promise.withResolvers();
  const f = fixture(registerPipelineIPC, { request: async (_conn, method, path) => {
    f.calls.push([method, path]);
    if (path.endsWith("/cancel")) return cancel.promise;
    if (method === "GET") return { status: 200, body: { ...snapshot, state: "cancelled" } };
    return start.promise;
  } });
  const response = f.invoke("startProjectJob", input);
  assert.equal(f.registered.isActive(), true);
  f.registered.blockStarts();
  f.registered.requestBoundaryStop();
  const idle = f.registered.waitForIdle();
  assert.equal(f.calls.length, 1);
  start.resolve({ status: 200, body: snapshot });
  await response;
  await new Promise(done => setImmediate(done));
  assert.ok(f.calls.some(([method, path]) => method === "POST" && path.endsWith("/cancel")));
  cancel.resolve({ status: 200, body: { ...snapshot, state: "stop_requested" } });
  await new Promise(done => setImmediate(done));
  assert.equal(f.registered.isActive(), true);
  await f.invoke("getJob", jobId);
  await idle;
  assert.equal(f.registered.isActive(), false);
  assert.equal((await f.invoke("startProjectJob", input)).ok, false);
});

test("启动回执丢失只核对本次确认，查回作业后等待终态", async () => {
  const checked = Promise.withResolvers();
  const f = fixture(registerPipelineIPC, { request: async (_conn, method, path, body) => {
    f.calls.push([method, path, body]);
    if (path.endsWith("/resolve")) return checked.promise;
    if (method === "GET") return { status: 200, body: { ...snapshot, state: "finished" } };
    throw new Error("模拟收到开始后断流");
  } });
  assert.equal((await f.invoke("startProjectJob", input)).ok, false);
  assert.equal(f.registered.isActive(), true);
  assert.equal((await f.invoke("startProjectJob", { ...input, requestId: "另一次确认" })).issues[0].code, "job_busy");
  assert.deepEqual(f.calls[1], ["POST", `/projects/${projectId}/jobs/resolve`, {
    requestId: input.requestId, force: input.force, quoteId: input.quoteId }]);
  checked.resolve({ status: 200, body: snapshot });
  await new Promise(done => setImmediate(done));
  assert.equal((await f.invoke("startProjectJob", input)).data.jobId, jobId);
  await f.invoke("getJob", jobId);
  assert.equal(f.registered.isActive(), false);
  assert.equal(f.calls.filter(([,path]) => path.endsWith("/jobs")).length, 1);
});

test("开始前还在等待钥匙串时选择停止后退出，可立即释放活动且迟到授权不会发起运行", async () => {
  const authorization = Promise.withResolvers();
  const f = fixture(registerPipelineIPC, { session: { withCredentials: async (_kind, _active, send) => {
    await authorization.promise;
    return send();
  } } });
  const response = f.invoke("startProjectJob", input);
  assert.equal(f.registered.isActive(), true);
  f.registered.blockStarts();
  f.registered.requestBoundaryStop();
  await f.registered.waitForIdle();
  assert.equal(f.registered.isActive(), false);
  authorization.resolve();
  assert.equal((await response).issues[0].code, "app_quitting");
  assert.equal(f.calls.length, 0);
});

test("示例运行的回执无法解析，查证确认只读拒绝后释放占位", async () => {
  const issue = { code: "read_only_example", where: "projectId", message: "示例作品只供浏览。" };
  const f = fixture(registerPipelineIPC, { request: async (_conn, _method, path) => {
    f.calls.push(path);
    return path.endsWith("/resolve")
      ? { status: 403, body: { issues: [issue] } } : { status: 200, body: { invalid: true } };
  } });
  const response = await f.invoke("startProjectJob", { ...input, projectId: "example-webnovel" });
  assert.equal(response.issues[0].code, "backend_request_failed");
  await new Promise(done => setImmediate(done));
  assert.equal(f.registered.isActive(), false);
  assert.deepEqual(f.calls, ["/projects/example-webnovel/jobs", "/projects/example-webnovel/jobs/resolve"]);
});

test("页面未订阅时刚结束的任务先核实终态，换密钥报价可以立即更新实例", async () => {
  let observedActive;
  const f = fixture(registerPipelineIPC, {
    session: { withCredentials: async (kind, active, run) => {
      if (kind === "quote") { observedActive = await active(); return { ok: true, data: null }; }
      return run();
    } },
    request: async (_conn, method) => ({ status: 200, body: method === "GET" ? { ...snapshot, state: "finished" } : snapshot }),
  });
  await f.invoke("startProjectJob", input);
  assert.equal(f.registered.isActive(), true);
  await f.invoke("estimateProject", projectId, { action: "run" });
  assert.equal(observedActive, false);
});
