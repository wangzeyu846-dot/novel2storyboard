import assert from "node:assert/strict";
import { test } from "node:test";
import { mkdir, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
import { _electron as electron } from "playwright";
import { isolatedEnvironment } from "./isolated-environment.mjs";
import { document } from "../export-fixture.mjs";
const moduleUrl = new URL("../../dist-electron/export-pdf.js", import.meta.url).href;
const evidence = fileURLToPath(new URL("../../test-results/m4-pdf/", import.meta.url));

test("隐藏沙箱打印完整中文 PDF，失败、超时、取消均销毁且主窗口保留", { timeout: 60000 }, async () => {
  const isolated = await isolatedEnvironment();
  isolated.args.splice(2, 0, "-r", fileURLToPath(new URL("./m4-pdf-loader.cjs", import.meta.url)));
  const application = await electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });
  try {
    const page = await application.firstWindow(); await page.getByText("本地服务已连接", { exact: false }).waitFor();
    const doc = document();
    doc.projectName = "长篇中文校样";
    const shot = doc.episodes[0].scenes[0].shots[0];
    shot.image = '中文特殊字符<&>，<img src="https://example.invalid/图片" onerror="globalThis.injection=true">';
    shot.action = Array.from({ length: 100 }, (_, i) => `长镜正文第${String(i + 1).padStart(3, "0")}行：雨夜的旧车站传来脚步声。`).join("\n");
    const second = structuredClone(doc.episodes[0]); second.label = "第 2 集"; second.title = "天亮";
    second.confirmed = true; second.statusLabel = "已确认"; second.scenes[0].shots[0].markers = [];
    second.scenes[0].shots[0].action = "最后一行：她合上信封。";
    doc.episodes.push(second);
    const result = await application.evaluate(async ({ BrowserWindow, app }, { moduleUrl, doc }) => {
      const module = await app.jingshuTestLoad(moduleUrl);
      if (typeof module.printExportPdf !== "function") throw new Error("缺少PDF打印实现");
      const main = BrowserWindow.getAllWindows()[0], preferences = [], network = [], visible = [];
      const onCreated = (_event, window) => {
        if (window === main) return;
        preferences.push(window.webContents.getLastWebPreferences()); visible.push(window.isVisible());
        window.webContents.on("did-start-navigation", (_e, url) => { if (/^https?:/.test(url)) network.push(url); });
      };
      app.on("browser-window-created", onCreated);
      try {
        const bytes = await module.printExportPdf(doc, new AbortController().signal);
        const outcomes = [];
        for (const mode of ["failure", "timeout", "cancel"]) {
          const controller = new AbortController();
          const hook = (_e, window) => {
            if (mode === "failure") window.webContents.printToPDF = async () => { throw new Error("秘密路径"); };
            else window.webContents.printToPDF = () => new Promise(() => {});
            if (mode === "cancel") setTimeout(() => controller.abort(), 30);
          };
          app.on("browser-window-created", hook);
          try { await module.printExportPdf(doc, controller.signal, { timeoutMs: mode === "timeout" ? 30 : 2000 }); outcomes.push("意外成功"); }
          catch (error) { outcomes.push(error.message); }
          finally { app.off("browser-window-created", hook); }
          if (BrowserWindow.getAllWindows().length !== 1 || main.isDestroyed()) throw new Error("打印窗口清理失败");
        }
        return { pdf: bytes.toString("base64"), preferences: preferences.map(p => ({ sandbox:p.sandbox, contextIsolation:p.contextIsolation,
          nodeIntegration:p.nodeIntegration, javascript:p.javascript, preload:p.preload ?? null })), visible, network, outcomes,
          windows: BrowserWindow.getAllWindows().length };
      } finally { app.off("browser-window-created", onCreated); }
    }, { moduleUrl, doc });
    assert.equal(result.windows, 1); assert.deepEqual(result.network, []);
    assert.ok(result.visible.every(value => value === false));
    for (const pref of result.preferences) assert.deepEqual(pref, { sandbox: true, contextIsolation: true, nodeIntegration: false, javascript: false, preload: null });
    assert.ok(result.outcomes.every(message => /取消|超时|无法|失败/.test(message) && !message.includes("秘密")));
    const pdf = Buffer.from(result.pdf, "base64"); assert.equal(pdf.subarray(0, 5).toString(), "%PDF-");
    await mkdir(evidence, { recursive: true }); await writeFile(join(evidence, "长镜中文校样.pdf"), pdf);
    await writeFile(join(evidence, "打印隔离证据.json"), JSON.stringify({ ...result, pdf: undefined }, null, 2));
  } finally { await application.close(); await isolated.dispose(); }
});

