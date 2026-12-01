import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { test } from "node:test";
import { runInNewContext } from "node:vm";
import { backendRequest } from "../dist-electron/backend-http.js";
import { registerDashboardIPC } from "../dist-electron/dashboard-ipc.js";
import { assertTrustedSender } from "../dist-electron/ipc.js";
import { fixture } from "./bridge-fixture.mjs";

async function renderer(invoke) {
  let api;
  const electron = {
    contextBridge: { exposeInMainWorld(name, value) { assert.equal(name, "jingshu"); api = value; } },
    ipcRenderer: { invoke },
  };
  const source = await readFile(new URL("../dist-electron/preload.cjs", import.meta.url), "utf8");
  runInNewContext(source, { exports: {}, require: name => {
    assert.equal(name, "electron");
    return electron;
  } });
  return api;
}

test("preload 仅新增两个看板方法，保留空值及完整实参供主进程校验", async () => {
  const calls = [];
  const reply = { ok: true, data: { recordingSince: null, dateUnknownCount: null } };
  const api = await renderer(async (...args) => { calls.push(args); return reply; });
  assert.deepEqual(Object.keys(api).filter(key => /Dashboard/.test(key)).sort(),
    ["getDashboard", "getEvaluationDashboard"]);
  assert.deepEqual(calls, []);
  const query = { scope: "all", range: "all" };
  assert.equal(await api.getDashboard(query), reply);
  await api.getDashboard(query, "多余参数");
  await api.getEvaluationDashboard();
  await api.getEvaluationDashboard("多余参数");
  assert.deepEqual(calls, [
    ["jingshu:getDashboard", query], ["jingshu:getDashboard", query, "多余参数"],
    ["jingshu:getEvaluationDashboard"], ["jingshu:getEvaluationDashboard", "多余参数"],
  ]);
});

test("主进程方法没有接通时返回冻结合同的中文错误", async () => {
  const api = await renderer(async () => { throw new Error("用于测试的内部错误"); });
  for (const [method, args] of [["getDashboard", [{ scope: "all", range: "all" }]], ["getEvaluationDashboard", []]]) {
    const result = await api[method](...args);
    assert.equal(result.ok, false);
    assert.equal(result.issues[0].code, "dashboard_unavailable");
    assert.equal(Object.hasOwn(result, "data"), false);
    assert.doesNotMatch(result.issues[0].message, /内部错误/);
  }
});

test("已从页面分离的主框架也无法调用桥接", () => {
  const frame = { url: "file:///fixture/index.html", detached: true };
  const sender = { mainFrame: frame, getURL: () => frame.url };
  const window = { isDestroyed: () => false, webContents: sender };
  assert.throws(() => assertTrustedSender({ sender, senderFrame: frame }, window), /来源无效/);
});

test("看板传输只向本机发送固定无正文 GET，使用服务令牌", async t => {
  const calls = [];
  let delayResponse = false;
  const server = createServer(async (req, res) => {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    calls.push({ method: req.method, path: req.url, headers: req.headers, body: Buffer.concat(chunks).length });
    res.writeHead(200, { "Content-Type": "application/json" });
    if (delayResponse) { res.flushHeaders(); return; }
    res.end('{"value":null}');
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => { server.closeAllConnections(); server.close(); });
  const connection = { port: server.address().port, token: "fixture-session", signal: new AbortController().signal };
  const paths = [
    "/dashboard?scope=all&range=all",
    "/dashboard?scope=project&range=last7Days&projectId=214efbeb-0c31-4c57-9743-15c5c3237fa2",
    "/dashboard?scope=project&range=all&projectId=example-webnovel", "/dashboard/evaluation",
  ];
  for (const path of paths) {
    assert.deepEqual((await backendRequest(connection, "GET", path)).body, { value: null });
  }
  for (const [index, call] of calls.entries()) {
    assert.deepEqual([call.method, call.path, call.body], ["GET", paths[index], 0]);
    assert.equal(call.headers.authorization, "Bearer fixture-session");
    assert.ok(Object.keys(call.headers).every(key => ["authorization", "accept", "host", "connection"].includes(key)));
  }
  for (const [method, path, body] of [
    ["POST", paths[0]], ["GET", paths[0], {}], ["GET", paths[3], { modelKey: "测试字段" }],
    ["GET", paths[3] + "?path=fixture"], ["GET", paths[0] + "&apiKey=fixture"],
    ["GET", "/dashboard?scope=all&range=last30Days"], ["GET", paths[0] + "&scope=project"],
    ["GET", "/dashboard?scope=all&range=all&projectId=example-webnovel"],
    ["GET", "/dashboard?scope=project&range=all&projectId=..%2Ffixture"],
  ]) {
    await assert.rejects(backendRequest(connection, method, path, body), /请求无效/);
  }
  assert.equal(calls.length, paths.length);

  // 走已编译的 preload 和真实 HTTP；后端连上后迟迟未发正文也必须结束等候。
  delayResponse = true;
  const f = fixture(registerDashboardIPC, {
    connection: () => connection,
    request: (conn, method, path, body) => backendRequest(conn, method, path, body, { timeoutMs: 150 }),
  });
  const api = await renderer((channel, ...args) => f.handlers.get(channel)(f.event, ...args));
  const result = await api.getEvaluationDashboard();
  assert.equal(result.ok, false);
  assert.equal(result.issues[0].code, "dashboard_unavailable");
  assert.equal(Object.hasOwn(result, "data"), false);
  assert.deepEqual(calls.slice(paths.length).map(call => call.path), ["/dashboard/evaluation"]);
});
