import assert from "node:assert/strict";
import { test } from "node:test";
import { isDashboardGetPath } from "../dist-electron/dashboard-input.js";
import { registerDashboardIPC } from "../dist-electron/dashboard-ipc.js";
import { fixture } from "./bridge-fixture.mjs";

const projectId = "10000000-0000-4000-a000-000000000001";
const otherId = "10000000-0000-4000-a000-000000000002";
const query = { scope: "project", range: "last7Days", projectId };
const all = { scope: "all", range: "all" };
const exampleId = "example-webnovel";
const projectPath = `/dashboard?scope=project&range=last7Days&projectId=${projectId}`;
const allPath = "/dashboard?scope=all&range=all";
const examplePath = `/dashboard?scope=project&range=all&projectId=${exampleId}`;
const evaluationPath = "/dashboard/evaluation";

function dashboard({ scope, range, projectId: id } = all) {
  return {
    scope, range, projectId: id ?? null, isExample: id === exampleId,
    capturedAt: "2026-11-28T03:00:00+00:00", recordingSince: null,
    state: "ok", reason: null, message: null,
    coverage: {
      projectCount: id ? 1 : 0, availableProjects: id ? 1 : 0, unavailableProjects: 0,
      invalidRecords: 0, gapEvents: 0, simulatedResponses: 0, unknownSourceResponses: 0,
      datedResponses: 0, earliestVisibleAt: null, latestVisibleAt: null, completeHistory: false,
      note: "历史记录未覆盖全部时间。",
    },
    dateUnknownCount: 0,
    dateUnknownCost: {
      key: "estimated_cost", label: "已记录估算费用", state: "ok",
      value: 0, numerator: 0, denominator: null, unit: "yuan", source: "history",
      knownCount: 0, unknownCount: 0, note: "仅估算已知响应。",
    },
    historical: [], selectedResponses: [], recorded: [], legacy: [], current: [],
    groups: [], trend: [], unavailableProjects: [], partialProjects: [], example: null,
  };
}

const evaluation = {
  state: "ok", reason: null, message: null, schemaVersion: 1, sources: [], groups: [],
};

function setup(overrides = {}) {
  return fixture(registerDashboardIPC, overrides);
}

test("只允许看板固定 GET 路径和参数的规范形式", () => {
  for (const path of [projectPath, allPath, examplePath, evaluationPath]) {
    assert.equal(isDashboardGetPath(path), true, path);
  }
  for (const path of [
    "/dashboard", "/dashboard?scope=all", "/dashboard?range=all&scope=all",
    "/dashboard?scope=all&range=all&scope=all", "/dashboard?scope=all&range=all&projectId=",
    "/dashboard?scope=all&range=last30Days", "/dashboard?scope=all&range=%61ll",
    "/dashboard?scope=all&range=all#x", "/dashboard?scope=all&range=all&",
    "/dashboard/evaluation?extra=1", "/dashboard/evaluation/",
    `http://127.0.0.1:4444${allPath}`,
    "/dashboard?scope=project&range=all&projectId=../目录",
  ]) {
    assert.equal(isDashboardGetPath(path), false, path);
  }
});

test("两个通道只用已存在的连接向固定 GET 发送零正文请求", async () => {
  const started = [];
  const calls = [];
  const f = setup({
    ready: async () => started.push("不应启动或加载凭据"),
    request: async (...args) => {
      calls.push(args);
      const path = args[2];
      const body = path === evaluationPath ? evaluation
        : path === projectPath ? dashboard(query)
        : path === examplePath ? dashboard({ ...all, scope: "project", projectId: exampleId })
        : dashboard();
      return { status: 200, body };
    },
  });
  assert.deepEqual([...f.handlers.keys()], ["jingshu:getDashboard", "jingshu:getEvaluationDashboard"]);
  for (const [method, args, body] of [
    ["getDashboard", [query], dashboard(query)],
    ["getDashboard", [all], dashboard()],
    ["getDashboard", [{ ...all, scope: "project", projectId: exampleId }],
      dashboard({ ...all, scope: "project", projectId: exampleId })],
    ["getEvaluationDashboard", [], evaluation],
  ]) {
    assert.deepEqual(await f.invoke(method, ...args), { ok: true, data: body });
  }
  assert.deepEqual(calls, [projectPath, allPath, examplePath, evaluationPath].map(path =>
    [f.connection, "GET", path, undefined]));
  assert.deepEqual(started, []);
  assert.equal(f.listeners.size, 0);
});

