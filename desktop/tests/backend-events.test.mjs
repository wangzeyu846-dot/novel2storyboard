import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import { test } from "node:test";

const jobId = "11111111-1111-4111-8111-111111111111";
async function fixture(t, handler) {
  const { subscribeBackendEvents } = await import("../dist-electron/backend-events.js");
  const server = createServer(handler);
  server.listen(0, "127.0.0.1"); await once(server, "listening");
  t.after(() => { server.closeAllConnections(); server.close(); });
  const controller = new AbortController();
  return { subscribeBackendEvents, controller, connection: { port: server.address().port, token: "fictional-token", signal: controller.signal } };
}

test("SSE 支持拆块中文、CRLF、多事件与心跳，EOF 仅报告一次断流", async t => {
  const messages = []; let errors = 0;
  const f = await fixture(t, (req, res) => {
    assert.equal(req.url, `/jobs/${jobId}/events?afterSeq=2`);
    assert.equal(req.headers.authorization, "Bearer fictional-token");
    res.setHeader("Content-Type", "text/event-stream; charset=utf-8");
    const body = Buffer.from(': heartbeat\r\n\r\nid: 3\r\ndata: {"message":"中文"}\r\n\r\ndata: {"seq":4}\n\n');
    const split = body.indexOf(Buffer.from("中文")) + 1;
    res.write(body.subarray(0, split)); setImmediate(() => res.end(body.subarray(split)));
  });
  await new Promise(resolve => f.subscribeBackendEvents(f.connection, jobId, 2, message => messages.push(message), () => { errors++; resolve(); }));
  assert.deepEqual(messages, [{ message: "中文" }, { seq: 4 }]);
  assert.equal(errors, 1);
});

test("取消订阅和能力失效释放连接，不取消任务也不报告错误", async t => {
  let requests = 0;
  let opened;
  const f = await fixture(t, (_req, res) => { requests++; res.setHeader("Content-Type", "text/event-stream"); res.write(": heartbeat\n\n"); opened(res); });
  for (const mode of ["解绑", "换代"]) {
    let errors = 0;
    const ready = new Promise(resolve => { opened = resolve; });
    const unsubscribe = f.subscribeBackendEvents(f.connection, jobId, 0, () => assert.fail("不应有数据"), () => { errors++; });
    const response = await ready;
    const closed = once(response, "close");
    if (mode === "解绑") unsubscribe(); else f.controller.abort();
    await closed;
    unsubscribe();
    assert.equal(errors, 0);
  }
  assert.equal(requests, 2);
});

test("SSE 拒绝非法字段、JSON、UTF-8、重定向与超大事件，不转发原始数据", async t => {
  let mode = "field";
  const f = await fixture(t, (_req, res) => {
    res.setHeader("Content-Type", "text/event-stream");
    const bodies = {
      field: 'retry: 1\ndata: {"secret":"fictional"}\n\n',
      json: "data: fictional-sensitive\n\n",
      utf8: Buffer.from([100, 97, 116, 97, 58, 32, 34, 255, 34, 10, 10]),
      large: `data: "${"中".repeat(90000)}"\n\n`,
      partial: 'data: {"partial":true}',
    };
    if (mode === "redirect") { res.writeHead(307, { Location: "http://fictional-secret" }); res.end(); }
    else res.end(bodies[mode]);
  });
  for (mode of ["field", "json", "utf8", "large", "partial", "redirect"]) {
    let messages = 0; let errors = 0;
    await new Promise(resolve => f.subscribeBackendEvents(f.connection, jobId, 0, () => { messages++; }, () => { errors++; resolve(); }));
    assert.equal(messages, 0, mode); assert.equal(errors, 1, mode);
  }
});

test("SSE 无数据超时有界，非法任务或游标不建立连接", async t => {
  let calls = 0;
  const f = await fixture(t, (_req, res) => { calls++; res.setHeader("Content-Type", "text/event-stream"); res.flushHeaders(); });
  await new Promise(resolve => f.subscribeBackendEvents(f.connection, jobId, 0, () => assert.fail(), resolve, { timeoutMs: 20 }));
  assert.equal(calls, 1);
  for (const [id, seq] of [["../../secret", 0], [jobId, -1], [jobId, 0.5]]) {
    await new Promise(resolve => f.subscribeBackendEvents(f.connection, id, seq, () => assert.fail(), resolve));
  }
  assert.equal(calls, 1);
});
