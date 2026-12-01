import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import { test } from "node:test";
import * as transport from "../dist-electron/backend-http.js";
import { episodeId, fieldIssue, operations, shotId } from "./review2-fixture.mjs";

async function fixture(t, handler) {
  const server = createServer(handler);
  server.listen(0, "127.0.0.1"); await once(server, "listening");
  t.after(() => { server.closeAllConnections(); server.close(); });
  const controller = new AbortController();
  return { connection: { port: server.address().port, token: "fictional-token", signal: controller.signal }, controller };
}

test("HTTP 只直连能力句柄的本机端口，令牌放请求头，JSON 保留中文", async t => {
  assert.equal(typeof transport.backendRequest, "function");
  const { connection } = await fixture(t, async (req, res) => {
    assert.equal(req.url, "/imports/preview");
    assert.equal(req.headers.authorization, "Bearer fictional-token");
    assert.equal(req.method, "POST");
    const chunks = []; for await (const chunk of req) chunks.push(chunk);
    assert.deepEqual(JSON.parse(Buffer.concat(chunks)), { text: "第一章\n小说" });
    res.setHeader("Content-Type", "application/json"); res.end('{"chapterCount":1}');
  });
  assert.deepEqual(await transport.backendRequest(connection, "POST", "/imports/preview", { text: "第一章\n小说" }), { status: 200, body: { chapterCount: 1 } });
});

test("拒绝任意 URL、路径、端口与不匹配方法，且不发请求", async t => {
  assert.equal(typeof transport.backendRequest, "function");
  let calls = 0;
  const { connection } = await fixture(t, (_req, res) => { calls++; res.end("{}"); });
  for (const path of ["http://evil/", "//evil/", "/projects/../../secrets", "/projects/a%2fb/parameters", "/private", "/projects?port=1"]) {
    await assert.rejects(transport.backendRequest(connection, "GET", path), /请求无效/);
  }
  await assert.rejects(transport.backendRequest(connection, "PATCH", "/projects"), /请求无效/);
  await assert.rejects(transport.backendRequest({ ...connection, port: 0 }, "GET", "/projects"), /请求无效/);
  assert.equal(calls, 0);
});

test("业务错误作为数据返回；重定向、无效 JSON 和原始异常不外泄", async t => {
  assert.equal(typeof transport.backendRequest, "function");
  let mode = "business";
  const { connection } = await fixture(t, (_req, res) => {
    res.setHeader("Content-Type", "application/json");
    if (mode === "business") { res.statusCode = 409; res.end('{"issues":[]}'); }
    else if (mode === "redirect") { res.writeHead(302, { Location: "http://fictional-secret/" }); res.end(); }
    else res.end("fictional-sensitive-body");
  });
  assert.deepEqual(await transport.backendRequest(connection, "GET", "/projects"), { status: 409, body: { issues: [] } });
  for (mode of ["redirect", "invalid"]) await assert.rejects(transport.backendRequest(connection, "GET", "/projects"), error => {
    assert.match(error.message, /本地服务/); assert.doesNotMatch(error.message, /fictional/); return true;
  });
});

test("HTTP 绝对超时与能力失效都终止等待，不自动重试", async t => {
  assert.equal(typeof transport.backendRequest, "function");
  let calls = 0;
  const { connection, controller } = await fixture(t, (_req, res) => {
    calls++; res.setHeader("Content-Type", "application/json"); res.write(" ");
    const interval = setInterval(() => res.write(" "), 5);
    res.once("close", () => clearInterval(interval));
  });
  await assert.rejects(transport.backendRequest(connection, "GET", "/projects", undefined, { timeoutMs: 20 }), /超时/);
  const pending = transport.backendRequest(connection, "GET", "/projects");
  controller.abort(); await assert.rejects(pending, /本地服务/);
  assert.ok(calls <= 2);
});

