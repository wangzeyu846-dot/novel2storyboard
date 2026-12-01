import assert from "node:assert/strict";
import { test } from "node:test";
import { registerSecretsIPC } from "../dist-electron/secrets-ipc.js";

function fixture(store = {}, changed) {
  const handlers = new Map();
  const calls = [];
  const mainFrame = { url: "file:///应用/index.html" };
  const webContents = { mainFrame, getURL: () => "file:///应用/index.html" };
  let current = { webContents, isDestroyed: () => false };
  const status = { configured: true, lastFour: "1234", secret: "fictional-sensitive-value" };
  const methods = Object.fromEntries(["saveSecret", "removeSecret", "getSecretStatus"].map(name => [
    name, async (...args) => { calls.push([name, ...args]); return status; },
  ]));
  registerSecretsIPC({ handle: (name, handler) => handlers.set(name, handler) }, () => current, { ...methods, ...store }, changed);
  const event = { sender: webContents, senderFrame: mainFrame };
  return { handlers, calls, event, mainFrame, setWindow: value => { current = value; } };
}

test("密钥操作仅接受当前窗口主框架和相同页面地址", async () => {
  const f = fixture();
  for (const handler of f.handlers.values()) {
    for (const event of [
      { ...f.event, sender: {} },
      { ...f.event, senderFrame: { url: f.mainFrame.url } },
      { ...f.event, senderFrame: null },
    ]) {
      assert.deepEqual(await handler(event, "deepseek", "fictional-value-1234"), {
        ok: false, message: "密钥操作被拒绝：请求来源无效。",
      });
    }
    f.mainFrame.url = "https://其他页面.example";
    assert.equal((await handler(f.event, "deepseek")).ok, false);
    f.mainFrame.url = "file:///应用/index.html";
  }
  f.setWindow(undefined);
  assert.equal((await f.handlers.get("jingshu:secret-status")(f.event, "deepseek")).ok, false);
  f.setWindow({ isDestroyed: () => true });
  assert.equal((await f.handlers.get("jingshu:secret-status")(f.event, "deepseek")).ok, false);
  assert.equal(f.calls.length, 0);
});

test("拒绝未知服务商和非字符串密钥，不触发存储", async () => {
  const f = fixture();
  for (const handler of f.handlers.values()) {
    for (const provider of ["其他服务", "../deepseek", null, { name: "deepseek" }]) {
      assert.deepEqual(await handler(f.event, provider, "fictional-value-1234"), {
        ok: false, message: "不支持的模型服务商。",
      });
    }
  }
  for (const value of [null, 1234, ["fictional-value-1234"], {}]) {
    assert.deepEqual(await f.handlers.get("jingshu:secret-save")(f.event, "deepseek", value), {
      ok: false, message: "请输入有效的密钥文本。",
    });
  }
  assert.equal(f.calls.length, 0);
});

test("响应只含状态字段，底层异常不返回页面", async () => {
  const f = fixture();
  for (const handler of f.handlers.values()) {
    assert.deepEqual(await handler(f.event, "qwen", "fictional-value-1234"), {
      ok: true, status: { configured: true, lastFour: "1234" },
    });
  }
  const failure = fixture({ getSecretStatus: async () => { throw new Error("fictional-sensitive-value /private/data"); } });
  assert.deepEqual(await failure.handlers.get("jingshu:secret-status")(failure.event, "deepseek"), {
    ok: false, message: "密钥操作失败，请稍后重试。",
  });
});

test("成功保存或移除才通知后端设置已变，读取及操作失败不通知", async () => {
  let changes = 0;
  const f = fixture({ saveSecret: async (provider) => {
    if (provider === "qwen") throw new Error("虚构的存储错误");
    return { configured: true, lastFour: "1234" };
  } }, () => { changes++; });
  await f.handlers.get("jingshu:secret-status")(f.event, "deepseek");
  await f.handlers.get("jingshu:secret-save")(f.event, "qwen", "虚构-1234");
  assert.equal(changes, 0);
  await f.handlers.get("jingshu:secret-save")(f.event, "deepseek", "虚构-1234");
  await f.handlers.get("jingshu:secret-remove")(f.event, "deepseek");
  assert.equal(changes, 2);
});
