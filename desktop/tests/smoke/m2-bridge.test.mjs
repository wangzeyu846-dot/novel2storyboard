import { test } from "node:test";
import { _electron as electron } from "playwright";
import { startLocalModel } from "../packaging/local-model.mjs";
import { isolatedEnvironment } from "./isolated-environment.mjs";
import { configureM2Model, verifyM2Review } from "./m2-helpers.mjs";

test("真实 preload 修改并确认角色卡，占位确认拒绝保留定位，下一段只报价不运行", { timeout: 40000 }, async () => {
  const isolated = await isolatedEnvironment();
  const model = await startLocalModel();
  let application;
  try {
    await configureM2Model(isolated.directory, model, new URL("../../../n2s.example.toml", import.meta.url));
    application = await electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });
    await verifyM2Review(await application.firstWindow(), isolated.directory, model);
  } catch (error) {
    // 预置失败时任务可能仍在运行，不能让原生退出确认遮住原始断言。
    if (application?.process().exitCode === null && application.process().signalCode === null) {
      application.process().kill("SIGKILL");
    }
    throw error;
  } finally {
    try { await application?.close(); } finally {
      await model.close();
      await isolated.dispose();
    }
  }
});
