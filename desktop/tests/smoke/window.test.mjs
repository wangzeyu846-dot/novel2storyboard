import assert from "node:assert/strict";
import { once } from "node:events";
import { test } from "node:test";
import { _electron as electron } from "playwright";
import { backendAddress, assertPortClosed } from "./backend-helpers.mjs";
import { isolatedEnvironment } from "./isolated-environment.mjs";

test("构建后的应用连接后端，关闭唯一窗口后服务端口也关闭", { timeout: 25000 }, async () => {
  const isolated = await isolatedEnvironment();
  const application = await electron.launch({
    args: isolated.args,
    env: isolated.env,
    timeout: 10000,
  });
  try {
    assert.equal(await application.evaluate(({ app }) => app.getPath("userData")), isolated.directory);
    const window = await application.firstWindow({ timeout: 5000 });
    await window.getByText("本地服务已连接", { exact: false }).waitFor({ timeout: 5000 });
    assert.equal(await window.title(), "镜书 · 小说分镜工作台");
    const settings = await application.evaluate(({ BrowserWindow }) => {
      const current = BrowserWindow.getAllWindows()[0];
      const preferences = current.webContents.getLastWebPreferences();
      return { minimum: current.getMinimumSize(), sandbox: preferences.sandbox,
        isolated: preferences.contextIsolation, node: preferences.nodeIntegration };
    });
    assert.deepEqual(settings, { minimum: [1280, 800], sandbox: true, isolated: true, node: false });
    const backend = await backendAddress(application.process().pid);
    const exposed = await window.evaluate(async () => ({ methods: Object.keys(window.jingshu), status: await window.jingshu.getBackendStatus() }));
    assert.deepEqual(exposed, { methods: ["getBackendStatus", "saveSecret", "removeSecret", "getSecretStatus", "getAppearance", "setAppearance",
      "getProjectDefaults", "listProjects", "selectNovelFile", "previewNovelFile", "previewNovelText", "createProject",
      "getProjectParameters", "updateProjectParameters", "removeProjectFromShelf", "getProjectOverview", "getProjectSource",
      "getReview1Snapshot", "editReview1", "approveReview1", "getEpisodeSnapshot", "editEpisodeShot", "markShotHandled", "deleteEpisodeShot", "approveEpisode", "getScriptSnapshot", "openExampleProject", "estimateProject", "startProjectJob",
      "getJob", "watchJob", "stopJob", "keepArtifact", "getExportPreview", "exportProject", "revealExport", "getEvaluationReport",
      "getDashboard", "getEvaluationDashboard"],
      status: { state: "connected", message: "本地服务已连接" } });
    const refused = await window.evaluate(async () => {
      const id = "example-webnovel";
      const result = await window.jingshu.getEpisodeSnapshot(id, "E01");
      if (!result.ok || !result.data.available) throw new Error("示例分镜不可读取");
      const shot = result.data.shots[0].shot;
      const { summary, shotSize, cameraAngle, cameraMovement, beat, keyframe, action, durationSec } = shot;
      const values = { summary, shotSize, cameraAngle, cameraMovement, beat, keyframe, action, durationSec,
        characters: shot.characters.map(({ characterId, expression, posePosition }) => ({ characterId, expression, posePosition })),
        dialogues: shot.dialogues.map(item => item.text) };
      // 免费示例拒写核对真实 preload → main → HTTP 装配，不创建可写作品或模型任务。
      return Promise.all([
        window.jingshu.editEpisodeShot(id, "E01", shot.shotId, values),
        window.jingshu.markShotHandled(id, "E01", shot.shotId),
        window.jingshu.deleteEpisodeShot(id, "E01", shot.shotId),
        window.jingshu.approveEpisode(id, "E01"),
      ]);
    });
    for (const response of refused) {
      assert.equal(response.ok, false);
      assert.equal(response.issues[0].code, "read_only_example");
      assert.equal(Object.hasOwn(response.issues[0], "target"), false);
      assert.equal(response.issues[0].message, "示例作品只供浏览，不能修改或运行。");
    }
    const exited = once(application.process(), "exit");
    await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
    await exited;
    await assertPortClosed(backend.port);
  } finally {
    await application.close();
    await isolated.dispose();
  }
});