test("32 MiB 响应与 64 MiB 请求按字节限额，超限不截断伪造成功", async t => {
  assert.equal(typeof transport.backendRequest, "function");
  let calls = 0;
  const { connection } = await fixture(t, (_req, res) => {
    calls++; res.setHeader("Content-Type", "application/json");
    res.flushHeaders();
    res.end('"' + "中".repeat(Math.ceil(32 * 1024 * 1024 / 3)) + '"');
  });
  await assert.rejects(transport.backendRequest(connection, "GET", "/projects"), /响应过大/);
  const before = calls;
  await assert.rejects(transport.backendRequest(connection, "POST", "/imports/preview", { text: "\u0001".repeat(11 * 1024 * 1024) }), /请求过大/);
  assert.equal(calls, before);
});

test("10 MiB 文本经 JSON 转义超过 32 MiB 后仍在 64 MiB 请求限额内", async t => {
  assert.equal(typeof transport.backendRequest, "function");
  const { connection } = await fixture(t, async (req, res) => {
    let size = 0; for await (const chunk of req) size += chunk.length;
    assert.ok(size > 32 * 1024 * 1024 && size < 64 * 1024 * 1024);
    res.setHeader("Content-Type", "application/json"); res.end("{}");
  });
  assert.equal((await transport.backendRequest(connection, "POST", "/imports/preview", { text: "\u0001".repeat(10 * 1024 * 1024) })).status, 200);
});

test("非法 UTF-8、错误内容类型和压缩响应拒绝", async t => {
  assert.equal(typeof transport.backendRequest, "function");
  let mode = "utf8";
  const { connection } = await fixture(t, (_req, res) => {
    res.setHeader("Content-Type", mode === "type" ? "text/html" : "application/json");
    if (mode === "encoding") res.setHeader("Content-Encoding", "gzip");
    res.end(mode === "utf8" ? Buffer.from([34, 0xff, 34]) : "{}");
  });
  for (mode of ["utf8", "type", "encoding"]) await assert.rejects(transport.backendRequest(connection, "GET", "/projects"), /本地服务/);
});

test("审核只开放 edit 和 approve 两条固定 POST，正文与定位完整往返", async t => {
  const calls = [];
  const issue = { code: "placeholder", where: "n2/bible_draft.characters[0].appearance",
    message: "外貌仍待补充。", target: { section: "characters", characterId: "C01", field: "appearance" } };
  const change = { kind: "updateDecision", plotPointId: "P01-01", decision: "keep", mergedInto: null };
  const { connection } = await fixture(t, async (req, res) => {
    const chunks = []; for await (const chunk of req) chunks.push(chunk);
    calls.push([req.method, req.url, Buffer.concat(chunks).toString(), req.headers.authorization]);
    res.setHeader("Content-Type", "application/json"); res.statusCode = 422; res.end(JSON.stringify({ issues: [issue] }));
  });
  for (const [suffix, body] of [["edit", change], ["approve", undefined]]) {
    assert.deepEqual(await transport.backendRequest(connection, "POST", `/projects/example-webnovel/review1/${suffix}`, body),
      { status: 422, body: { issues: [issue] } });
  }
  assert.deepEqual(calls, [
    ["POST", "/projects/example-webnovel/review1/edit", JSON.stringify(change), "Bearer fictional-token"],
    ["POST", "/projects/example-webnovel/review1/approve", "", "Bearer fictional-token"],
  ]);
  for (const [method, path] of [
    ["GET", "/projects/a/review1/edit"], ["PUT", "/projects/a/review1/edit"],
    ["POST", "/projects/a/review1/confirm"], ["POST", "/projects/a/review1/writeFile"],
    ["POST", "/projects/a/review1/approve?next=run"], ["POST", "/projects/a/review1/../../secrets"],
  ]) await assert.rejects(transport.backendRequest(connection, method, path), /请求无效/);
  assert.equal(calls.length, 2);
});

test("审核新增写入超时只发送一次，不自动复制情节点", async t => {
  let calls = 0;
  const { connection } = await fixture(t, (_req, res) => {
    calls++; res.setHeader("Content-Type", "application/json"); res.write(" ");
  });
  await assert.rejects(transport.backendRequest(connection, "POST", "/projects/a/review1/edit",
    { kind: "upsertPlotPoint", plotPointId: null }, { timeoutMs: 30 }), /超时/);
  assert.equal(calls, 1);
});

