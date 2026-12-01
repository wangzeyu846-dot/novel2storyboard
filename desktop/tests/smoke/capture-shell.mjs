// 仅在临时应用目录截图，禁止加载已有密钥或访问真实钥匙串。
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdir, writeFile } from "node:fs/promises";
import { _electron as electron } from "playwright";
import { createServer } from "vite";
import { isolatedEnvironment } from "./isolated-environment.mjs";
import { openPackage } from "../packaging/isolated-package.mjs";

const destination = process.argv[2];
assert.ok(destination?.startsWith("/"), "请指定截图的绝对目录");
await mkdir(destination, { recursive: true });
const isolated = await isolatedEnvironment();
const packaged = process.env.JINGSHU_PACKAGED_APP;
const captureM1 = process.env.JINGSHU_CAPTURE_M1 === "1";
const captureM4 = process.env.JINGSHU_CAPTURE_M4 === "1";
const captureDashboard = process.env.JINGSHU_CAPTURE_DASHBOARD === "1";
const captureDashboardDetails = process.env.JINGSHU_CAPTURE_DASHBOARD_DETAILS === "1";
const captureReal = process.env.JINGSHU_CAPTURE_REAL === "1";
assert.ok([captureM1, captureM4, captureDashboard, captureDashboardDetails, captureReal].filter(Boolean).length <= 1, "各类假数据与真实走查截图请分开运行");
assert.ok(!(captureM1 || captureM4 || captureDashboard || captureDashboardDetails) || !packaged, "假数据截图只能在隔离开发环境运行");
assert.ok(!captureReal || !packaged, "真实走查截图只能在隔离开发环境运行");
// 只有假数据截图才打开测试开关；接口替身只注入本测试进程，不进入正式页面。
const server = captureM1 || captureM4 || captureDashboard || captureDashboardDetails ? await createServer({ logLevel: "silent",
  define: { "import.meta.env.VITE_JINGSHU_FIXTURES": "true" } })
  : captureReal ? await createServer({ logLevel: "silent" }) : null;
