import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { test } from "node:test";
import { _electron as electron } from "playwright";
import { assertPortClosed, backendAddress } from "./backend-helpers.mjs";
import { isolatedEnvironment } from "./isolated-environment.mjs";

const fixture = name => readFile(new URL("../../../tests/fixtures/pipeline/" + name, import.meta.url), "utf8");
const launch = isolated => electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });

async function until(predicate) {
  const deadline = Date.now() + 8000;
  while (Date.now() < deadline) {
    if (await predicate()) return;
    await delay(20);
  }
  assert.fail("未等到测试所需的任务状态");
}

async function prepare(isolated, modelUrl) {
  const config = await readFile(new URL("../../../n2s.example.toml", import.meta.url), "utf8");
  const local = config.replace(/^base_url\s*=.*$/gm, 'base_url = "' + modelUrl + '"');
  await writeFile(join(isolated.directory, "n2s.toml"), local);
  const application = await launch(isolated);
  try {
    const window = await application.firstWindow();
    const result = await window.evaluate(async text => {
      const api = window.jingshu;
      const { data: parameters } = await api.getProjectDefaults();
      const { data: preview } = await api.previewNovelText(text);
      const { data: project } = await api.createProject({ name: "退出验证", previewId: preview.previewId, parameters });
      await api.saveSecret("deepseek", "fictional-quit-3105");
      const { data: quote } = await api.estimateProject(project.projectId, { action: "run" });
      return { projectId: project.projectId, quoteId: quote.quoteId, canStart: quote.canStart };
    }, await fixture("novel_3ch.txt"));
    assert.equal(result.canStart, true);
    // 发起流水线前，从实际作品配置核对每个模型的地址都在本次假服务上。
    const saved = await readFile(join(isolated.directory, "projects", result.projectId, "n2s.toml"), "utf8");
    const urls = [...saved.matchAll(/^base_url = "([^"]+)"$/gm)].map(match => match[1]);
    assert.ok(urls.length > 0 && urls.every(url => url === modelUrl));
    return { application, window, input: { projectId: result.projectId, quoteId: result.quoteId, requestId: "退出验证", force: false } };
  } catch (error) { await application.close(); throw error; }
}

for (const force of [false, true]) {
  test(force ? "强退正在生成的任务，重开后显示中断且无第二次模型请求"
    : "启动占位可保留窗口，运行中请求退出会等当前产物保存", { timeout: 45000 }, async () => {
    const isolated = await isolatedEnvironment();
    const released = Promise.withResolvers();
    const reply = await fixture("n1_ch01_reply.json");
    let calls = 0;
    const model = createServer(async (req, res) => {
      calls++;
      req.resume();
      await released.promise;
      res.setHeader("content-type", "application/json");
      res.end(JSON.stringify({ id: "fixture", object: "chat.completion", created: 1, model: "fixture",
        choices: [{ index: 0, finish_reason: "stop", message: { role: "assistant", content: reply } }],
        usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 } }));
    });
    let application;
    try {
      model.listen(0, "127.0.0.1");
      await once(model, "listening");
      const prepared = await prepare(isolated, "http://127.0.0.1:" + model.address().port);
      application = prepared.application;
      const { window, input } = prepared;
      const address = await backendAddress(application.process().pid);
      // 仅自动选择原生提示的按钮，窗口、退出事件、报价、任务、恢复均走正式入口。
      await application.evaluate(({ dialog, safeStorage }, force) => {
        globalThis.dialogs = [];
        dialog.showMessageBox = async (_parent, options) => {
          globalThis.dialogs.push({ buttons: options.buttons, detail: options.detail, defaultId: options.defaultId });
          return { response: force ? 2 : globalThis.dialogs.length === 1 ? 0 : 1 };
        };
        if (!force) {
          const decrypt = safeStorage.decryptStringAsync.bind(safeStorage);
          safeStorage.decryptStringAsync = async bytes => {
            await new Promise(resolve => { globalThis.releaseKey = resolve; });
            safeStorage.decryptStringAsync = decrypt;
            return decrypt(bytes);
          };
        }
      }, force);
      await window.evaluate(input => { globalThis.startResult = window.jingshu.startProjectJob(input); }, input);
      if (!force) {
        await until(() => application.evaluate(() => typeof globalThis.releaseKey === "function"));
        await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
        assert.deepEqual(await application.evaluate(() => globalThis.dialogs[0].buttons), ["继续运行", "停止后退出", "强制退出"]);
        assert.equal(await application.evaluate(() => globalThis.dialogs[0].defaultId), 0);
        assert.equal(window.isClosed(), false);
        await application.evaluate(() => globalThis.releaseKey());
      }
      const started = await window.evaluate(() => globalThis.startResult);
      assert.ok(started.ok, JSON.stringify(started));
      const jobId = started.data.jobId;
      await until(() => calls === 1);
      const exited = once(application.process(), "exit");
      if (force) {
        await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
      } else {
        await application.evaluate(({ app }) => app.quit());
        await until(async () => (await window.evaluate(id => window.jingshu.getJob(id), jobId)).data.state === "stop_requested");
        assert.equal(window.isClosed(), false);
        released.resolve();
      }
      await exited;
      await assertPortClosed(address.port);
      application = await launch(isolated);
      const reopened = await application.firstWindow();
      const record = await reopened.evaluate(id => window.jingshu.getJob(id), jobId);
      assert.equal(record.data.state, force ? "interrupted" : "cancelled");
      assert.deepEqual(record.data.ran, force ? [] : ["n1/ch01"]);
      assert.equal(calls, 1);
    } finally {
      released.resolve();
      if (application?.process().exitCode === null && application.process().signalCode === null) {
        // 失败时也能绕开等待作者点击的系统提示，清理隔离后端。
        application.process().kill("SIGTERM");
        await application.close().catch(() => {});
      }
      model.closeAllConnections();
      await new Promise(resolve => model.close(resolve));
      await isolated.dispose();
    }
  });
}