test("分镜四个固定 POST 由真实 HTTP 往返，禁止其他方法、地址和动作", async t => {
  const calls = [];
  const { connection } = await fixture(t, async (req, res) => {
    const chunks = []; for await (const chunk of req) chunks.push(chunk);
    calls.push([req.method, req.url, Buffer.concat(chunks).toString(), req.headers.authorization]);
    res.setHeader("Content-Type", "application/json"); res.statusCode = 422;
    res.end(JSON.stringify({ issues: [fieldIssue] }));
  });
  const base = `/projects/example-webnovel/episodes/${episodeId}`;
  for (const [, , suffix, body] of operations) {
    assert.deepEqual(await transport.backendRequest(connection, "POST", `${base}/${suffix}`, body),
      { status: 422, body: { issues: [fieldIssue] } });
    assert.deepEqual(calls.at(-1), ["POST", `${base}/${suffix}`, body === undefined ? "" : JSON.stringify(body), "Bearer fictional-token"]);
  }
  for (const [method, path] of [
    ["GET", `${base}/approve`], ["PUT", `${base}/shots/${shotId}/edit`], ["DELETE", `${base}/shots/${shotId}/delete`],
    ["POST", `${base}/rerun`], ["POST", `${base}/shots/${shotId}/writeFile`],
    ["POST", `${base}/approve?run=true`], ["POST", `${base}/shots/..%2Fsecret/edit`],
    ["POST", "/projects/a/episodes/E1/approve"], ["POST", `${base}/shots/E01-S1-K01/edit`],
  ]) await assert.rejects(transport.backendRequest(connection, method, path), /请求无效/);
  assert.equal(calls.length, 4);
});

test("分镜四类写入发生真实 HTTP 超时时，每个请求只发送一次", async t => {
  let calls = 0;
  const { connection } = await fixture(t, (_req, res) => {
    calls++; res.setHeader("Content-Type", "application/json"); res.write(" ");
  });
  for (const [, , suffix, body] of operations) {
    await assert.rejects(transport.backendRequest(connection, "POST", `/projects/a/episodes/${episodeId}/${suffix}`, body, { timeoutMs: 30 }), /超时/);
  }
  assert.equal(calls, 4);
});


test("M4 HTTP 仅新增三条固定路由，不开放导出路径或访达路由", async t => {
  const calls = [];
  const { connection } = await fixture(t, (req, res) => {
    calls.push([req.method, req.url]); res.setHeader("Content-Type", "application/json"); res.end("{}");
  });
  for (const [method, path] of [["POST", "/projects/example-webnovel/exports/preview"],
    ["POST", "/projects/example-webnovel/exports/prepare"], ["GET", "/eval/report"]]) {
    await transport.backendRequest(connection, method, path);
  }
  assert.equal(calls.length, 3);
  for (const [method, path] of [["GET", "/eval/report?path=/secret"], ["POST", "/eval/report"],
    ["GET", "/projects/a/exports/prepare"], ["POST", "/exports/reveal"], ["GET", "/eval/report/secret"]]) {
    await assert.rejects(transport.backendRequest(connection, method, path));
  }
  assert.equal(calls.length, 3);
});
test("导出准备的完整 HTTP 响应限额为 24 MiB，声明长度与无长度流均受限", async t => {
  let mode = "declared";
  const payload = " ".repeat(24 * 1024 * 1024) + "{}";
  const { connection } = await fixture(t, (_req, res) => {
    res.setHeader("Content-Type", "application/json");
    if (mode === "declared") res.setHeader("Content-Length", Buffer.byteLength(payload));
    else res.flushHeaders();
    res.end(payload);
  });
  for (mode of ["declared", "streamed"]) {
    await assert.rejects(transport.backendRequest(connection, "POST", "/projects/a/exports/prepare", {}), /响应过大/);
  }
  assert.deepEqual((await transport.backendRequest(connection, "GET", "/projects")).body, {});
});