let application;
try {
  let env = isolated.env;
  if (server) {
    await server.listen();
    const address = server.httpServer.address();
    env = { ...env, JINGSHU_DEV_URL: `http://127.0.0.1:${address.port}` };
  }
  application = packaged ? await openPackage(packaged, isolated.directory)
    : await electron.launch({ args: isolated.args, env, timeout: 10000 });
  assert.equal(await application.evaluate(({ app }) => app.getPath("userData")), isolated.directory);
  await application.evaluate(({ BrowserWindow }) => {
    const window = BrowserWindow.getAllWindows()[0];
    window.setSize(1280, 800);
    window.show(); window.focus();
  });
  const page = packaged ? application.page : await application.firstWindow();
  page.setDefaultTimeout(7000);
  await page.getByText("本地服务已连接", { exact: true }).waitFor();
  // 系统窗口截图包含原生红绿灯；只定位本次隔离进程，不截取其他应用。
  let nativeWindow;
  if (process.env.JINGSHU_CAPTURE_NATIVE === "1") {
    const pid = packaged ? application.pid : application.process().pid;
    const source = `import CoreGraphics
      let windows = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as! [[String: Any]]
      for window in windows where window[kCGWindowOwnerPID as String] as? Int == ${pid}
        && window[kCGWindowLayer as String] as? Int == 0 {
        print(window[kCGWindowNumber as String] as! Int)
      }`;
    nativeWindow = execFileSync("/usr/bin/swift", ["-e", source], {
      encoding: "utf8", timeout: 60000,
      env: { ...process.env, CLANG_MODULE_CACHE_PATH: `${isolated.directory}/module-cache` },
    }).trim().split("\n")[0];
    assert.match(nativeWindow, /^\d+$/, "应找到本次应用的原生窗口");
  }
  const metrics = {};
  async function capture(name, expectedViewport = [1280, 800]) {
    // 原生截屏不具备 Playwright 截图的动效等待，先等展开完成和下一次绘制。
    await page.evaluate(async () => {
      const finiteAnimations = document.getAnimations().filter(animation => animation.effect?.getComputedTiming().iterations !== Infinity);
      await Promise.all(finiteAnimations.map(animation => animation.finished));
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    });
    metrics[name] = await page.evaluate(() => {
      const main = document.querySelector("main");
      const tail = document.querySelector(".key");
      const focused = document.querySelector("input:focus-visible");
      const overflows = [...document.querySelectorAll("body *")]
        .filter(element => element.scrollHeight > element.clientHeight + 1 || element.scrollWidth > element.clientWidth + 1)
        .map(element => `${element.tagName.toLowerCase()}.${String(element.className).split(" ")[0]} ${element.clientHeight}/${element.scrollHeight}`)
        .slice(0, 12);
      const chain = [];
      for (let element = main.firstElementChild; element && element !== document.body; element = element.parentElement) {
        chain.push(`${element.tagName.toLowerCase()}.${String(element.className).split(" ")[0]} ${element.clientHeight}/${element.scrollHeight}`);
        if (element === document.documentElement) break;
      }
      return { viewport: [innerWidth, innerHeight], horizontalOverflow: document.documentElement.scrollWidth > innerWidth,
        workspace: [main.clientWidth, main.scrollWidth, main.clientHeight, main.scrollHeight], overflows, chain,
        inputFocus: focused ? { color: getComputedStyle(focused).outlineColor, offset: getComputedStyle(focused).outlineOffset } : null,
        tail: tail ? { text: tail.textContent, width: tail.clientWidth, scrollWidth: tail.scrollWidth } : null };
    });
    assert.deepEqual(metrics[name].viewport, expectedViewport);
    assert.equal(metrics[name].horizontalOverflow, false);
    assert.equal(metrics[name].workspace[3], metrics[name].workspace[2],
      `${expectedViewport.join("×")} 下页面不应出现纵向溢出：${metrics[name].overflows.join(" | ")}｜父级链 ${metrics[name].chain.join(" > ")}`);
    if (nativeWindow) {
      execFileSync("/usr/sbin/screencapture", ["-x", "-o", "-l", nativeWindow, `${destination}/${name}.png`], { timeout: 10000 });
    } else await page.screenshot({ path: `${destination}/${name}.png`, animations: "disabled" });
    console.log(name, metrics[name]);
  }
  async function setTheme(theme, label) {
    await page.getByRole("button", { name: "设置", exact: true }).click();
    await page.getByRole("button", { name: label, exact: true }).click();
    await page.waitForFunction(value => document.documentElement.dataset.theme === value, theme);
    await page.getByRole("button", { name: "书架", exact: true }).click();
  }
  if (captureDashboardDetails) {
    // 第二轮小修的六张图全部来自开发夹具；窄窗只临时调整这台隔离测试窗口的最小尺寸。
    async function resize(width) {
      await application.evaluate(({ BrowserWindow }, value) => {
        const window = BrowserWindow.getAllWindows()[0];
        window.setMinimumSize(value, 800);
        window.setSize(value, 800);
      }, width);
      await page.waitForFunction(value => innerWidth === value, width);
    }
    for (const [theme, label] of [["light", "浅色"], ["dark", "深色"]]) {
      await resize(1280);
      await setTheme(theme, label);
      await page.evaluate(async () => {
        const { setDashboardFixtureScenario } = await import("/src/dev-fixtures/dashboard.ts");
        setDashboardFixtureScenario("data");
      });
      await page.getByRole("button", { name: "数据看板", exact: true }).click();
      await page.getByRole("button", { name: "全部作品", exact: true }).click();
      await page.locator(".dashboard-example").waitFor();
      const groups = page.locator("details.evaluation-group");
      await groups.first().waitFor();
      assert.equal(await page.locator("details.evaluation-group[open]").count(), 0);
      await capture(`数据看板第二轮小修-有数据-${label}`);
      const first = groups.first();
      await first.scrollIntoViewIfNeeded();
      await capture(`数据看板第二轮小修-评测折叠-${label}`);
      await resize(720);
      await first.scrollIntoViewIfNeeded();
      await capture(`数据看板第二轮小修-评测折叠窄窗-${label}`, [720, 800]);
    }
  } else if (captureDashboard) {
    // 这八张图全部来自开发夹具，真实后端截图留到任务 9。
    for (const [theme, label] of [["light", "浅色"], ["dark", "深色"]]) {
      await setTheme(theme, label);
      for (const [state, name] of [["data", "有数据"], ["unknown", "未知"], ["empty", "空"], ["failure", "失败"]]) {
        await page.evaluate(async value => {
          const { setDashboardFixtureScenario } = await import("/src/dev-fixtures/dashboard.ts");
          setDashboardFixtureScenario(value);
        }, state);
        await page.getByRole("button", { name: "数据看板", exact: true }).click();
        await page.getByRole("button", { name: "全部作品", exact: true }).click();
        if (state === "data") await page.locator(".dashboard-example").waitFor();
        if (state === "unknown") await page.locator(".dashboard-result-state .state-unknown").waitFor();
        if (state === "empty") await page.getByText("所选时间范围没有样本；可靠的零次与零元照常保留。", { exact: true }).waitFor();
        if (state === "failure") await page.getByRole("heading", { name: "作品数据暂不可用", exact: true }).waitFor();
        await capture(`数据看板-${name}-${label}`);
        await page.getByRole("button", { name: "书架", exact: true }).click();
      }
    }
  } else if (captureM4) {
    for (const [theme, label] of [["light", "浅色"], ["dark", "深色"]]) {
      await setTheme(theme, label);
      await page.evaluate(async () => {
        const { m4 } = await import("/src/m4.ts");
        window.__captureCanExport = true;
        window.__captureEmpty = false;
        window.__captureExample = false;
        window.__captureExportMode = "saved";
        window.__captureRevealFails = false;
        m4.getExportPreview = async (_projectId, selection) => {
          const empty = window.__captureEmpty;
          const include = selection.includeUnconfirmed;
          const episodeIds = empty ? [] : selection.episodeIds === null ? ["E01"] : [...selection.episodeIds];
          const selected = id => episodeIds.includes(id);
          const episodes = empty ? [
            { episodeId: "E01", label: "第 1 集", title: "雨停之前", shotCount: 19, totalDurationSeconds: 78,
              summaryLabel: "19 镜 · 78 秒", selected: false, selectable: include,
              unavailableReason: include ? null : "请先开启‘包含未确认’", reviewState: "unconfirmed", statusLabel: "未确认", needsHuman: false, warnings: [] },
          ] : [
            { episodeId: "E01", label: "第 1 集", title: "雨停之前", shotCount: 19, totalDurationSeconds: 78,
              summaryLabel: "19 镜 · 78 秒", selected: selected("E01"), selectable: true, unavailableReason: null,
              reviewState: "confirmed", statusLabel: "已确认", needsHuman: false, warnings: [] },
            { episodeId: "E02", label: "第 2 集", title: "失物招领", shotCount: 22, totalDurationSeconds: 88,
              summaryLabel: "22 镜 · 88 秒", selected: selected("E02"), selectable: include,
              unavailableReason: include ? null : "请先开启‘包含未确认’", reviewState: "unconfirmed", statusLabel: "未确认", needsHuman: false,
              warnings: include && selected("E02") ? ["文件中会标注‘未确认’。"] : [] },
            { episodeId: "E03", label: "第 3 集", title: "尚未生成", shotCount: null, totalDurationSeconds: null,
              summaryLabel: null, selected: false, selectable: false, unavailableReason: "本集尚未生成分镜",
              reviewState: "unavailable", statusLabel: "不可导出", needsHuman: false, warnings: [] },
          ];
          const canExport = !empty && window.__captureCanExport && episodeIds.length > 0;
          return { ok: true, data: { revision: "capture-revision", projectName: "雾港来信", isExample: window.__captureExample,
            selection: { ...selection, episodeIds }, episodes, selectedEpisodeCount: episodeIds.length,
            selectedShotCount: selected("E02") ? 41 : episodeIds.length ? 19 : 0, suggestedFileName: "雾港来信_分镜.xlsx", canExport,
            warnings: include && selected("E02") ? ["本次包含未确认内容，文件中会明确标注。"] : [],
            blockedIssues: canExport ? [] : [{ code: "capture_blocked", where: "selection",
              message: empty ? "当前没有已确认的集，默认选择为空。" : "当前选择暂时不能导出，请核对集范围。" }] } };
        };
        m4.exportProject = async () => {
          if (window.__captureExportMode === "failed") return { ok: false, issues: [{ code: "capture_failed", where: "export", message: "后端未能写出文件，请按提示处理。" }] };
          if (window.__captureExportMode === "changed") return { ok: false, issues: [{ code: "export_changed", where: "revision", message: "分镜内容已变化，已刷新导出范围，请核对后重试。" }] };
          if (window.__captureHoldExport) await new Promise(resolve => { window.__captureFinishExport = resolve; });
          return { ok: true, data: { status: "saved", fileName: "雾港来信_分镜表_2026-11-27.xlsx", format: "xlsx", exportId: "capture-export-id",
            saveLocationLabel: "文件夹「镜书导出」", episodeCount: 2, warnings: ["本次文件包含未确认标记。"] } };
        };
        m4.revealExport = async () => window.__captureRevealFails
          ? { ok: false, issues: [{ code: "export_file_missing", where: "exportId", message: "文件已移动或删除，请按保存位置查找或重新导出。" }] }
          : { ok: true, data: { status: "requested" } };
      });
      await page.locator(".work-name").filter({ hasText: "雾港来信" }).click();
      await capture(`M4-导出入口-${label}`);
      const openExport = async () => {
        await page.getByRole("button", { name: "导出分镜", exact: true }).click();
        await page.getByRole("dialog", { name: "选择格式与集", exact: true }).waitFor();
      };
      await openExport();
      await capture(`M4-默认导出-${label}`);
      await page.getByRole("checkbox", { name: /包含未确认内容/ }).check();
      await page.getByRole("checkbox", { name: /第 2 集/ }).check();
      await page.getByText("本次包含未确认内容，文件中会明确标注。", { exact: true }).waitFor();
      await capture(`M4-包含未确认-${label}`);
      await page.evaluate(() => { window.__captureCanExport = false; });
      await page.getByRole("radio", { name: /PDF 分镜脚本/ }).check();
      await page.getByText("当前选择暂时不能导出，请核对集范围。", { exact: true }).waitFor();
      await capture(`M4-不可导出-${label}`);
      await page.evaluate(() => { window.__captureCanExport = true; });
      await page.getByRole("radio", { name: /Excel 分镜表/ }).check();
      await page.evaluate(() => { window.__captureHoldExport = true; });
      await page.getByRole("button", { name: "导出 Excel 分镜表", exact: true }).click();
      await page.getByRole("dialog", { name: "正在导出", exact: true }).waitFor();
      await capture(`M4-导出中-${label}`);
      await page.evaluate(() => { window.__captureHoldExport = false; window.__captureFinishExport(); });
      await page.getByRole("dialog", { name: "分镜已导出", exact: true }).waitFor();
      await capture(`M4-导出成功-${label}`);
      await page.evaluate(() => { window.__captureRevealFails = true; });
      await page.getByRole("button", { name: "在访达中显示", exact: true }).click();
      await page.getByText("文件已移动或删除，请按保存位置查找或重新导出。", { exact: true }).waitFor();
      await capture(`M4-访达定位失败-${label}`);
      await page.getByRole("button", { name: "完成", exact: true }).click();

      await page.evaluate(() => { window.__captureExportMode = "failed"; });
      await openExport();
      await page.getByRole("button", { name: "导出 Excel 分镜表", exact: true }).click();
      await page.getByRole("dialog", { name: "暂时无法导出", exact: true }).waitFor();
      await capture(`M4-导出失败-${label}`);
      await page.getByRole("button", { name: "取消", exact: true }).click();
      await page.evaluate(() => { window.__captureExportMode = "changed"; });
      await openExport();
      await page.getByRole("button", { name: "导出 Excel 分镜表", exact: true }).click();
      await page.getByText("分镜内容已变化，已刷新导出范围，请核对后重试。", { exact: true }).waitFor();
      await capture(`M4-内容变化-${label}`);
      await page.getByRole("button", { name: "取消", exact: true }).click();

      await page.evaluate(() => { window.__captureEmpty = true; window.__captureCanExport = false; window.__captureExportMode = "saved"; });
      await openExport();
      await page.getByRole("heading", { name: "还没有已确认的集", exact: true }).waitFor();
      await capture(`M4-无已确认集-${label}`);
      await page.getByRole("button", { name: "取消", exact: true }).click();
      await page.evaluate(() => { window.__captureEmpty = false; window.__captureExample = true; window.__captureCanExport = true; });
      await openExport();
      await page.getByText("示例可以导出，内容仍然只读", { exact: true }).waitFor();
      await capture(`M4-内置示例-${label}`);
      await page.getByRole("button", { name: "取消", exact: true }).click();
      await page.evaluate(async () => {
        const { m4 } = await import("/src/m4.ts");
        m4.getExportPreview = async () => ({ ok: false, issues: [{ code: "m4_unavailable", where: "getExportPreview", message: "导出暂不可用：当前应用尚未接通导出接口。" }] });
        m4.getEvaluationReport = async () => ({ ok: true, data: {
          title: "评测报告：小说到分镜工作流", sourceName: "report.md", sourceSha256: "capture", metadataLabel: "第一版 · 2026-11-20 · 已审定",
          notices: ["这是随应用附带的历史评测报告，不属于某一部作品。", "引用文件未随应用收录"],
          blocks: [
            { kind: "quote", children: [{ kind: "paragraph", content: [{ kind: "strong", children: [{ kind: "text", text: "先读这三条限制：" }] },
              { kind: "text", text: "人工校准样本有限，对照实验次数有限，所有结论都是方向性证据，而不是统计定论。" }] }] },
            { kind: "heading", level: 2, content: [{ kind: "text", text: "0. 一页结论" }] },
            { kind: "paragraph", content: [{ kind: "text", text: "评测要回答怎么定义好、怎么判断改动有效、拆节点值不值、评委是否可信。这里保留完整中文长文排版，让作者可以舒适地阅读、核对表格和回溯限制。" }] },
            { kind: "table", header: [[{ kind: "text", text: "问题" }], [{ kind: "text", text: "回答" }], [{ kind: "text", text: "证据强度" }]], rows: [
              [[{ kind: "text", text: "怎么定义好？" }], [{ kind: "text", text: "从作者价值出发，区分程序指标、评委指标与人工判断。" }], [{ kind: "text", text: "设计层面" }]],
              [[{ kind: "text", text: "改动有效吗？" }], [{ kind: "text", text: "使用同一评测集重跑，并保留每次结果与限制。" }], [{ kind: "text", text: "方向性证据" }]],
            ] },
            { kind: "heading", level: 2, content: [{ kind: "text", text: "1. 评测要回答什么" }] },
            { kind: "paragraph", content: [{ kind: "text", text: "报告正文只由受限结构块组成，引用文件仅保留普通文字，不提供链接或资料预览。" }] },
            { kind: "heading", level: 3, content: [{ kind: "text", text: "1.1 阅读与核对" }] },
            { kind: "list", ordered: false, start: 1, items: [[{ kind: "paragraph", content: [{ kind: "text", text: "章节导航与正文各自滚动。" }] }],
              [{ kind: "paragraph", content: [{ kind: "text", text: "宽表格只在自身区域横向滚动。" }] }]] },
          ] } });
      });
      await page.getByRole("button", { name: "导出分镜", exact: true }).click();
      await page.getByRole("dialog", { name: "导出暂不可用", exact: true }).waitFor();
      await capture(`M4-导出暂不可用-${label}`);
      await page.getByRole("button", { name: "关闭", exact: true }).click();
      await page.getByRole("button", { name: "评测报告", exact: true }).click();
      await page.locator(".report-article").waitFor();
      await capture(`M4-评测报告-${label}`);
      await page.getByRole("button", { name: "书架", exact: true }).click();
      await page.evaluate(async () => {
        const { m4 } = await import("/src/m4.ts");
        const read = m4.getEvaluationReport;
        m4.getEvaluationReport = async () => { const result = await read(); if (result.ok) result.data.metadataLabel = null; return result; };
      });
      await page.getByRole("button", { name: "评测报告", exact: true }).click();
      await page.locator(".report-article").waitFor();
      await capture(`M4-报告无元信息-${label}`);
      await page.getByRole("button", { name: "书架", exact: true }).click();
      await page.evaluate(async () => {
        const { m4 } = await import("/src/m4.ts");
        m4.getEvaluationReport = async () => ({ ok: false, issues: [{ code: "m4_unavailable", where: "getEvaluationReport", message: "评测报告暂不可用：当前应用尚未接通评测报告接口。" }] });
      });
      await page.getByRole("button", { name: "评测报告", exact: true }).click();
      await page.getByRole("heading", { name: "评测报告暂不可用", exact: true }).waitFor();
      await capture(`M4-报告暂不可用-${label}`);
      await page.getByRole("button", { name: "书架", exact: true }).click();
    }
  } else if (captureM1) {
    for (const [theme, label] of [["light", "浅色"], ["dark", "深色"]]) {
      await setTheme(theme, label);
      await page.locator(".work-row").first().waitFor();
      assert.equal(await page.locator(".work-row").count(), 4);
      await capture(`书架-作品-${label}`);
      await page.getByRole("button", { name: "新建作品", exact: true }).click();
      await page.getByRole("button", { name: "选择 .txt 文件", exact: true }).click();
      await page.getByText("24 章已识别", { exact: true }).waitFor();
      assert.equal(await page.locator(".chapter").count(), 24);
      await page.getByLabel("作品名称", { exact: true }).fill(`截图审查-${label}`);
      await page.getByRole("button", { name: "创建作品并获取报价", exact: true }).click();
      await page.getByText("¥ 3.18", { exact: true }).first().waitFor();
      assert.equal(await page.locator(".quote-lines li").count(), 3);
      await capture(`新建作品-${label}`);
      await page.getByRole("button", { name: "确认报价并开始运行", exact: true }).click();
      await page.getByText("任务已开始；停止请求会在当前产物完成后生效。", { exact: true }).waitFor();
      await capture(`作品总览-${label}`);
      const stop = page.getByRole("button", { name: "在产物边界停止", exact: true });
      if (await stop.count()) await stop.click();
      await page.locator(".current-run .status").filter({ hasText: /本次运行完成|已在边界停止/ }).waitFor();
      await page.getByRole("button", { name: "获取运行报价", exact: true }).click();
      await page.locator(".quote-content").waitFor();
      assert.equal(await page.locator(".quote-scope").evaluate(element => getComputedStyle(element).whiteSpace), "pre-line");
      await capture(`作品总览-报价-${label}`);
      await page.getByRole("button", { name: "从书架移除", exact: true }).click();
      const removal = page.getByRole("group", { name: "从书架移除作品", exact: true });
      await removal.waitFor();
      await removal.scrollIntoViewIfNeeded();
      const removalBox = await removal.boundingBox();
      assert.ok(removalBox && removalBox.y >= 0 && removalBox.y + removalBox.height <= 800,
        "移除确认应完整进入首屏，不能只截取到触发按钮");
      await capture(`作品总览-移除确认-${label}`);
      await removal.getByRole("button", { name: "确认从书架移除", exact: true }).click();
      await page.locator(".work-row").first().waitFor();
      assert.equal(await page.getByText(`截图审查-${label}`, { exact: true }).count(), 0);
      await page.locator(".work-name").filter({ hasText: "雾港来信" }).click();
      const reviewEntry = page.getByRole("button", { name: /审核点 1/ });
      await reviewEntry.getByText("可编辑", { exact: true }).waitFor();
      assert.equal(await reviewEntry.isEnabled(), true);
      await reviewEntry.click();
      await page.locator(".review-page").waitFor();
      assert.equal(await page.getByRole("button", { name: "确认审核点 1", exact: true }).isEnabled(), true);
      await capture(`审核点1-${label}`);
      await page.getByRole("tab", { name: /章节理解/ }).click();
      await capture(`审核点1-情节点-${label}`);
      await page.getByRole("tab", { name: /分集计划/ }).click();
      await capture(`审核点1-分集取舍-${label}`);
      await page.locator(".dropped-row").first().scrollIntoViewIfNeeded();
      await capture(`审核点1-取舍-${label}`);
      await page.getByRole("button", { name: "书架", exact: true }).click();
      await page.getByRole("button", { name: /示例作品：雨停之后/ }).click();
      const storyboardEntry = page.getByRole("button", { name: /分镜工作台/ });
      await storyboardEntry.getByText("只读", { exact: true }).waitFor();
      assert.equal(await storyboardEntry.isEnabled(), true);
      await storyboardEntry.click();
      await page.locator(".storyboard-page").waitFor();
      await page.locator('.story-shot[data-shot-order="2"]').click();
      assert.equal(await page.getByRole("button", { name: "确认本集", exact: true }).isDisabled(), true);
      await capture(`分镜工作台-${label}`);
      await page.getByRole("button", { name: "书架", exact: true }).click();
      await page.locator(".work-name").filter({ hasText: "第七次潮汐" }).click();
      await storyboardEntry.getByText("可编辑", { exact: true }).waitFor();
      await storyboardEntry.click();
      await page.locator(".storyboard-page").waitFor();
      const summary = page.getByLabel("一句话内容", { exact: true });
      await summary.fill(`作者正在核对的镜头内容（${label}）`);
      await capture(`M3-编辑与未保存保护-${label}`);
      await page.getByRole("button", { name: "保存镜头", exact: true }).click();
      await page.getByText("镜头已保存，页面已更新为后端返回的最新快照。", { exact: true }).waitFor();
      await page.locator('.story-shot[data-shot-order="3"]').click();
      await page.getByLabel("画面描述", { exact: true }).fill("信封第二行字在冷光中完整显现，岑雾的手指停在字旁。");
      await page.getByLabel("动作", { exact: true }).fill(`岑雾用指尖描过第二行字，随后把信收进雨衣内袋。（${label}）`);
      await page.getByRole("button", { name: "保存镜头", exact: true }).click();
      await page.getByText("镜头已保存，页面已更新为后端返回的最新快照。", { exact: true }).waitFor();
      await capture(`M3-保底镜头-${label}`);
      await page.getByRole("tab", { name: "追溯链", exact: true }).click();
      await page.locator(".trace-flow").waitFor();
      await capture(`M3-追溯链-${label}`);
      await page.getByRole("tab", { name: "镜头内容", exact: true }).click();
      await page.getByRole("button", { name: "删除镜头", exact: true }).click();
      await page.getByRole("alertdialog", { name: /删除第 2 场 · 镜 03/ }).waitFor();
      assert.equal(await page.getByRole("button", { name: "确认删除镜头", exact: true }).isEnabled(), true);
      const humanButton = await page.getByRole("button", { name: "确认删除镜头", exact: true }).evaluate(element => ({
        background: getComputedStyle(element).backgroundColor, disabled: element.disabled }));
      assert.equal(humanButton.disabled, false);
      assert.equal(humanButton.background, label === "浅色" ? "rgb(180, 67, 54)" : "rgb(255, 167, 155)",
        "人工操作按钮必须使用朱红底，不能被普通按钮样式覆盖");
      await capture(`M3-删除确认-${label}`);
      await page.getByRole("button", { name: "取消", exact: true }).click();
      await page.getByRole("button", { name: "重新生成", exact: true }).click();
      await page.getByRole("dialog", { name: "重新生成分镜", exact: true }).waitFor();
      await capture(`M3-重新生成报价-${label}`);
      await page.getByRole("button", { name: "下一步：核对覆盖内容", exact: true }).click();
      await page.getByRole("alertdialog", { name: "确认覆盖这些人工修改？", exact: true }).waitFor();
      assert.equal(await page.getByRole("button", { name: "确认覆盖并重新生成", exact: true }).isEnabled(), true);
      await capture(`M3-覆盖清单-${label}`);
      await page.getByRole("button", { name: "返回报价", exact: true }).click();
      await page.getByRole("button", { name: "取消", exact: true }).click();
    }
  } else if (captureReal) {
    // 真实后端走查：空书架入口、示例总览、审核点 1、分镜工作台；不创建作品、不调用模型。
    for (const [theme, label] of [["light", "浅色"], ["dark", "深色"]]) {
      await setTheme(theme, label);
      await page.getByRole("heading", { name: "从一部小说开始。", exact: true }).waitFor();
      await capture(`真实-空书架-${label}`);
      await page.getByRole("button", { name: /打开示例作品/ }).click();
      await page.getByText("累计花费 未收录", { exact: false }).waitFor();
      await capture(`真实-示例总览-${label}`);
      const reviewEntry = page.getByRole("button", { name: /审核点 1/ });
      await reviewEntry.getByText("只读", { exact: true }).waitFor();
      await reviewEntry.click();
      await page.locator(".review-page").waitFor();
      await page.getByText("沈砚", { exact: true }).first().waitFor();
      await capture(`真实-审核点1-${label}`);
      const storyboardEntry = page.getByRole("button", { name: /分镜工作台/ });
      await storyboardEntry.getByText("只读", { exact: true }).waitFor();
      await storyboardEntry.click();
      await page.locator(".storyboard-page").waitFor();
      await page.getByRole("heading", { name: "图纸陷阱", exact: true }).waitFor();
      assert.equal(await page.locator(".story-shot").count(), 29);
      const timeline = page.locator(".timeline-track.with-scenes");
      const timelineLabels = await timeline.locator("button").allInnerTexts();
      assert.equal(timelineLabels.length, 29);
      assert.equal(new Set(timelineLabels).size, 29);
      assert.equal(await timeline.locator("button.scene-start").count(), 3);
      await timeline.locator("button.scene-start").nth(1).scrollIntoViewIfNeeded();
      await page.locator(".story-shot").nth(1).click();
      await page.getByRole("heading", { name: "第 1 场 · 镜 02", exact: true }).waitFor();
      await page.locator(".shot-characters").getByText("邓卫国", { exact: true }).waitFor();
      await page.locator(".shot-dialogues").getByText("邓卫国 · 对白 · 质问", { exact: true }).waitFor();
      await capture(`真实-分镜工作台-${label}`);
      await page.getByRole("button", { name: "书架", exact: true }).click();
    }
    // 新建作品只走一次：粘贴预览、创建、真实报价，停在报价页，不确认运行。
    await setTheme("light", "浅色");
    await page.getByRole("heading", { name: "从一部小说开始。", exact: true }).waitFor();
    await page.getByRole("button", { name: "导入小说", exact: true }).click();
    await page.getByLabel("或者粘贴小说文字", { exact: true })
      .fill("第一章 雨夜\n沈砚推开门。\n\n第二章 来信\n桌上放着一封信。");
    await page.getByRole("button", { name: "粘贴文字并预览", exact: true }).click();
    await page.getByText("2 章已识别", { exact: true }).waitFor();
    await capture("真实-新建切章");
    await page.getByLabel("作品名称", { exact: true }).fill("真实走查作品");
    await page.getByRole("button", { name: "创建作品并获取报价", exact: true }).click();
    await page.locator(".quote-content").waitFor();
    await page.getByText("请先在设置中填写所需模型服务的密钥，再确认运行。", { exact: true }).waitFor();
    const startButton = page.getByRole("button", { name: "确认报价并开始运行", exact: true });
    assert.equal(await startButton.isDisabled(), true);
    const blockedBox = await page.getByText("请先在设置中填写所需模型服务的密钥，再确认运行。", { exact: true }).boundingBox();
    assert.ok(blockedBox && blockedBox.y >= 0 && blockedBox.y + blockedBox.height <= 800, "阻塞原因应在首屏内可见");
    const startBox = await startButton.boundingBox();
    assert.ok(startBox && startBox.y >= 0 && startBox.y + startBox.height <= 800, "确认按钮应在首屏内可见");
    await capture("真实-新建报价");
  } else {
    for (const [theme, label] of [["light", "浅色"], ["dark", "深色"]]) {
      await setTheme(theme, label);
      await capture(`书架-${label}`);
      await page.getByRole("button", { name: "设置", exact: true }).click();
      const deepseek = page.getByRole("region", { name: "DeepSeek", exact: true });
      await deepseek.getByRole("button", { name: theme === "light" ? "添加" : "更换", exact: true }).click();
      await page.getByLabel("DeepSeek 密钥", { exact: true }).fill("m0-demo-7391");
      await deepseek.getByRole("button", { name: "保存", exact: true }).click();
      await deepseek.getByText("尾号 7391", { exact: true }).waitFor();
      const qwen = page.getByRole("region", { name: "通义千问", exact: true });
      await qwen.getByRole("button", { name: "添加", exact: true }).click();
      const input = page.getByLabel("通义千问 密钥", { exact: true });
      await input.fill("m0-fictional-qwen-8264");
      await input.evaluate(element => element.blur());
      await capture(`设置-${label}`);
      await input.focus();
      await capture(`设置-${label}-输入框聚焦`);
      await qwen.getByRole("button", { name: "取消", exact: true }).click();
    }
  }
  await writeFile(`${destination}/${captureM1 ? "截图检查-M1" : captureM4 ? "截图检查-M4" :
    captureDashboardDetails ? "截图检查-数据看板第二轮小修" : captureDashboard ? "截图检查-数据看板" : captureReal ? "截图检查-真实" : "截图检查"}.json`, JSON.stringify(metrics, null, 2));
} finally {
  await application?.close();
  await server?.close();
  await isolated.dispose();
}
