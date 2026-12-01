import assert from "node:assert/strict";
import { test } from "node:test";
import { setImmediate as flush } from "node:timers/promises";
import { createQuitCoordinator } from "../dist-electron/quit-coordinator.js";

function setup(waitMs = 60000) {
  const idle = Promise.withResolvers();
  const prompts = [], calls = [];
  let active = true;
  const activity = { isActive: () => active, blockStarts: () => calls.push("不再开始"),
    requestBoundaryStop: () => calls.push("请求边界停止"), waitForIdle: () => idle.promise };
  const coordinator = createQuitCoordinator({
    activity: () => activity,
    ask: (phase, signal) => {
      const choice = Promise.withResolvers();
      signal.addEventListener("abort", () => choice.resolve("continue"), { once: true });
      prompts.push({ phase, signal, choice });
      return choice.promise;
    },
    cleanup: async () => { calls.push("停止后端"); },
    quit: () => calls.push("退出"),
    onFailure: () => calls.push("清理失败"),
    waitMs,
  });
  return { coordinator, prompts, calls, finish() { active = false; idle.resolve(); } };
}

test("启动占位即拦截所有退出入口；重复点击共用一次确认，继续运行保留窗口", async () => {
  const s = setup();
  assert.equal(s.coordinator.intercept(), true);
  assert.equal(s.coordinator.intercept(), true);
  assert.equal(s.prompts.length, 1);
  assert.equal(s.prompts[0].phase, "active");
  s.prompts[0].choice.resolve("continue");
  await flush();
  assert.deepEqual(s.calls, []);
  assert.equal(s.coordinator.intercept(), true);
  assert.equal(s.prompts.length, 2);
  s.prompts[1].choice.resolve("stop");
  await flush();
  assert.deepEqual(s.calls, ["不再开始", "请求边界停止"]);
  s.finish();
  await flush();
  assert.deepEqual(s.calls, ["不再开始", "请求边界停止", "停止后端", "退出"]);
  assert.equal(s.coordinator.intercept(), false);
});

test("边界停止超时只能继续等待或确认强退；重复等待不重复发送停止", async () => {
  const s = setup(10);
  s.coordinator.intercept();
  s.prompts[0].choice.resolve("stop");
  await until(() => s.prompts.length === 2);
  assert.equal(s.prompts[1].phase, "waiting");
  s.prompts[1].choice.resolve("continue");
  await until(() => s.prompts.length === 3);
  assert.deepEqual(s.calls, ["不再开始", "请求边界停止"]);
  s.prompts[2].choice.resolve("force");
  await flush();
  assert.deepEqual(s.calls, ["不再开始", "请求边界停止", "停止后端", "退出"]);
});

test("二次提示期间抵达终态，立即清理并关闭提示", async () => {
  const s = setup(10);
  s.coordinator.intercept();
  s.prompts[0].choice.resolve("stop");
  await until(() => s.prompts.length === 2);
  s.finish();
  await flush();
  assert.equal(s.prompts[1].signal.aborted, true);
  assert.deepEqual(s.calls, ["不再开始", "请求边界停止", "停止后端", "退出"]);
});

test("开发终端中断直接有界清理；迟到的用户选择不能重复清理", async () => {
  const s = setup();
  s.coordinator.intercept();
  s.coordinator.interrupt();
  s.coordinator.interrupt();
  s.prompts[0].choice.resolve("stop");
  await flush();
  assert.deepEqual(s.calls, ["不再开始", "停止后端", "退出"]);
});

async function until(predicate) {
  const end = Date.now() + 2000;
  while (!predicate() && Date.now() < end) await new Promise(r => setTimeout(r, 5));
  assert.ok(predicate());
}
