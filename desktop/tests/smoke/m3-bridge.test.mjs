import { test } from "node:test";
import { _electron as electron } from "playwright";
import { startLocalModel } from "../packaging/local-model.mjs";
import { isolatedEnvironment } from "./isolated-environment.mjs";
import { configureM3Model, m3ModelReplies } from "./m3-fixtures.mjs";
import { verifyM3Review } from "./m3-helpers.mjs";

test("M3 真实桥接编辑、处理保底、删除、确认、定位与报价覆盖", { timeout: 60000 }, async () => {
  const isolated = await isolatedEnvironment();
  let model;
  let application;
  try {
    model = await startLocalModel({ replies: await m3ModelReplies() });
    await configureM3Model(isolated.directory, model, new URL("../../../n2s.example.toml", import.meta.url));
    application = await electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });
    await verifyM3Review(await application.firstWindow(), isolated.directory, model);
  } catch (error) {
    // 预置失败时任务可能仍运行，不能让退出确认框遮住原断言。
    if (application?.process().exitCode === null && application.process().signalCode === null) application.process().kill("SIGKILL");
    throw error;
  } finally {
    try { await application?.close(); } finally {
      try { await model?.close(); } finally { await isolated.dispose(); }
    }
  }
});
