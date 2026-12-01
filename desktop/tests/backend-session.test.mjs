import assert from "node:assert/strict";
import { test } from "node:test";
import { createBackendSession } from "../dist-electron/backend-session.js";

const saved = { DEEPSEEK_API_KEY: "虚构的旧密钥" };
const updated = { DASHSCOPE_API_KEY: "虚构的新密钥" };
const ok = async () => ({ ok: true, data: true });
function fixture(extra = {}) {
  let keys = saved;
  const sequence = [];
  const snapshots = [];
  const session = createBackendSession({
    load: async () => keys,
    create: snapshot => {
      snapshots.push(snapshot);
      const n = snapshots.length;
      const controller = new AbortController();
      return {
        async start() { sequence.push("启动" + n); },
        async stop() { sequence.push("关闭" + n); controller.abort(); },
        getStatus: () => ({ state: "connected", message: "已连接" }),
        getConnection: () => ({ signal: controller.signal }),
      };
    }, ...extra,
  });
  return { session, sequence, snapshots, replace: value => { keys = value; } };
}

test("报价使用新密钥快照，先等旧实例关闭，开始前检测变更并拒绝付费", async () => {
  const f = fixture();
  await f.session.start();
  f.replace(updated);
  const quote = await f.session.withCredentials("quote", () => false, ok);
  assert.equal(quote.ok, true);
  assert.deepEqual(f.snapshots, [saved, updated]);
  assert.deepEqual(f.sequence, ["启动1", "关闭1", "启动2"]);
  f.replace({});
  const result = await f.session.withCredentials("start", () => false, () => assert.fail("不应开始"));
  assert.equal(result.issues[0].code, "quote_changed");
  assert.deepEqual(f.snapshots[2], {});
  await f.session.stop();
});

test("活动任务期间读取最新密钥但不更换后端，任务结束才换代", async () => {
  const observed = [];
  const f = fixture({ onSecrets: values => observed.push(values) });
  await f.session.start();
  f.replace(updated);
  const estimate = await f.session.withCredentials("quote", () => true, ok);
  assert.equal(estimate.ok, true);
  assert.deepEqual(observed.at(-1), updated);
  assert.deepEqual(f.snapshots, [saved]);
  await f.session.withCredentials("quote", () => false, ok);
  assert.deepEqual(f.snapshots, [saved, updated]);
  await f.session.stop();
});

test("异步读取期间退出会立即结束等待，迟到的钥匙串答复不会启动后端", async () => {
  const { promise, resolve } = Promise.withResolvers();
  let entered;
  const reading = new Promise(done => { entered = done; });
  const f = fixture({ load: () => { entered(); return promise; } });
  const start = f.session.start();
  await reading;
  await f.session.stop();
  await assert.rejects(start);
  resolve(updated);
  await new Promise(done => setImmediate(done));
  assert.deepEqual(f.sequence, []);
});

test("运行前读取拒绝或超时只返回固定问题，保留原实例", async () => {
  let mode = "启动";
  const f = fixture({ credentialsTimeoutMs: 15, load() {
    if (mode === "拒绝") return Promise.reject(new Error("虚构授权私密错误"));
    if (mode === "超时") return new Promise(() => {});
    return Promise.resolve(saved);
  } });
  await f.session.start();
  for (mode of ["拒绝", "超时"]) {
    const result = await f.session.withCredentials("start", () => false, () => assert.fail());
    assert.equal(result.issues[0].code, "credentials_unavailable");
    assert.doesNotMatch(JSON.stringify(result), /虚构授权私密/);
  }
  assert.deepEqual(f.sequence, ["启动1"]);
  await f.session.stop();
});

test("旧服务尚未退出时不得创建新实例，此时退出也不会在稍后重启", async () => {
  const stopping = Promise.withResolvers();
  const stopped = Promise.withResolvers();
  let created = 0;
  const f = fixture({ create: () => {
    created++;
    return {
      start: async () => {}, stop: async () => { stopping.resolve(); await stopped.promise; },
      getConnection: () => ({ signal: new AbortController().signal }),
      getStatus: () => ({ state: "connected", message: "已连接" }),
    };
  } });
  await f.session.start();
  f.replace(updated);
  const pending = f.session.withCredentials("quote", () => false, () => assert.fail());
  await stopping.promise;
  const exited = f.session.stop();
  assert.equal(created, 1);
  stopped.resolve();
  await exited;
  assert.equal((await pending).ok, false);
  assert.equal(created, 1);
});

test("首次密钥读取失败只提示一次，设置修改后书架与报价共用恢复的后端", async () => {
  let reads = 0;
  const repaired = Promise.withResolvers();
  const f = fixture({ load: async () => {
    reads++;
    if (reads === 1) throw new Error("虚构损坏的密文");
    return repaired.promise;
  } });
  await assert.rejects(f.session.start());
  await assert.rejects(f.session.start());
  const beforeRepair = f.session.withCredentials("quote", () => false, ok);
  // 即使有多个页面操作，设置尚未修复时也不会再次唤起钥匙串。
  await new Promise(done => setImmediate(done));
  assert.equal(reads, 1);
  assert.equal((await beforeRepair).issues[0].code, "credentials_unavailable");
  f.session.credentialsChanged();
  const pending = [f.session.start(), f.session.withCredentials("quote", () => false, ok), f.session.start()];
  repaired.resolve(updated);
  assert.equal((await Promise.all(pending))[1].ok, true);
  assert.deepEqual(f.snapshots, [updated]);
  await f.session.stop();
  f.session.credentialsChanged();
  await assert.rejects(f.session.start());
  assert.deepEqual(f.sequence, ["启动1", "关闭1"]);
});

test("首次读取等待期间设置已修正，迟到的旧读取失败后使用新快照启动一次", async () => {
  const first = Promise.withResolvers();
  let reads = 0;
  const f = fixture({ load: () => ++reads === 1 ? first.promise : Promise.resolve(updated) });
  const shelf = f.session.start();
  f.session.credentialsChanged();
  first.reject(new Error("旧授权失败"));
  await shelf;
  assert.deepEqual(f.snapshots, [updated]);
  await f.session.stop();
});