test("来源、精确参数数量及对象字段在任何后端请求前检查", async () => {
  const f = setup();
  const handler = f.handlers.get("jingshu:getDashboard");
  const evalHandler = f.handlers.get("jingshu:getEvaluationDashboard");
  for (const event of [
    { ...f.event, senderFrame: { url: f.event.senderFrame.url } },
    { ...f.event, sender: {} },
    { ...f.event, senderFrame: null },
  ]) {
    assert.equal((await handler(event, all)).issues[0].code, "unauthorized");
    assert.equal((await evalHandler(event)).issues[0].code, "unauthorized");
  }

  let getterTouched = false;
  const getter = { ...all };
  Object.defineProperty(getter, "range", {
    enumerable: true, get() { getterTouched = true; return "all"; },
  });
  const hidden = { ...all };
  Object.defineProperty(hidden, "path", { value: "/私有路径" });
  for (const args of [
    [], [all, undefined], [all, "多一个"], [null], [undefined], [[all]],
    [{ scope: "all" }], [{ scope: "all", range: undefined }], [{ ...all, range: "last30Days" }],
    [{ ...all, projectId: undefined }], [{ ...all, projectId }], [{ ...all, path: "/私有路径" }],
    [{ ...all, url: "https://fixture.invalid" }], [{ ...all, apiKey: "虚构密钥" }],
    [{ ...all, [Symbol("私有字段")]: "不可传出" }], [Object.create(all)], [getter], [hidden],
    [{ ...query, projectId: "../私有路径" }], [{ ...query, projectId: "https://fixture.invalid" }],
    [{ ...query, projectId: projectId.toUpperCase() }],
    [{ scope: "project", range: "all" }],
  ]) {
    const result = await f.invoke("getDashboard", ...args);
    assert.equal(result.issues[0].code, "invalid_parameter");
    assert.doesNotMatch(JSON.stringify(result), /私有路径|虚构密钥|fixture\.invalid/);
  }
  assert.equal(getterTouched, false);
  for (const argument of [undefined, null, "路径", {}]) {
    assert.equal((await f.invoke("getEvaluationDashboard", argument)).issues[0].code, "invalid_parameter");
  }
  assert.deepEqual(f.calls, []);
});

test("后端错误保留冻结合同，旧版本、服务未连接、超时和坏回包使用安全的不可用结果", async () => {
  const issue = {
    code: "invalid_parameter", where: "request", message: "看板包含不支持或重复的查询参数。",
  };
  const invalid = setup({ request: async () => ({ status: 422, body: { issues: [issue] } }) });
  assert.deepEqual(await invalid.invoke("getDashboard", all), { ok: false, issues: [issue] });

  const badIssue = { ...issue, code: "arbitrary_code", where: "/私有路径", message: "虚构密钥" };
  const unavailable = [
    setup({ connection: () => undefined }),
    setup({ request: async () => ({ status: 404, body: { detail: "Not Found" } }) }),
    setup({ request: async () => ({ status: 404, body: { issues: [
      { code: "http_error", where: "request", message: "未找到请求的本地服务接口。" },
    ] } }) }),
    setup({ request: async () => { throw new Error("超时与虚构密钥"); } }),
    setup({ request: async () => ({ status: 200, body: { ...evaluation, path: "/私有路径" } }) }),
    setup({ request: async () => ({ status: 500, body: { issues: [badIssue] } }) }),
  ];
  for (const f of unavailable) {
    const result = await f.invoke("getEvaluationDashboard");
    assert.equal(result.issues[0].code, "dashboard_unavailable");
    assert.doesNotMatch(JSON.stringify(result), /Not Found|私有路径|虚构密钥|arbitrary_code/);
  }
});

test("合法的成功响应也不能串作品、范围或新换的后端连接", async () => {
  for (const body of [dashboard(), dashboard({ ...query, projectId: otherId }), dashboard({ ...query, range: "all" })]) {
    const f = setup({ request: async () => ({ status: 200, body }) });
    assert.equal((await f.invoke("getDashboard", query)).issues[0].code, "dashboard_unavailable");
  }
  let connection = { port: 1234, token: "虚构令牌", signal: new AbortController().signal };
  const changed = setup({
    connection: () => connection,
    request: async () => {
      connection = { ...connection };
      return { status: 200, body: evaluation };
    },
  });
  assert.equal((await changed.invoke("getEvaluationDashboard")).issues[0].code, "dashboard_unavailable");
});
