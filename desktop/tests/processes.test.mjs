import assert from "node:assert/strict";
import { once } from "node:events";
import { test } from "node:test";
import { startChild, stopChildren } from "../scripts/processes.mjs";

test("退出开发流程会停止本次启动的子进程，重复清理仍然安全", async () => {
  const children = new Set();
  const child = startChild(children, process.execPath, ["-e", "setInterval(() => {}, 1000)"]);
  await once(child, "spawn");
  try {
    await stopChildren(children);
    assert.notEqual(child.signalCode, null);
    assert.throws(() => process.kill(child.pid, 0), { code: "ESRCH" });
    await stopChildren(children);
    assert.equal(children.size, 0);
  } finally {
    await stopChildren(children);
  }
});

test("子进程启动失败后可以完成清理", async () => {
  const children = new Set();
  const child = startChild(children, "/不存在的镜书开发命令", []);
  const [error] = await once(child, "error");
  assert.equal(error.code, "ENOENT");
  await stopChildren(children);
  assert.equal(children.size, 0);
});