test("超长中文使用短地址加载完整内存文档，结束后注销打印协议", { timeout: 30000 }, async () => {
  const isolated = await isolatedEnvironment();
  isolated.args.splice(2, 0, "-r", fileURLToPath(new URL("./m4-pdf-loader.cjs", import.meta.url)));
  const application = await electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });
  try {
    const page = await application.firstWindow(); await page.getByText("本地服务已连接", { exact: false }).waitFor();
    const doc = document(); doc.episodes[0].scenes[0].shots[0].action = "长".repeat(240000);
    const result = await application.evaluate(async ({ app }, { moduleUrl, doc }) => {
      const module = await app.jingshuTestLoad(moduleUrl);
      let printed = false, url, partition, complete;
      const hook = (_event, window) => {
        partition = window.webContents.session;
        // 此用例只核对真实加载边界；真实分页另由上面的长镜 PDF 验证。
        window.webContents.printToPDF = async () => {
          printed = true; url = window.webContents.getURL();
          // 脚本确实被禁用，测试通过调试器只读 DOM，不放开产品执行权限。
          window.webContents.debugger.attach("1.3");
          try {
            const { root } = await window.webContents.debugger.sendCommand("DOM.getDocument");
            const { outerHTML } = await window.webContents.debugger.sendCommand("DOM.getOuterHTML", { nodeId:root.nodeId });
            complete = outerHTML.includes(doc.episodes[0].scenes[0].shots[0].action);
          } finally { window.webContents.debugger.detach(); }
          return Buffer.from("%PDF-加载边界夹具");
        };
      };
      app.on("browser-window-created", hook);
      try {
        await module.printExportPdf(doc, new AbortController().signal);
        return { printed, url, complete, stillHandled: await partition.protocol.isProtocolHandled("jingshu-print") };
      } finally { app.off("browser-window-created", hook); }
    }, { moduleUrl, doc });
    assert.equal(result.printed, true); assert.equal(result.url, "jingshu-print://document/");
    assert.equal(result.complete, true); assert.equal(result.stillHandled, false);
  } finally { await application.close(); await isolated.dispose(); }
});

test("主入口提供无密钥报告与预览，打印中关闭主窗口会退出并关闭后端", { timeout: 30000 }, async () => {
  const isolated = await isolatedEnvironment();
  const application = await electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });
  try {
    const page = await application.firstWindow(); await page.getByText("本地服务已连接", { exact: false }).waitFor();
    const result = await page.evaluate(async () => {
      const report = await window.jingshu.getEvaluationReport();
      const preview = await window.jingshu.getExportPreview("example-webnovel", { format:"pdf", episodeIds:["E01"], includeUnconfirmed:true });
      return { report, preview };
    });
    assert.equal(result.report.ok, true); assert.equal(result.report.data.metadataLabel, "第一版 · 2026-11-20 · 已审定");
    assert.equal(result.report.data.blocks.some(block => block.kind === "heading" && block.level === 1), false);
    assert.equal(result.preview.ok, true); assert.equal(result.preview.data.canExport, true);
    const { mkdtemp, rm, realpath, readdir } = await import("node:fs/promises");
    const { tmpdir } = await import("node:os");
    const output = await realpath(await mkdtemp(join(tmpdir(), "jingshu-pdf-quit-")));
    try {
      const { backendAddress, assertPortClosed } = await import("./backend-helpers.mjs");
      const backend = await backendAddress(application.process().pid);
      await application.evaluate(({ app, BrowserWindow, dialog }, target) => {
        dialog.showSaveDialog = async () => ({ canceled:false, filePath:target });
        app.on("browser-window-created", (_event, window) => {
          window.webContents.printToPDF = () => new Promise(() => {});
          window.webContents.once("did-finish-load", () => { app.jingshuPrinting = true; });
        });
      }, join(output, "分镜.pdf"));
      await page.evaluate(({ revision }) => {
        void window.jingshu.exportProject("example-webnovel", { format:"pdf", episodeIds:["E01"], includeUnconfirmed:true, revision });
      }, result.preview.data);
      for (let i=0;i<100;i++) {
        if (await application.evaluate(({ app }) => Boolean(app.jingshuPrinting))) break;
        await new Promise(resolve => setTimeout(resolve, 30));
      }
      assert.equal(await application.evaluate(({ app }) => Boolean(app.jingshuPrinting)), true);
      const { once } = await import("node:events"); const exited = once(application.process(), "exit");
      await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().find(window => window.isVisible()).close());
      await exited; await assertPortClosed(backend.port); assert.deepEqual(await readdir(output), []);
    } finally { await rm(output, { recursive:true, force:true }); }
  } finally { await application.close(); await isolated.dispose(); }
});
