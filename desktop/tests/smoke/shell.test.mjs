import assert from "node:assert/strict";
import { copyFile, cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";
import { createServer } from "vite";
import { isolatedEnvironment } from "./isolated-environment.mjs";

// 假数据只在这几台测试专用开发服务器上打开；普通开发运行（npm run dev）没有这个 define，
// import.meta.env.VITE_JINGSHU_FIXTURES 为空，页面一律走真实 window.jingshu。
const fixtureServer = () => createServer({ logLevel: "silent",
  define: { "import.meta.env.VITE_JINGSHU_FIXTURES": "true" } });

test("书架与设置可达，系统外观实时切换且手选偏好跨开发端口保留", { timeout: 35000 }, async () => {
  const isolated = await isolatedEnvironment();
  let application;
  const servers = [];
  async function open() {
    const server = await fixtureServer();
    servers.push(server);
    await server.listen();
    const address = server.httpServer.address();
    application = await electron.launch({ args: isolated.args,
      env: { ...isolated.env, JINGSHU_DEV_URL: `http://127.0.0.1:${address.port}` }, timeout: 10000 });
    assert.equal(await application.evaluate(({ app }) => app.getPath("userData")), isolated.directory);
    await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setSize(1280, 800));
    const page = await application.firstWindow();
    await page.emulateMedia({ colorScheme: null });
    page.setDefaultTimeout(4000);
    await page.getByText("本地服务已连接", { exact: false }).waitFor();
    return page;
  }
  try {
    let page = await open();
    await page.waitForFunction(() => document.documentElement.dataset.appearance === "system");
    await application.evaluate(({ nativeTheme }) => { nativeTheme.themeSource = "dark"; });
    await page.waitForFunction(() => document.documentElement.dataset.theme === "dark");
    await application.evaluate(({ nativeTheme }) => { nativeTheme.themeSource = "light"; });
    await page.waitForFunction(() => document.documentElement.dataset.theme === "light");
    await page.getByRole("heading", { name: "书架", exact: true }).waitFor();
    await page.getByRole("heading", { name: /从故事出发/ }).waitFor();
    assert.equal(await page.getByRole("button", { name: "新建作品", exact: true }).isEnabled(), true);
    assert.equal(await page.locator(".work-row").count(), 4);
    assert.equal(await page.locator(".shelf-stats > div").count(), 2);
    assert.equal(await page.getByText("逐作品", { exact: true }).count(), 0);
    await page.getByRole("tab", { name: /等待我处理/ }).click();
    assert.equal(await page.locator(".work-row").count(), 2);
    await page.getByRole("tab", { name: /全部/ }).click();
    assert.equal(await page.locator(".work-row").count(), 4);
    const dashboardEntry = page.getByRole("button", { name: "数据看板", exact: true });
    assert.equal(await dashboardEntry.isEnabled(), true);
    await dashboardEntry.click();
    await page.getByRole("heading", { name: "数据看板", exact: true }).waitFor();
    assert.equal(await dashboardEntry.getAttribute("aria-current"), "page");
    await page.getByRole("button", { name: "书架", exact: true }).click();
    assert.equal(await page.getByRole("button", { name: /评测报告/ }).isEnabled(), true);
    await page.getByRole("button", { name: "设置", exact: true }).click();
    await page.getByRole("region", { name: "DeepSeek", exact: true }).waitFor();
    await page.getByRole("button", { name: "浅色", exact: true }).click();
    await page.waitForFunction(() => document.documentElement.dataset.appearance === "light");
    await application.evaluate(({ nativeTheme }) => { nativeTheme.themeSource = "dark"; });
    assert.equal(await page.locator("html").getAttribute("data-theme"), "light");
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await application.close();
    page = await open();
    await page.waitForFunction(() => document.documentElement.dataset.appearance === "light"
      && document.documentElement.dataset.theme === "light");
    await page.getByRole("button", { name: "设置", exact: true }).click();
    await page.getByRole("button", { name: "深色", exact: true }).click();
    await page.waitForFunction(() => document.documentElement.dataset.theme === "dark");
    await page.getByRole("button", { name: "跟随系统", exact: true }).click();
    await application.evaluate(({ nativeTheme }) => { nativeTheme.themeSource = "light"; });
    await page.waitForFunction(() => document.documentElement.dataset.appearance === "system"
      && document.documentElement.dataset.theme === "light");
    await page.getByRole("button", { name: "书架", exact: true }).click();
    await page.getByRole("heading", { name: /从故事出发/ }).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  } finally {
    await application?.close();
    await Promise.all(servers.map(server => server.close()));
    await isolated.dispose();
  }
});

test("M1 开发假数据完成预览、报价、运行、边界停止、移除与只读示例", { timeout: 35000 }, async () => {
  const isolated = await isolatedEnvironment();
  const server = await fixtureServer();
  let application;
  try {
    await server.listen();
    const address = server.httpServer.address();
    application = await electron.launch({ args: isolated.args,
      env: { ...isolated.env, JINGSHU_DEV_URL: `http://127.0.0.1:${address.port}` }, timeout: 10000 });
    const page = await application.firstWindow();
    page.setDefaultTimeout(5000);
    await page.getByRole("button", { name: "新建作品", exact: true }).click();
    await page.getByLabel("或者粘贴小说文字", { exact: true }).fill("第一章 雨夜\n沈砚推开门。\n\n第二章 来信\n桌上放着一封信。");
    await page.getByRole("button", { name: "粘贴文字并预览", exact: true }).click();
    await page.getByText("2 章已识别", { exact: true }).waitFor();
    assert.equal(await page.locator(".chapter").count(), 2);
    await page.getByLabel("作品名称", { exact: true }).fill("测试作品");
    await page.getByRole("button", { name: "创建作品并获取报价", exact: true }).click();
    await page.getByText("¥ 3.18", { exact: true }).first().waitFor();
    assert.equal(await page.locator(".quote-lines li").count(), 3);
    const quoteScope = page.locator(".quote-scope");
    assert.equal(await quoteScope.evaluate(element => getComputedStyle(element).whiteSpace), "pre-line");
    assert.match(await quoteScope.innerText(), /。\n开始后在审核点 1 暂停。/);
    await page.getByRole("button", { name: "确认报价并开始运行", exact: true }).click();
    await page.getByText("任务已开始；停止请求会在当前产物完成后生效。", { exact: true }).waitFor();
    assert.equal(await page.getByRole("button", { name: /审核点 1/ }).isDisabled(), true);
    await page.getByRole("button", { name: "在产物边界停止", exact: true }).click();
    await page.getByText("已请求在当前这一步做完后停止；当前调用仍会完成。", { exact: true }).waitFor();
    await page.getByText("已在当前产物完成后停止；已落盘内容与费用记录均保留。", { exact: true }).waitFor();
    await page.getByRole("button", { name: "获取运行报价", exact: true }).click();
    await page.locator(".quote-content").waitFor();
    await page.evaluate(async () => {
      const { fixtureM1 } = await import("/src/dev-fixtures/index.ts");
      const start = fixtureM1.startProjectJob;
      fixtureM1.startProjectJob = async () => {
        fixtureM1.startProjectJob = start;
        return { ok: false, issues: [{ code: "quote_changed", where: "quoteId", message: "报价已变化，请重新获取。" }] };
      };
    });
    await page.getByRole("button", { name: "确认报价并往下运行", exact: true }).click();
    await page.getByText("报价已变化，请重新获取。", { exact: true }).waitFor();
    assert.equal(await page.locator(".quote-content").count(), 0);
    assert.equal(await page.getByRole("button", { name: "获取运行报价", exact: true }).isEnabled(), true);
    await page.getByRole("button", { name: "获取运行报价", exact: true }).click();
    await page.locator(".quote-content").waitFor();
    const overviewQuoteScope = page.locator(".quote-scope");
    assert.equal(await overviewQuoteScope.evaluate(element => getComputedStyle(element).whiteSpace), "pre-line");
    assert.match(await overviewQuoteScope.innerText(), /。\n开始后在审核点 1 暂停。/);
    await page.getByRole("button", { name: "确认报价并往下运行", exact: true }).click();
    await page.getByText("任务已开始；停止请求会在当前产物完成后生效。", { exact: true }).waitFor();
    assert.equal(await page.locator(".quote-content").count(), 0);
    assert.equal(await page.getByRole("button", { name: "获取运行报价", exact: true }).isDisabled(), true);
    await page.getByRole("button", { name: "在产物边界停止", exact: true }).click();
    await page.getByText("已请求在当前这一步做完后停止；当前调用仍会完成。", { exact: true }).waitFor();
    await page.getByText("已在当前产物完成后停止；已落盘内容与费用记录均保留。", { exact: true }).waitFor();
    await page.getByRole("button", { name: "从书架移除", exact: true }).click();
    const confirmation = page.getByRole("group", { name: "从书架移除作品", exact: true });
    await confirmation.getByRole("button", { name: "确认从书架移除", exact: true }).click();
    await page.getByRole("heading", { name: /从故事出发/ }).waitFor();
    assert.equal(await page.getByText("测试作品", { exact: true }).count(), 0);
    await page.getByRole("button", { name: /示例作品：雨停之后/ }).click();
    await page.getByText("累计花费 未收录", { exact: false }).waitFor();
    assert.equal(await page.getByRole("button", { name: "从书架移除", exact: true }).count(), 0);
    assert.equal(await page.getByRole("button", { name: "获取运行报价", exact: true }).isDisabled(), true);
    const reviewEntry = page.getByRole("button", { name: /审核点 1/ });
    await reviewEntry.getByText("只读", { exact: true }).waitFor();
    assert.equal(await reviewEntry.isEnabled(), true);
    assert.match(await reviewEntry.getAttribute("title"), /只读快照已就绪/);
    await reviewEntry.click();
    await page.locator(".review-page").waitFor();
    await page.getByText("示例作品只读，不会保存任何修改，也不能确认。", { exact: true }).first().waitFor();
    assert.equal(await page.getByRole("button", { name: "确认审核点 1", exact: true }).isDisabled(), true);
    assert.equal(await page.getByLabel("外貌", { exact: true }).isDisabled(), true);
    assert.equal(await page.getByText("服饰变体", { exact: false }).count(), 0);
    assert.doesNotMatch(await page.locator("main").innerText(), /defaultOutfit|appearance|characterId|plotPointId|episodeId|n1\/|[PCE]\d{2}/);
    await page.getByRole("tab", { name: /章节理解/ }).click();
    await page.getByRole("heading", { name: "原文对照", exact: true }).waitFor();
    assert.equal(await page.locator(".source-paragraphs p.selected").count(), 2);
    await page.getByRole("tab", { name: /分集计划/ }).click();
    await page.getByRole("heading", { name: "情节点取舍", exact: true }).waitFor();
    assert.match(await page.locator(".plan-number").first().innerText(), /78/);
    assert.doesNotMatch(await page.locator("main").innerText(), /plotPointId|episodeId|n1\/|[PCE]\d{2}/);
  } finally {
    await application?.close();
    await server.close();
    await isolated.dispose();
  }
});

test("作品侧栏选中态与不可用说明在深浅色均不越过右边线", { timeout: 30000 }, async () => {
  const isolated = await isolatedEnvironment();
  const server = await fixtureServer();
  let application;
  try {
    await server.listen();
    const address = server.httpServer.address();
    application = await electron.launch({ args: isolated.args,
      env: { ...isolated.env, JINGSHU_DEV_URL: `http://127.0.0.1:${address.port}` }, timeout: 10000 });
    const page = await application.firstWindow();
    await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setSize(1280, 800));
    page.setDefaultTimeout(5000);
    await page.locator(".work-name").filter({ hasText: "雾港来信" }).click();
    const projectNavigation = page.getByRole("navigation", { name: "作品导航", exact: true });
    const reviewEntry = projectNavigation.getByRole("button", { name: /审核点 1/ });
    const storyboardEntry = projectNavigation.getByRole("button", { name: /分镜工作台/ });
    await reviewEntry.getByText("可编辑", { exact: true }).waitFor();
    await storyboardEntry.getByText("分镜不可用", { exact: true }).waitFor();
    await reviewEntry.click();
    await page.locator(".review-page").waitFor();
    for (const theme of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: theme });
      await page.waitForFunction(value => document.documentElement.dataset.theme === value, theme);
      for (const entry of [reviewEntry, storyboardEntry]) {
        const geometry = await entry.evaluate(element => {
          const button = element.getBoundingClientRect();
          const sidebar = element.closest(".sidebar").getBoundingClientRect();
          const children = [...element.querySelectorAll(".icon, .side-item-label, .later")].map(child => {
            const rect = child.getBoundingClientRect();
            return { text: child.textContent, left: rect.left, right: rect.right };
          });
          return { button: { left: button.left, right: button.right }, sidebarRight: sidebar.right,
            clientWidth: element.clientWidth, scrollWidth: element.scrollWidth, children };
        });
        assert.ok(geometry.button.right <= geometry.sidebarRight - 11.5,
          `${theme} 导航按钮应留在侧栏内：${JSON.stringify(geometry)}`);
        assert.ok(geometry.scrollWidth <= geometry.clientWidth + 1,
          `${theme} 导航文字不得撑出按钮：${JSON.stringify(geometry)}`);
        for (const child of geometry.children) {
          assert.ok(child.left >= geometry.button.left && child.right <= geometry.button.right - 8.5,
            `${theme} 文字“${child.text}”不得越过导航右内边线：${JSON.stringify(geometry)}`);
        }
      }
    }
  } finally {
    await application?.close();
    await server.close();
    await isolated.dispose();
  }
});

test("M3 示例作品只读浏览分镜、追溯、剧本与未生成剧集", { timeout: 30000 }, async () => {
  const isolated = await isolatedEnvironment();
  const server = await fixtureServer();
  let application;
  try {
    await server.listen();
    const address = server.httpServer.address();
    application = await electron.launch({ args: isolated.args,
      env: { ...isolated.env, JINGSHU_DEV_URL: `http://127.0.0.1:${address.port}` }, timeout: 10000 });
    const page = await application.firstWindow();
    page.setDefaultTimeout(5000);
    await page.getByRole("button", { name: /示例作品：雨停之后/ }).click();
    const entry = page.getByRole("button", { name: /分镜工作台/ });
    await entry.getByText("只读", { exact: true }).waitFor();
    assert.equal(await entry.isEnabled(), true);
    await entry.click();
    await page.locator(".storyboard-page").waitFor();
    assert.equal(await page.locator(".episode-choice").count(), 3);
    assert.equal(await page.locator(".story-shot").count(), 5);
    for (const theme of ["light", "dark"]) {
      await page.getByRole("button", { name: "设置", exact: true }).click();
      await page.getByRole("button", { name: theme === "light" ? "浅色" : "深色", exact: true }).click();
      await page.waitForFunction(value => document.documentElement.dataset.theme === value, theme);
      await page.getByRole("button", { name: "书架", exact: true }).click();
      await page.getByRole("button", { name: /示例作品：雨停之后/ }).click();
      await entry.getByText("只读", { exact: true }).waitFor();
      await entry.click();
      await page.locator(".storyboard-page").waitFor();
      const clearance = await page.locator(".shot-visual").first().evaluate(element => {
        const visual = element.getBoundingClientRect();
        const label = element.querySelector(".shot-order").getBoundingClientRect();
        const decoration = getComputedStyle(element, "::before");
        return { bottom: decoration.bottom, gap: label.top - (visual.bottom - parseFloat(decoration.bottom)) };
      });
      assert.equal(clearance.bottom, "30px", `${theme} 构图下边线应抬到镜号上方`);
      assert.ok(clearance.gap >= 4, `${theme} 构图下边线不得穿过镜号，实测间距 ${clearance.gap}px`);
    }
    const timeline = page.locator(".timeline-track.with-scenes");
    await timeline.waitFor();
    assert.equal(await timeline.locator("button.scene-start").count(), 2);
    assert.deepEqual(await timeline.locator("button").allInnerTexts(), [
      "第 1 场 · 镜 01", "第 1 场 · 镜 02", "第 2 场 · 镜 03", "第 2 场 · 镜 04", "第 2 场 · 镜 05",
    ]);
    assert.equal(await timeline.locator("button.scene-start").nth(1).evaluate(element => getComputedStyle(element).marginLeft), "11px");
    await page.getByRole("heading", { name: "第 1 场 · 镜 01", exact: true }).waitFor();
    await page.locator(".shot-characters").getByText("岑雾", { exact: true }).waitFor();
    await page.locator(".shot-dialogues").getByText("岑雾 · 对白", { exact: true }).waitFor();
    assert.equal(await page.getByRole("button", { name: "确认本集", exact: true }).isDisabled(), true);
    assert.equal(await page.getByRole("button", { name: "保存镜头", exact: true }).isDisabled(), true);
    assert.equal(await page.getByRole("button", { name: "删除镜头", exact: true }).isDisabled(), true);
    await page.locator('.story-shot[data-shot-order="3"]').click();
    assert.equal(await page.getByRole("button", { name: "标记为已处理", exact: true }).isDisabled(), true);
    assert.doesNotMatch(await page.locator("main").innerText(), /shotId|lineIds|plotPointId|episodeId|characterId|cameraMovement|durationSec|[EPCSL]\d{2}/);
    await page.locator('.story-shot[data-shot-order="5"]').click();
    await page.getByRole("heading", { name: "第 2 场 · 镜 05", exact: true }).waitFor();
    await page.locator(".shot-characters").getByText("未知角色", { exact: true }).waitFor();
    await page.locator('.story-shot[data-shot-order="2"]').click();
    await page.getByRole("heading", { name: "第 1 场 · 镜 02", exact: true }).waitFor();
    await page.getByRole("tab", { name: "追溯链", exact: true }).click();
    await page.getByRole("heading", { name: "追溯链", exact: true }).waitFor();
    await page.getByText("另一个岑雾知道尚未发生的问题。", { exact: true }).waitFor();
    await page.getByRole("tab", { name: "镜头内容", exact: true }).click();
    await page.getByRole("tab", { name: /需人工处理/ }).click();
    assert.equal(await page.locator(".story-shot").count(), 1);
    await page.getByRole("tab", { name: /^全部/ }).click();
    await page.getByRole("button", { name: "第 2 场 · 镜 04，3.5 秒", exact: true }).click();
    await page.getByRole("heading", { name: "第 2 场 · 镜 04", exact: true }).waitFor();
    await page.getByText("查看本集剧本（只读）", { exact: true }).click();
    await page.getByText("岑雾在回声室发现另一封来信，墙内的声音知道尚未发生的事。", { exact: true }).waitFor();
    await page.locator(".script-readonly").getByText("岑雾 · 对白", { exact: true }).first().waitFor();
    await page.locator(".episode-choice").nth(2).click();
    await page.getByText("这一集尚未生成分镜，可先回到作品总览查看运行状态。", { exact: true }).waitFor();
    assert.equal(await page.locator(".story-shot").count(), 0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  } finally {
    await application?.close();
    await server.close();
    await isolated.dispose();
  }
});

test("开发模式默认连接真实后端：示例只读浏览与新建报价", { timeout: 90000 }, async () => {
  const isolated = await isolatedEnvironment();
  // 不带假数据 define 的开发服务器必须与 npm run dev 行为一致：全部读取走真实后端。
  const server = await createServer({ logLevel: "silent" });
  let application;
  try {
    await server.listen();
    const address = server.httpServer.address();
    application = await electron.launch({ args: isolated.args,
      env: { ...isolated.env, JINGSHU_DEV_URL: `http://127.0.0.1:${address.port}` }, timeout: 10000 });
    const page = await application.firstWindow();
    page.setDefaultTimeout(15000);
    await page.getByText("本地服务已连接", { exact: false }).waitFor();
    // 空书架：真实后端下两个入口可用，且不出现任何假数据作品。
    await page.getByRole("heading", { name: "从一部小说开始。", exact: true }).waitFor();
    assert.equal(await page.getByRole("button", { name: /导入小说/ }).isEnabled(), true);
    const exampleEntry = page.getByRole("button", { name: /打开示例作品/ });
    assert.equal(await exampleEntry.isEnabled(), true);
    assert.equal(await page.getByText("雾港来信", { exact: true }).count(), 0);
    assert.equal(await page.getByText("雨停之后", { exact: true }).count(), 0);
    // 示例作品：总览、审核点 1、分镜工作台均来自真实快照。
    await exampleEntry.click();
    await page.getByText("累计花费 未收录", { exact: false }).waitFor();
    assert.equal(await page.locator(".pipe-node").count(), 7);
    await page.locator(".side-project").getByText("原创网文示例", { exact: true }).waitFor();
    const reviewEntry = page.getByRole("button", { name: /审核点 1/ });
    await reviewEntry.getByText("只读", { exact: true }).waitFor();
    assert.equal(await reviewEntry.isEnabled(), true);
    await reviewEntry.click();
    await page.locator(".review-page").waitFor();
    await page.getByText("沈砚", { exact: true }).first().waitFor();
    assert.equal(await page.getByRole("button", { name: "确认审核点 1", exact: true }).isDisabled(), true);
    assert.doesNotMatch(await page.locator("main").innerText(),
      /defaultOutfit|appearanceBasis|characterId|plotPointId|episodeId|n1\/|[PCE]\d{2}/);
    const storyboardEntry = page.getByRole("button", { name: /分镜工作台/ });
    await storyboardEntry.getByText("只读", { exact: true }).waitFor();
    assert.equal(await storyboardEntry.isEnabled(), true);
    await storyboardEntry.click();
    await page.locator(".storyboard-page").waitFor();
    await page.getByRole("heading", { name: "图纸陷阱", exact: true }).waitFor();
    assert.equal(await page.locator(".episode-choice").count(), 12);
    assert.equal(await page.locator(".story-shot").count(), 29);
    const realTimeline = page.locator(".timeline-track.with-scenes");
    await realTimeline.waitFor();
    const realTimelineLabels = await realTimeline.locator("button").allInnerTexts();
    assert.equal(realTimelineLabels.length, 29);
    assert.equal(new Set(realTimelineLabels).size, 29, "场次号与场内镜号组合后，第 1 集的可见镜号应全部可区分");
    assert.ok(realTimelineLabels.every(label => /^第 \d+ 场 · 镜 \d{2}$/.test(label)));
    assert.equal(realTimelineLabels[0], "第 1 场 · 镜 01");
    assert.equal(realTimelineLabels.at(-1), "第 3 场 · 镜 05");
    assert.equal(await realTimeline.locator("button.scene-start").count(), 3);
    await page.locator(".episode-choice").nth(3).click();
    await page.getByText(/示例未收录/).waitFor();
    assert.equal(await page.locator(".story-shot").count(), 0);
    await page.locator(".episode-choice").nth(0).click();
    await page.locator(".story-shot").nth(1).click();
    await page.getByRole("heading", { name: "第 1 场 · 镜 02", exact: true }).waitFor();
    await page.locator(".shot-characters").getByText("邓卫国", { exact: true }).waitFor();
    await page.locator(".shot-dialogues").getByText("邓卫国 · 对白 · 质问", { exact: true }).waitFor();
    await page.getByText("查看本集剧本（只读）", { exact: true }).click();
    await page.getByText("邓卫国把一沓图纸摔在会议桌上，纸页滑出去，停在沈砚面前。", { exact: true }).waitFor();
    await page.locator(".script-readonly").getByText(/邓卫国 · 对白/).first().waitFor();
    // 新建作品：回到空书架，从“导入小说”入口进入；粘贴预览、创建、真实报价，到“获取报价”为止，不确认运行。
    await page.getByRole("button", { name: "书架", exact: true }).click();
    await page.getByRole("heading", { name: "从一部小说开始。", exact: true }).waitFor();
    await page.getByRole("button", { name: "导入小说", exact: true }).click();
    await page.getByLabel("或者粘贴小说文字", { exact: true })
      .fill("第一章 雨夜\n沈砚推开门。\n\n第二章 来信\n桌上放着一封信。");
    await page.getByRole("button", { name: "粘贴文字并预览", exact: true }).click();
    await page.getByText("2 章已识别", { exact: true }).waitFor();
    await page.getByLabel("作品名称", { exact: true }).fill("真实走查作品");
    await page.getByRole("button", { name: "创建作品并获取报价", exact: true }).click();
    await page.locator(".quote-content").waitFor();
    assert.equal(await page.locator(".quote-lines li").count(), 3);
    await page.getByText("预计调用 4 次", { exact: false }).waitFor();
    await page.getByText("请先在设置中填写所需模型服务的密钥，再确认运行。", { exact: true }).waitFor();
    assert.equal(await page.getByRole("button", { name: "确认报价并开始运行", exact: true }).isDisabled(), true);
    // 报价阶段作品已创建；书架应出现这部作品而不是假数据。
    await page.getByRole("button", { name: "书架", exact: true }).click();
    await page.getByText("真实走查作品", { exact: true }).waitFor();
    assert.equal(await page.locator(".work-row").count(), 1);
  } finally {
    await application?.close();
    await server.close();
    await isolated.dispose();
  }
});

test("正式构建看板方法未接通时明确暂不可用，且不读取开发夹具", { timeout: 35000 }, async () => {
  const isolated = await isolatedEnvironment();
  const methods = ["getDashboard", "getEvaluationDashboard"];
  const officialPreloadPath = fileURLToPath(new URL("../../dist-electron/preload.cjs", import.meta.url));
  const original = await readFile(officialPreloadPath, "utf8");
  for (const method of methods) assert.ok(original.includes(method), `正式 preload 应包含 ${method}`);
  const projectRoot = fileURLToPath(new URL("../../../", import.meta.url));
  const temporaryDirectory = await mkdtemp(join(projectRoot, ".jingshu-dashboard-missing-"));
  let application;
  try {
    // 任务 7 已接通真实桥接；只在临时副本中移除看板方法，继续验证可选合同的降级行为。
    const temporaryDist = join(temporaryDirectory, "dist-electron");
    await cp(fileURLToPath(new URL("../../dist-electron/", import.meta.url)), temporaryDist, { recursive: true });
    await cp(fileURLToPath(new URL("../../dist/", import.meta.url)), join(temporaryDirectory, "dist"), { recursive: true });
    await writeFile(join(temporaryDirectory, "package.json"), JSON.stringify({
      name: "jingshu-dashboard-missing-test", productName: "镜书", version: "0.0.0", private: true,
      type: "module", main: "dist-electron/main.js",
    }));
    const copiedPreloadPath = join(temporaryDist, "original-preload.cjs");
    const wrappedPreloadPath = join(temporaryDist, "preload.cjs");
    await copyFile(wrappedPreloadPath, copiedPreloadPath);
    await writeFile(wrappedPreloadPath, `const { contextBridge } = require("electron");
const expose = contextBridge.exposeInMainWorld.bind(contextBridge);
contextBridge.exposeInMainWorld = (key, api) => {
  if (key !== "jingshu") return expose(key, api);
  const filtered = { ...api };
  for (const method of ${JSON.stringify(methods)}) delete filtered[method];
  return expose(key, filtered);
};
require(${JSON.stringify(copiedPreloadPath)});\n`);
    const args = [...isolated.args];
    args[args.length - 1] = temporaryDirectory;
    application = await electron.launch({ args, env: isolated.env, timeout: 10000 });
    const page = await application.firstWindow();
    const requests = [];
    page.on("request", request => requests.push(request.url()));
    await page.getByRole("heading", { name: "从一部小说开始。", exact: true }).waitFor({ timeout: 5000 });
    assert.equal(await page.locator(".empty-wrap").count(), 1);
    assert.equal(await page.locator(".shelf-stats").count(), 0);
    assert.equal(await page.getByText("作品功能尚未接入当前应用，请等待后续版本。", { exact: true }).count(), 0);
    assert.equal(await page.locator(".notice[role='alert']").count(), 0);
    await page.getByRole("button", { name: "数据看板", exact: true }).click();
    await page.getByRole("heading", { name: "作品数据暂不可用", exact: true }).waitFor();
    await page.getByRole("heading", { name: "评测数据暂不可用", exact: true }).waitFor();
    assert.equal(await page.getByText("暂不可用", { exact: true }).count(), 2);
    assert.equal(await page.getByText("12.3456", { exact: false }).count(), 0);
    assert.equal(await page.getByText("评分卡 v2 · 已冻结", { exact: true }).count(), 0);
    assert.equal(requests.some(url => url.includes("dev-fixtures")), false,
      `正式页面不得读取开发夹具：${requests.filter(url => url.includes("dev-fixtures")).join(" | ")}`);
    assert.equal(await readFile(officialPreloadPath, "utf8"), original, "测试不得改写正式 preload");
  } finally {
    try {
      await application?.close();
      await isolated.dispose();
    } finally {
      await rm(temporaryDirectory, { recursive: true, force: true });
    }
  }
});

test("窗口菜单注册系统最小化与关闭角色及快捷键", { timeout: 20000 }, async () => {
  const isolated = await isolatedEnvironment();
  const application = await electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });
  try {
    const page = await application.firstWindow();
    await page.getByText("本地服务已连接", { exact: false }).waitFor({ timeout: 5000 });
    const items = await application.evaluate(({ Menu }) => Menu.getApplicationMenu().items
      .find(item => item.label === "窗口")?.submenu.items.map(item => ({ label: item.label, role: item.role, accelerator: item.accelerator })));
    assert.deepEqual(items, [
      { label: "最小化", role: "minimize", accelerator: "Cmd+M" },
      { label: "关闭窗口", role: "close", accelerator: "Cmd+W" },
    ]);
  } finally {
    await application.close();
    await isolated.dispose();
  }
});


test("M2 审核点 1 五类编辑、问题定位、草稿保护与确认闭环", { timeout: 45000 }, async () => {
  const isolated = await isolatedEnvironment();
  const server = await fixtureServer();
  let application;
  try {
    await server.listen();
    const address = server.httpServer.address();
    application = await electron.launch({ args: isolated.args,
      env: { ...isolated.env, JINGSHU_DEV_URL: `http://127.0.0.1:${address.port}` }, timeout: 10000 });
    const page = await application.firstWindow();
    await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setSize(1280, 800));
    page.setDefaultTimeout(6000);
    await page.locator(".work-name").filter({ hasText: "雾港来信" }).click();
    await page.evaluate(async () => {
      const { fixtureM1 } = await import("/src/dev-fixtures/index.ts");
      const read = fixtureM1.getReview1Snapshot;
      fixtureM1.getReview1Snapshot = async (...args) => {
        const result = await read(...args);
        if (result.ok) result.data.issues.push({ code: "chapter_summary_test", where: "n1/chapter_01.summary",
          message: "测试章摘要定位", target: { section: "chapters", chapter: 1, field: "summary" } });
        return result;
      };
      const { fixtureM2 } = await import("/src/dev-fixtures/review1-store.ts");
      const edit = fixtureM2.editReview1;
      fixtureM2.editReview1 = async (...args) => {
        const change = args[1];
        if (change.kind === "updateCharacter" && Object.hasOwn(change.values, "characterId"))
          throw new Error("角色 values 不得重复携带 characterId");
        if (change.kind === "updateLocation" && Object.hasOwn(change.values, "locationId"))
          throw new Error("场景 values 不得重复携带 locationId");
        if (change.kind === "updateEpisode") window.__lastEpisodePlotPointIds = [...change.values.plotPointIds];
        return edit(...args);
      };
    });
    const reviewEntry = page.getByRole("button", { name: /审核点 1/ });
    await reviewEntry.getByText("可编辑", { exact: true }).waitFor();
    await reviewEntry.click();
    await page.locator(".review-page").waitFor();
    assert.equal(await page.getByRole("button", { name: "确认审核点 1", exact: true }).isEnabled(), true,
      "前端不能按现有问题数量禁用确认");

    await page.locator(".issue-link").filter({ hasText: "测试章摘要定位" }).click();
    await page.getByRole("tab", { name: /章节理解/ }).waitFor();
    await page.waitForFunction(() => document.activeElement?.getAttribute("data-review-field") === "summary");
    const chapterSummaryFocus = await page.evaluate(() => ({ tag: document.activeElement?.tagName,
      marker: document.activeElement?.getAttribute("data-review-chapter-summary") }));
    await page.getByRole("tab", { name: /角色与场景/ }).click();
    const appearance = page.getByLabel("外貌", { exact: true });
    await appearance.fill("【待人工补充】");
    await page.getByRole("button", { name: "保存修改", exact: true }).click();
    const locatedIssue = page.locator(".issue-link").filter({ hasText: "岑雾的外貌仍有待补充内容" });
    await locatedIssue.waitFor();
    await locatedIssue.click();
    await page.waitForFunction(() => document.activeElement?.getAttribute("data-review-field") === "appearance");

    await appearance.fill("【模拟保存失败】");
    await page.getByRole("button", { name: "保存修改", exact: true }).click();
    await page.getByText("保存未成功，当前输入已保留，请按后端提示处理。", { exact: true }).waitFor();
    assert.equal(await appearance.inputValue(), "【模拟保存失败】");
    await page.getByText("此问题没有可靠定位，请按提示检查。", { exact: true }).waitFor();
    assert.equal(await page.locator(".issue-link").count(), 0, "无 target 的问题不能伪造跳转");
    await appearance.fill("二十七八岁，短发常被海风吹乱；右手虎口有一道旧灼伤。");
    await page.getByLabel("默认服饰", { exact: true }).fill("洗旧的黑灰雨衣，袖口磨白，帆布挎包。");
    await page.getByRole("button", { name: "保存修改", exact: true }).click();
    await page.getByText("当前没有需要处理的问题。", { exact: true }).waitFor();

    await page.locator(".asset-choice").filter({ hasText: "雾港售票厅" }).click();
    const locationDescription = page.getByLabel("环境描述", { exact: true });
    await locationDescription.fill("临海的老旧售票厅，墙面受潮，通告边角已经卷起。");
    await page.getByRole("button", { name: "保存修改", exact: true }).click();
    await page.getByText("已保存。后端返回的问题会保留在右侧面板。", { exact: true }).waitFor();
    assert.match(await locationDescription.inputValue(), /通告边角已经卷起/);

    await page.getByRole("tab", { name: /章节理解/ }).click();
    const pointSummary = page.getByLabel("情节点摘要", { exact: true });
    await pointSummary.fill("停航迫使岑雾留下，旧名字引出失踪往事");
    await page.getByRole("button", { name: "保存情节点", exact: true }).click();
    await page.locator(".review-point").filter({ hasText: "停航迫使岑雾留下" }).waitFor();
    await page.getByRole("button", { name: "新增情节点", exact: true }).click();
    await page.getByLabel("情节点摘要", { exact: true }).fill("新增测试情节点");
    await page.getByRole("button", { name: "新增并保存", exact: true }).click();
    const addedPoint = page.locator(".review-point").filter({ hasText: "新增测试情节点" });
    await addedPoint.waitFor();
    await addedPoint.click();
    await page.getByRole("button", { name: "删除情节点", exact: true }).click();
    await page.getByRole("button", { name: "再次点击确认删除", exact: true }).click();
    await page.waitForFunction(() => !document.querySelector(".review-point-list")?.textContent?.includes("新增测试情节点"));

    await page.getByRole("tab", { name: /分集计划/ }).click();
    const firstEpisode = page.locator(".plan-row").first();
    await firstEpisode.getByLabel("分集标题", { exact: true }).fill("停航（已修订）");
    assert.equal(await page.locator(".plan-row").nth(1).getByLabel("分集标题", { exact: true }).isDisabled(), true,
      "一张分集有草稿时应锁定其他分集，避免多份草稿失控");
    await firstEpisode.getByRole("checkbox", { name: "第 2 章 · 没有寄件人的信留下新的线索", exact: true }).check();
    const earlierPoint = firstEpisode.getByRole("checkbox", { name: "第 1 章 · 停航迫使岑雾留下，旧名字引出失踪往事", exact: true });
    await earlierPoint.uncheck();
    await earlierPoint.check();
    await firstEpisode.getByRole("button", { name: "保存分集", exact: true }).click();
    await page.getByText("已保存。后端返回的问题会保留在右侧面板。", { exact: true }).waitFor();
    assert.equal(await page.locator(".plan-row").nth(1).getByLabel("分集标题", { exact: true }).isEnabled(), true);
    assert.equal(await firstEpisode.getByLabel("分集标题", { exact: true }).inputValue(), "停航（已修订）");
    assert.equal(await firstEpisode.getByRole("checkbox", { name: "第 2 章 · 没有寄件人的信留下新的线索", exact: true }).isChecked(), true);
    assert.deepEqual(await page.evaluate(() => window.__lastEpisodePlotPointIds), ["P01-01", "P02-01"],
      "恢复较早情节点时，保存顺序应按原文而不是勾选先后追加");

    const missingDecision = page.locator(".dropped-row").filter({
      has: page.locator(".decision-editor > strong", { hasText: "第 2 章 · 没有寄件人的信留下新的线索" }) });
    assert.equal(await missingDecision.getByLabel(/取舍（当前：/).inputValue(), "", "missing 不能显示成 keep");
    await missingDecision.getByLabel(/取舍（当前：/).selectOption("keep");
    await missingDecision.getByRole("button", { name: "保存取舍", exact: true }).click();
    await page.getByLabel("取舍（当前：保留）", { exact: true }).first().waitFor();
    const restored = page.locator(".dropped-row").filter({
      has: page.locator(".decision-editor > strong", { hasText: "第 2 章 · 重复寻找修表铺的过程" }) });
    await restored.getByLabel(/取舍（当前：/).selectOption("keep");
    await restored.getByRole("button", { name: "保存取舍", exact: true }).click();
    await restored.getByLabel("取舍（当前：保留）", { exact: true }).waitFor();

    const draftRow = page.locator(".dropped-row").filter({
      has: page.locator(".decision-editor > strong", { hasText: "第 3 章 · 与主线无关的天气闲笔" }) });
    const ambiguousDecision = {
      label: await draftRow.locator(".review-form-field label").first().innerText(),
      value: await draftRow.getByLabel(/取舍（当前：/).inputValue(),
    };
    await draftRow.getByLabel("取舍理由", { exact: true }).fill("尚未保存的理由");
    await page.getByRole("tab", { name: /角色与场景/ }).click();
    assert.equal(await page.getByRole("tab", { name: /分集计划/ }).getAttribute("aria-selected"), "true");
    await page.getByText("当前卡片有未保存修改，请先保存或放弃修改。", { exact: true }).waitFor();
    await draftRow.getByRole("button", { name: "放弃修改", exact: true }).click();
    assert.deepEqual({ chapterSummaryFocus, ambiguousDecision }, {
      chapterSummaryFocus: { tag: "P", marker: "true" },
      ambiguousDecision: { label: "取舍（当前：取舍待澄清）", value: "" },
    }, "章摘要与情节点摘要必须分开定位，后端 ambiguous 不能被 dropped 覆盖");

    await page.getByRole("button", { name: "确认审核点 1", exact: true }).click();
    await page.getByRole("heading", { name: "从章节理解，到逐集分镜。", exact: true }).waitFor();
    const reviewStep = page.locator(".pipe-node").filter({ hasText: "改编方案" });
    assert.match(await reviewStep.innerText(), /已确认/);
    assert.equal(await page.locator(".quote-content").count(), 0, "确认审核点不能自动报价或运行后续节点");
  } finally {
    await application?.close();
    await server.close();
    await isolated.dispose();
  }
});


test("M3 镜头编辑、草稿保护、问题定位、处理删除确认与覆盖报价闭环", { timeout: 60000 }, async () => {
  const isolated = await isolatedEnvironment();
  const server = await fixtureServer();
  let application;
  try {
    await server.listen();
    const address = server.httpServer.address();
    application = await electron.launch({ args: isolated.args,
      env: { ...isolated.env, JINGSHU_DEV_URL: `http://127.0.0.1:${address.port}` }, timeout: 10000 });
    const page = await application.firstWindow();
    await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setSize(1280, 800));
    page.setDefaultTimeout(6000);
    await page.locator(".work-name").filter({ hasText: "第七次潮汐" }).click();
    await page.evaluate(async () => {
      const { fixtureM3 } = await import("/src/dev-fixtures/storyboard-store.ts");
      const edit = fixtureM3.editEpisodeShot;
      fixtureM3.editEpisodeShot = async (...args) => {
        const values = args[3];
        window.__lastShotValues = structuredClone(values);
        if (values.summary === "【模拟保存失败】") return { ok: false, issues: [{ code: "fixture_save_failed",
          where: "summary", message: "模拟保存失败，请保留当前输入。", target: { section: "shot", episodeId: args[1], shotId: args[2], field: "summary" } }] };
        return edit(...args);
      };
      const start = (await import("/src/dev-fixtures/index.ts")).fixtureM1.startProjectJob;
      (await import("/src/dev-fixtures/index.ts")).fixtureM1.startProjectJob = async input => {
        window.__lastRerunStart = structuredClone(input);
        return start(input);
      };
    });
    const entry = page.getByRole("button", { name: /分镜工作台/ });
    await entry.getByText("可编辑", { exact: true }).waitFor();
    await entry.click();
    await page.locator(".storyboard-page").waitFor();
    const summary = page.getByLabel("一句话内容", { exact: true });
    const revisedSummary = "作者修订后的镜头正文较长，需要保留完整信息，同时不能挤占卡片顶部的关键帧区域。";
    async function assertLocationKeepsAppFrame(step) {
      const layout = await page.evaluate(() => {
        const toolbar = document.querySelector(".toolbar").getBoundingClientRect();
        return {
          pageScrollTop: document.scrollingElement?.scrollTop ?? 0,
          bodyScrollTop: document.body.scrollTop,
          appShellScrollTop: document.querySelector(".app-shell").scrollTop,
          contentScrollTop: document.querySelector("main.content").scrollTop,
          toolbar: { top: toolbar.top, bottom: toolbar.bottom, left: toolbar.left, right: toolbar.right },
          viewport: { width: innerWidth, height: innerHeight },
        };
      });
      for (const key of ["pageScrollTop", "bodyScrollTop", "appShellScrollTop", "contentScrollTop"]) {
        assert.equal(layout[key], 0, `${step}不得滚动 ${key}`);
      }
      assert.ok(layout.toolbar.top >= 0 && layout.toolbar.left >= 0
        && layout.toolbar.bottom <= layout.viewport.height && layout.toolbar.right <= layout.viewport.width,
      `${step}后顶部标题栏必须完整位于窗口内：${JSON.stringify(layout)}`);
    }
    async function assertConsistentShotFrames() {
      const frames = await page.locator(".story-shot").evaluateAll(cards => cards.map(card => {
        const visual = card.querySelector(".shot-visual").getBoundingClientRect();
        const placeholder = card.querySelector(".shot-visual > span").getBoundingClientRect();
        const order = card.querySelector(".shot-order").getBoundingClientRect();
        return { height: visual.height, placeholderBottom: placeholder.bottom, orderTop: order.top,
          summary: card.querySelector(".shot-title").textContent };
      }));
      assert.ok(frames.some(frame => frame.summary === revisedSummary), "应使用正文较长的卡片验证关键帧高度");
      for (const frame of frames) {
        assert.equal(frame.height, 102, `关键帧区域应保持固定高度：${JSON.stringify(frames)}`);
        assert.ok(frame.orderTop >= frame.placeholderBottom, `镜号不得与关键帧占位文字重叠：${JSON.stringify(frame)}`);
      }
    }
    async function assertWholeShotLinesAndFooter(step) {
      const layouts = await page.locator(".story-shot").evaluateAll(cards => cards.map(card => {
        const cardRect = card.getBoundingClientRect();
        const copy = card.querySelector(".shot-copy");
        const copyRect = copy.getBoundingClientRect();
        const copyStyle = getComputedStyle(copy);
        const copyVisibleBottom = copyRect.bottom - parseFloat(copyStyle.paddingBottom);
        function textLayout(selector) {
          const element = card.querySelector(selector);
          if (!element) return null;
          const style = getComputedStyle(element);
          const rect = element.getBoundingClientRect();
          if (style.display === "none") return { text: element.textContent, hidden: true };
          const lineHeight = parseFloat(style.lineHeight);
          const visibleHeight = Math.max(0, Math.min(rect.bottom, copyVisibleBottom, cardRect.bottom) - rect.top);
          return { text: element.textContent, hidden: false, top: rect.top, bottom: rect.bottom,
            lineHeight, visibleHeight, copyVisibleBottom };
        }
        function footerLayout(selector) {
          const rect = card.querySelector(selector).getBoundingClientRect();
          return { top: rect.top, bottom: rect.bottom, height: rect.height };
        }
        return { order: card.dataset.shotOrder, card: { top: cardRect.top, bottom: cardRect.bottom },
          summary: textLayout(".shot-title"), dialogue: textLayout(".shot-dialogue"),
          sub: footerLayout(".shot-sub"), flags: footerLayout(".shot-flags"),
          badges: [...card.querySelectorAll(".shot-flags .badge")].map(badge => {
            const rect = badge.getBoundingClientRect();
            return { text: badge.textContent, top: rect.top, bottom: rect.bottom, height: rect.height };
          }) };
      }));
      for (const layout of layouts) {
        for (const [kind, text] of [["摘要", layout.summary], ["对白", layout.dialogue]]) {
          if (!text || text.hidden) continue;
          assert.ok(text.visibleHeight >= text.lineHeight - 1,
            `${step}镜 ${layout.order} 的${kind}至少保留一个完整行：${JSON.stringify(layout)}`);
          assert.ok(text.bottom <= text.copyVisibleBottom + 1,
            `${step}镜 ${layout.order} 的${kind}底边不得越出正文可见区：${JSON.stringify(layout)}`);
          const wholeLineHeight = Math.round(text.visibleHeight / text.lineHeight) * text.lineHeight;
          assert.ok(Math.abs(text.visibleHeight - wholeLineHeight) <= 1,
            `${step}镜 ${layout.order} 的${kind}可见高度必须是行高整数倍：${JSON.stringify(layout)}`);
        }
        for (const [kind, footer] of [["底部信息", layout.sub], ["标记区", layout.flags]]) {
          assert.ok(footer.height > 0 && footer.top >= layout.card.top - 1 && footer.bottom <= layout.card.bottom + 1,
            `${step}镜 ${layout.order} 的${kind}必须完整位于卡片内：${JSON.stringify(layout)}`);
        }
        for (const badge of layout.badges) {
          assert.ok(badge.height > 0 && badge.top >= layout.card.top - 1 && badge.bottom <= layout.card.bottom + 1,
            `${step}镜 ${layout.order} 的“${badge.text}”必须完整可见：${JSON.stringify(layout)}`);
        }
      }
      return layouts;
    }
    assert.equal(await summary.isEnabled(), true);
    await summary.fill("尚未保存的镜头摘要");
    await page.locator('.story-shot[data-shot-order="2"]').click();
    assert.equal(await summary.inputValue(), "尚未保存的镜头摘要");
    await page.getByText("当前镜头有未保存修改，请先保存或放弃修改。", { exact: true }).waitFor();
    assert.equal(await page.getByRole("heading", { name: "第 1 场 · 镜 01", exact: true }).count(), 1);
    await page.getByRole("button", { name: "设置", exact: true }).click();
    await page.locator(".storyboard-page").waitFor();
    assert.equal(await summary.inputValue(), "尚未保存的镜头摘要", "侧栏离开也必须受未保存保护");
    await summary.fill("【模拟保存失败】");
    await page.getByRole("button", { name: "保存镜头", exact: true }).click();
    await page.getByText("保存未成功，当前输入已保留，请按后端提示处理。", { exact: true }).waitFor();
    assert.equal(await summary.inputValue(), "【模拟保存失败】");
    const failedSaveIssues = page.getByRole("region", { name: "本集问题", exact: true });
    await failedSaveIssues.locator(".episode-issue").filter({ hasText: "一句话内容" }).click();
    await page.waitForFunction(() => document.activeElement?.getAttribute("data-review2-field") === "summary");
    assert.equal(await summary.inputValue(), "【模拟保存失败】", "当前镜头内的失败定位不得清空未保存草稿");
    await assertLocationKeepsAppFrame("保存失败后定位");
    await summary.fill(revisedSummary);
    await page.getByLabel("画面描述", { exact: true }).fill("岑雾在海雾中展开信件，冷光落在信封边缘。");
    await page.getByLabel("动作", { exact: true }).fill("岑雾展开信件，停住呼吸，抬头望向灯塔。");
    await page.getByLabel("时长（秒）", { exact: true }).fill("5.5");
    await page.getByLabel("岑雾的表情", { exact: true }).fill("惊讶而克制");
    await page.getByLabel("岑雾的站位与姿态", { exact: true }).fill("画面右侧，双手持信");
    await page.getByLabel("台词 1 文字", { exact: true }).fill("这一次，我会亲自找出寄信人。");
    await page.getByRole("button", { name: "保存镜头", exact: true }).click();
    await page.getByText("镜头已保存，页面已更新为后端返回的最新快照。", { exact: true }).waitFor();
    const submitted = await page.evaluate(() => window.__lastShotValues);
    assert.equal(submitted.summary, revisedSummary);
    assert.equal(submitted.durationSec, 5.5);
    assert.deepEqual(submitted.dialogues, ["这一次，我会亲自找出寄信人。"]);
    assert.deepEqual(submitted.characters, [{ characterId: "C01", expression: "惊讶而克制", posePosition: "画面右侧，双手持信" }]);
    assert.equal(Object.hasOwn(submitted.characters[0], "outfitId"), false);
    assert.equal(Object.hasOwn(submitted, "shotId"), false);
    await page.locator('.story-shot[data-shot-order="2"]').click();
    await page.locator('.story-shot[data-shot-order="1"]').click();
    assert.equal(await summary.inputValue(), revisedSummary);
    assert.equal(await page.getByLabel("台词 1 文字", { exact: true }).inputValue(), "这一次，我会亲自找出寄信人。");

    await page.getByLabel("添加出镜角色", { exact: true }).selectOption("C00");
    const addedExpression = page.getByLabel("路人的表情", { exact: true });
    const addedPose = page.getByLabel("路人的站位与姿态", { exact: true });
    assert.equal(await addedExpression.isDisabled(), true, "新增角色首次保存前不可编辑表情");
    assert.equal(await addedPose.isDisabled(), true, "新增角色首次保存前不可编辑站位");
    assert.equal(await addedExpression.inputValue(), "自然");
    assert.equal(await addedPose.inputValue(), "画面内");
    await page.getByText("保存后可编辑", { exact: true }).waitFor();
    await page.getByRole("button", { name: "保存镜头", exact: true }).click();
    await page.getByText("镜头已保存，页面已更新为后端返回的最新快照。", { exact: true }).waitFor();
    assert.deepEqual((await page.evaluate(() => window.__lastShotValues)).characters.at(-1),
      { characterId: "C00", expression: "自然", posePosition: "画面内" });
    assert.equal(await addedExpression.isEnabled(), true, "后端快照包含新角色后解锁表情");
    assert.equal(await addedPose.isEnabled(), true, "后端快照包含新角色后解锁站位");
    assert.equal(await page.getByText("保存后可编辑", { exact: true }).count(), 0);

    await summary.fill("追溯前尚未保存");
    await page.getByRole("tab", { name: "追溯链", exact: true }).click();
    await page.getByText("当前镜头有未保存修改，请先保存或放弃修改。", { exact: true }).waitFor();
    assert.equal(await page.getByRole("tab", { name: "镜头内容", exact: true }).getAttribute("aria-selected"), "true");
    await page.getByRole("button", { name: "放弃修改", exact: true }).click();
    await page.getByRole("tab", { name: "追溯链", exact: true }).click();
    await page.locator(".trace-flow").waitFor();
    assert.ok(await page.locator(".trace-node.active").count() >= 4);
    await page.getByRole("tab", { name: "镜头内容", exact: true }).click();

    await page.getByRole("button", { name: "确认本集", exact: true }).click();
    const issuePanel = page.getByRole("region", { name: "本集问题", exact: true });
    await issuePanel.waitFor();
    assert.ok(await issuePanel.locator(".episode-issue").count() >= 2);
    assert.equal(await issuePanel.getByText("此问题没有可靠定位，请按提示检查。", { exact: true }).count(), 1);
    await issuePanel.locator(".episode-issue").filter({ hasText: "本集摘要需要" }).click();
    await page.waitForFunction(() => document.activeElement?.hasAttribute("data-episode-summary"));
    await issuePanel.locator(".episode-issue").filter({ hasText: "角色动作与站位" }).click();
    await page.waitForFunction(() => document.activeElement?.getAttribute("data-review2-field") === "action");
    await assertConsistentShotFrames();
    await assertWholeShotLinesAndFooter("确认被拒");
    await assertLocationKeepsAppFrame("确认被拒后定位");
    await page.getByRole("button", { name: "标记为已处理", exact: true }).click();
    await issuePanel.getByText("画面描述仍有待补充内容，请补全后再处理。", { exact: true }).waitFor();
    await issuePanel.locator(".episode-issue").filter({ hasText: "画面描述仍有待补充" }).click();
    await page.waitForFunction(() => document.activeElement?.getAttribute("data-review2-field") === "keyframe");
    await assertWholeShotLinesAndFooter("保底占位");
    await assertLocationKeepsAppFrame("保底占位定位");
    await page.getByLabel("画面描述", { exact: true }).fill("信封第二行字在冷光中完整显现，岑雾的手指停在字旁。");
    await page.getByLabel("动作", { exact: true }).fill("岑雾用指尖描过第二行字，随后把信收进雨衣内袋。");
    await page.getByRole("button", { name: "保存镜头", exact: true }).click();
    await page.getByText("镜头已保存，页面已更新为后端返回的最新快照。", { exact: true }).waitFor();
    await page.getByRole("button", { name: "标记为已处理", exact: true }).waitFor();
    assert.equal(await page.getByRole("button", { name: "标记为已处理", exact: true }).isEnabled(), true);
    await page.getByRole("button", { name: "标记为已处理", exact: true }).click();
    await page.getByText("已标记为已处理；后续修改仍需单独保存镜头。", { exact: true }).waitFor();
    assert.equal(await page.getByRole("button", { name: "标记为已处理", exact: true }).count(), 0);

    await page.locator('.story-shot[data-shot-order="5"]').click();
    await page.getByRole("button", { name: "删除镜头", exact: true }).click();
    const deletion = page.getByRole("alertdialog", { name: /删除第 2 场 · 镜 05/ });
    await deletion.waitFor();
    await deletion.getByText("重新生成可能重新出现被删的内容，但不保证和原镜头相同。", { exact: false }).waitFor();
    await deletion.getByRole("button", { name: "取消", exact: true }).click();
    assert.equal(await page.locator(".story-shot").count(), 5);
    await page.getByRole("button", { name: "删除镜头", exact: true }).click();
    await deletion.getByRole("button", { name: "确认删除镜头", exact: true }).click();
    await page.getByText("镜头已删除，页面已更新为后端返回的最新快照。", { exact: true }).waitFor();
    assert.equal(await page.locator(".story-shot").count(), 4);
    await page.getByText("相对原始输出已删除 1 个镜头。", { exact: true }).waitFor();

    const readsBeforeApproval = await page.evaluate(async () => {
      const { fixtureM1 } = await import("/src/dev-fixtures/index.ts");
      const read = fixtureM1.getProjectOverview;
      window.__approvalOverviewReads = 0;
      fixtureM1.getProjectOverview = async (...args) => {
        window.__approvalOverviewReads += 1;
        return read(...args);
      };
      return window.__approvalOverviewReads;
    });
    assert.equal(readsBeforeApproval, 0);
    await page.getByRole("button", { name: "确认本集", exact: true }).click();
    await page.getByText("本集已确认；未自动报价，也没有运行后续节点。", { exact: true }).waitFor();
    await page.locator(".episode-summary").getByText("已确认", { exact: true }).first().waitFor();
    await page.getByText("台词与剧本存在差异，请确认这是有意的改编。", { exact: true }).waitFor();
    assert.equal(await page.evaluate(() => window.__approvalOverviewReads), 1);
    assert.equal(await page.getByRole("dialog").count(), 0);
    assert.equal(await page.locator(".storyboard-quote").count(), 0);

    await page.evaluate(async () => {
      const { fixtureM1 } = await import("/src/dev-fixtures/index.ts");
      window.__estimateProject = fixtureM1.estimateProject;
      fixtureM1.estimateProject = async (...args) => {
        const result = await window.__estimateProject(...args);
        if (!result.ok || args[1].action !== "rerun") return result;
        return { ok: true, data: { ...result.data, canStart: false,
          blockedIssues: [{ code: "missing_key", where: "settings",
            message: "请先在设置中填写所需模型服务的密钥，再确认运行。" }] } };
      };
    });
    await page.getByRole("button", { name: "重新生成", exact: true }).click();
    const quote = page.getByRole("dialog", { name: "重新生成分镜", exact: true });
    await quote.waitFor();
    await quote.getByText("第 1 集分镜", { exact: true }).waitFor();
    const blockedNext = quote.getByRole("button", { name: "下一步：核对覆盖内容", exact: true });
    assert.equal(await blockedNext.isEnabled(), true, "不能开始运行也必须允许查看后端覆盖清单");
    await blockedNext.click();
    const blockedOverwrite = page.getByRole("alertdialog", { name: "确认覆盖这些人工修改？", exact: true });
    await blockedOverwrite.waitFor();
    const blockedChanges = await blockedOverwrite.locator(".overwrite-list li").allTextContents();
    assert.ok(blockedChanges.length >= 2);
    assert.ok(blockedChanges.every(change => /第 \d+ 集 · 第 \d+ 场 · 镜 \d{2}/.test(change)),
      `覆盖清单必须保留后端中文镜号：${JSON.stringify(blockedChanges)}`);
    assert.equal(await blockedOverwrite.getByRole("button", { name: "确认覆盖并重新生成", exact: true }).isDisabled(), true);
    await blockedOverwrite.getByText("请先在设置中填写所需模型服务的密钥，再确认运行。", { exact: true }).waitFor();
    assert.equal(await page.evaluate(() => window.__lastRerunStart === undefined), true);
    await blockedOverwrite.getByRole("button", { name: "返回报价", exact: true }).click();
    await quote.getByRole("button", { name: "取消", exact: true }).click();
    await page.evaluate(async () => {
      const { fixtureM1 } = await import("/src/dev-fixtures/index.ts");
      fixtureM1.estimateProject = window.__estimateProject;
    });

    await page.getByRole("button", { name: "重新生成", exact: true }).click();
    await quote.waitFor();
    await quote.getByText("第 1 集分镜", { exact: true }).waitFor();
    await quote.getByRole("button", { name: "下一步：核对覆盖内容", exact: true }).click();
    const overwrite = page.getByRole("alertdialog", { name: "确认覆盖这些人工修改？", exact: true });
    await overwrite.waitFor();
    assert.equal(await page.evaluate(() => window.__lastRerunStart === undefined), true);
    assert.ok(await overwrite.locator(".overwrite-list li").count() >= 2);
    await overwrite.getByRole("button", { name: "确认覆盖并重新生成", exact: true }).click();
    await page.getByText("重新生成任务已开始；可在作品总览查看进度。", { exact: true }).waitFor();
    assert.equal(await page.evaluate(() => window.__lastRerunStart.force), true);
    assert.match(await page.evaluate(() => window.__lastRerunStart.quoteId), /^quote-tide-/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  } finally {
    await application?.close();
    await server.close();
    await isolated.dispose();
  }
});

test("M3 写方法未接入时各操作独立只读，示例仍不可修改", { timeout: 35000 }, async () => {
  const isolated = await isolatedEnvironment();
  const server = await fixtureServer();
  let application;
  try {
    await server.listen();
    const address = server.httpServer.address();
    application = await electron.launch({ args: isolated.args,
      env: { ...isolated.env, JINGSHU_DEV_URL: `http://127.0.0.1:${address.port}` }, timeout: 10000 });
    const page = await application.firstWindow();
    page.setDefaultTimeout(6000);
    await page.evaluate(() => { window.__m3Missing = ["editEpisodeShot", "markShotHandled", "deleteEpisodeShot", "approveEpisode"]; });
    await page.locator(".work-name").filter({ hasText: "第七次潮汐" }).click();
    const entry = page.getByRole("button", { name: /分镜工作台/ });
    await entry.getByText("只读", { exact: true }).waitFor();
    await entry.click();
    await page.locator(".storyboard-page").waitFor();
    await page.locator('.story-shot[data-shot-order="3"]').click();
    assert.equal(await page.getByLabel("一句话内容", { exact: true }).isDisabled(), true);
    for (const name of ["保存镜头", "标记为已处理", "删除镜头", "确认本集"]) {
      const button = page.getByRole("button", { name: new RegExp(`^${name}`) });
      assert.equal(await button.isDisabled(), true, `${name}未接入时不可写`);
      assert.match(await button.getAttribute("title"), /尚未接入|只读/);
    }
    await page.getByRole("button", { name: "书架", exact: true }).click();
    await page.evaluate(() => { window.__m3Missing = []; });
    await page.getByRole("button", { name: /示例作品：雨停之后/ }).click();
    await entry.getByText("只读", { exact: true }).waitFor();
    await entry.click();
    await page.locator(".storyboard-page").waitFor();
    assert.equal(await page.getByLabel("一句话内容", { exact: true }).isDisabled(), true);
    assert.equal(await page.getByRole("button", { name: "确认本集", exact: true }).isDisabled(), true);
    assert.equal(await page.getByRole("button", { name: "重新生成", exact: true }).isDisabled(), true);
  } finally {
    await application?.close();
    await server.close();
    await isolated.dispose();
  }
});


async function openM4Fixture(requireBackend = true, appPathOverride = null) {
  const isolated = await isolatedEnvironment();
  const server = await fixtureServer();
  await server.listen();
  let application;
  try {
    const address = server.httpServer.address();
    const args = [...isolated.args];
    if (appPathOverride) args[args.length - 1] = appPathOverride;
    application = await electron.launch({ args,
      env: { ...isolated.env, JINGSHU_DEV_URL: `http://127.0.0.1:${address.port}` }, timeout: 10000 });
    const page = await application.firstWindow();
    await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setSize(1280, 800));
    page.setDefaultTimeout(6000);
    if (requireBackend) await page.getByText("本地服务已连接", { exact: false }).waitFor();
    else await page.locator(".work-name").first().waitFor();
    return { isolated, server, application, page };
  } catch (error) {
    await application?.close();
    await server.close();
    await isolated.dispose();
    throw error;
  }
}

async function installM4ExportFixture(page) {
  await page.evaluate(async () => {
    const { m4 } = await import("/src/m4.ts");
    window.__m4CanExport = false;
    window.__m4PreviewCalls = [];
    window.__m4ExportCalls = [];
    window.__m4RevealCalls = [];
    window.__m4Revision = 1;
    m4.getExportPreview = async (projectId, selection) => {
      window.__m4PreviewCalls.push({ projectId, selection: structuredClone(selection) });
      const episodeIds = selection.episodeIds === null ? (window.__m4OnlyUnconfirmed ? [] : ["E01"]) : [...selection.episodeIds];
      const include = selection.includeUnconfirmed;
      const selected = id => episodeIds.includes(id);
      const selectable = id => id === "E01" || (id === "E02" && include);
      if (window.__m4OnlyUnconfirmed) return { ok: true, data: {
        revision: "revision-unconfirmed", projectName: "雾港来信", isExample: false,
        selection: { ...selection, episodeIds },
        episodes: [{ episodeId: "E01", label: "第 1 集", title: "雨停之前", shotCount: 19, totalDurationSeconds: 78,
          summaryLabel: "19 镜 · 78 秒", selected: selected("E01"), selectable: include,
          unavailableReason: include ? null : "请先开启‘包含未确认’", reviewState: "unconfirmed", statusLabel: "未确认", needsHuman: false, warnings: [] }],
        selectedEpisodeCount: episodeIds.length, selectedShotCount: selected("E01") ? 19 : 0,
        suggestedFileName: "雾港来信_分镜.xlsx", canExport: include && selected("E01"), warnings: [], blockedIssues: [],
      } };
      return { ok: true, data: {
        revision: `revision-${window.__m4Revision}`, projectName: "雾港来信", isExample: false,
        selection: { ...selection, episodeIds },
        episodes: [
          { episodeId: "E01", label: "第 1 集", title: "雨停之前", shotCount: 19, totalDurationSeconds: 78,
            summaryLabel: "19 镜 · 78 秒", selected: selected("E01"), selectable: selectable("E01"), unavailableReason: null,
            reviewState: "confirmed", statusLabel: "已确认", needsHuman: false, warnings: [] },
          { episodeId: "E02", label: "第 2 集", title: "失物招领", shotCount: 22, totalDurationSeconds: 88,
            summaryLabel: "22 镜 · 88 秒", selected: selected("E02"), selectable: selectable("E02"),
            unavailableReason: include ? null : "请先开启‘包含未确认’", reviewState: "unconfirmed", statusLabel: "未确认", needsHuman: false,
            warnings: include && selected("E02") ? ["文件中会标注‘未确认’。"] : [] },
          { episodeId: "E03", label: "第 3 集", title: "尚未生成", shotCount: null, totalDurationSeconds: null,
            summaryLabel: null, selected: false, selectable: false, unavailableReason: "本集尚未生成分镜",
            reviewState: "unavailable", statusLabel: "不可导出", needsHuman: false, warnings: [] },
        ],
        selectedEpisodeCount: episodeIds.length, selectedShotCount: selected("E02") ? 41 : 19,
        suggestedFileName: "雾港来信_分镜.pdf", canExport: window.__m4CanExport && episodeIds.length > 0,
        warnings: include && selected("E02") ? ["本次包含未确认内容，文件中会明确标注。"] : ["导出只读取当前分镜，不会修改作品。"],
        blockedIssues: window.__m4CanExport ? [] : [{ code: "fixture_blocked", where: "selection", message: "当前选择暂时不能导出，请核对集范围。" }],
      } };
    };
    m4.exportProject = async (projectId, request) => {
      window.__m4ExportCalls.push({ projectId, request: structuredClone(request) });
      if (window.__m4ExportMode === "changed") return { ok: false, issues: [{ code: "export_changed", where: "revision", message: "分镜内容已变化，已刷新导出范围，请核对后重试。" }] };
      if (window.__m4ExportMode === "failed") return { ok: false, issues: [{ code: "fixture_write_failed", where: "export", message: "后端未能写出文件，请按提示处理。" }] };
      if (window.__m4ExportMode === "cancelled") return { ok: true, data: { status: "cancelled" } };
      if (window.__m4HoldExport) await new Promise(resolve => { window.__m4FinishExport = resolve; });
      return { ok: true, data: { status: "saved", fileName: "雾港来信_分镜脚本.pdf", format: "pdf", exportId: "export-only-id",
        saveLocationLabel: "文件夹「镜书导出」", episodeCount: request.episodeIds.length, warnings: ["本次文件包含未确认标记。"] } };
    };
    m4.revealExport = async exportId => {
      window.__m4RevealCalls.push(exportId);
      return { ok: true, data: { status: "requested" } };
    };
  });
}

test("M4 方法未接通时导出与报告明确暂不可用且没有演示数据", { timeout: 35000 }, async () => {
  const methods = ["getExportPreview", "exportProject", "revealExport", "getEvaluationReport"];
  const officialPreloadPath = fileURLToPath(new URL("../../dist-electron/preload.cjs", import.meta.url));
  const original = await readFile(officialPreloadPath, "utf8");
  for (const method of methods) assert.ok(original.includes(method), `正式 preload 应包含 ${method}`);
  const projectRoot = fileURLToPath(new URL("../../../", import.meta.url));
  const temporaryDirectory = await mkdtemp(join(projectRoot, ".jingshu-m4-missing-"));
  let fixture;
  try {
    // 临时应用与 desktop 同级，真实后端仍从原项目根目录启动；正式构建目录全程只读。
    const temporaryDist = join(temporaryDirectory, "dist-electron");
    await cp(fileURLToPath(new URL("../../dist-electron/", import.meta.url)), temporaryDist, { recursive: true });
    await writeFile(join(temporaryDirectory, "package.json"), JSON.stringify({
      name: "jingshu-m4-missing-test", productName: "镜书", version: "0.0.0", private: true,
      type: "module", main: "dist-electron/main.js",
    }));
    const copiedPreloadPath = join(temporaryDist, "original-preload.cjs");
    const wrappedPreloadPath = join(temporaryDist, "preload.cjs");
    await copyFile(wrappedPreloadPath, copiedPreloadPath);
    // 桥接对象及全局属性只读，因此在临时副本中真正不暴露四个方法。
    await writeFile(wrappedPreloadPath, `const { contextBridge } = require("electron");
const expose = contextBridge.exposeInMainWorld.bind(contextBridge);
contextBridge.exposeInMainWorld = (key, api) => {
  if (key !== "jingshu") return expose(key, api);
  const filtered = { ...api };
  for (const method of ${JSON.stringify(methods)}) delete filtered[method];
  return expose(key, filtered);
};
require(${JSON.stringify(copiedPreloadPath)});\n`);
    fixture = await openM4Fixture(false, temporaryDirectory);
    const { page } = fixture;
    await page.evaluate(async () => {
      const { hasM4Method } = await import("/src/m4.ts");
      const methods = ["getExportPreview", "exportProject", "revealExport", "getEvaluationReport"];
      if (methods.some(method => hasM4Method(method))) throw new Error("测试未能模拟 M4 方法不存在");
    });
    assert.equal(await readFile(officialPreloadPath, "utf8"), original, "测试不得改写正式 preload");
    await page.locator(".work-name").filter({ hasText: "雾港来信" }).click();
    await page.getByRole("button", { name: "导出分镜", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "导出暂不可用", exact: true });
    await dialog.waitFor();
    await dialog.getByText("当前应用尚未接通导出接口。", { exact: false }).waitFor();
    assert.equal(await dialog.getByText("雨停之前", { exact: true }).count(), 0);
    await dialog.getByRole("button", { name: "关闭", exact: true }).click();
    await page.getByRole("button", { name: "评测报告", exact: true }).click();
    await page.getByRole("heading", { name: "评测报告暂不可用", exact: true }).waitFor();
    await page.getByText("当前应用尚未接通评测报告接口。", { exact: false }).waitFor();
    assert.equal(await page.getByText("一页结论", { exact: true }).count(), 0);
    assert.equal(await page.locator(".report-article").count(), 0);
  } finally {
    try {
      if (fixture) {
        await fixture.application.close(); await fixture.server.close(); await fixture.isolated.dispose();
      }
    } finally {
      await rm(temporaryDirectory, { recursive: true, force: true });
    }
  }
});

test("M4 导出预览、包含未确认、导出中、成功定位与安静取消", { timeout: 45000 }, async () => {
  const { isolated, server, application, page } = await openM4Fixture();
  try {
    await installM4ExportFixture(page);
    await page.locator(".work-name").filter({ hasText: "雾港来信" }).click();
    await page.getByRole("button", { name: "导出分镜", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "选择格式与集", exact: true });
    await dialog.waitFor();
    await dialog.getByText("当前选择暂时不能导出，请核对集范围。", { exact: true }).waitFor();
    await dialog.getByText("导出只读取当前分镜，不会修改作品。", { exact: true }).waitFor();
    await dialog.getByText("19 镜 · 78 秒", { exact: true }).waitFor();
    await dialog.getByText("请先开启‘包含未确认’", { exact: true }).waitFor();
    assert.equal(await dialog.getByRole("button", { name: "导出 PDF 分镜脚本", exact: true }).count(), 0);
    assert.equal(await dialog.getByRole("button", { name: "导出 Excel 分镜表", exact: true }).isDisabled(), true);
    await page.evaluate(() => { window.__m4CanExport = true; });
    await dialog.getByRole("radio", { name: /PDF 分镜脚本/ }).check();
    await dialog.getByRole("button", { name: "导出 PDF 分镜脚本", exact: true }).waitFor();
    await dialog.getByRole("checkbox", { name: /包含未确认内容/ }).check();
    const second = dialog.getByRole("checkbox", { name: /第 2 集/ });
    assert.equal(await second.isEnabled(), true);
    await second.check();
    await dialog.getByText("本次包含未确认内容，文件中会明确标注。", { exact: true }).waitFor();
    await page.evaluate(() => { window.__m4HoldExport = true; });
    await dialog.getByRole("button", { name: "导出 PDF 分镜脚本", exact: true }).click();
    await page.getByRole("dialog", { name: "正在导出", exact: true }).waitFor();
    await page.getByRole("status").filter({ hasText: "正在导出…" }).waitFor();
    assert.equal(await page.getByRole("button", { name: "正在导出…", exact: true }).isDisabled(), true);
    await page.evaluate(() => { window.__m4HoldExport = false; window.__m4FinishExport(); });
    const success = page.getByRole("dialog", { name: "分镜已导出", exact: true });
    await success.waitFor();
    await success.getByText("雾港来信_分镜脚本.pdf", { exact: true }).waitFor();
    await success.getByText("文件夹「镜书导出」", { exact: true }).waitFor();
    await success.getByRole("button", { name: "在访达中显示", exact: true }).click();
    assert.deepEqual(await page.evaluate(() => window.__m4RevealCalls), ["export-only-id"]);
    const exportCalls = await page.evaluate(() => window.__m4ExportCalls);
    assert.equal(exportCalls.length, 1);
    assert.equal(exportCalls[0].projectId, "harbor");
    assert.deepEqual(exportCalls[0].request, { format: "pdf", episodeIds: ["E01", "E02"], includeUnconfirmed: true, revision: "revision-1" });
    assert.ok(await page.evaluate(() => window.__m4PreviewCalls.length) >= 4);
    await success.getByRole("button", { name: "完成", exact: true }).click();

    await page.evaluate(() => { window.__m4ExportMode = "cancelled"; });
    await page.getByRole("button", { name: "导出分镜", exact: true }).click();
    await page.getByRole("dialog", { name: "选择格式与集", exact: true }).waitFor();
    await page.getByRole("button", { name: "导出 Excel 分镜表", exact: true }).click();
    await page.getByRole("dialog").waitFor({ state: "detached" });
    assert.equal(await page.getByText("已取消", { exact: false }).count(), 0);
    assert.equal(await page.locator(".notice[role='alert']").count(), 0);

    await page.evaluate(() => { window.__m4OnlyUnconfirmed = true; });
    await page.getByRole("button", { name: "导出分镜", exact: true }).click();
    const empty = page.getByRole("dialog", { name: "选择格式与集", exact: true });
    await empty.getByRole("heading", { name: "还没有已确认的集", exact: true }).waitFor();
    await empty.getByRole("checkbox", { name: /包含未确认内容/ }).check();
    const onlyUnconfirmed = empty.getByRole("checkbox", { name: /第 1 集/ });
    assert.equal(await onlyUnconfirmed.isEnabled(), true, "开启包含未确认后应能选择未确认集");
    await onlyUnconfirmed.check();
    assert.equal(await empty.getByRole("button", { name: "导出 Excel 分镜表", exact: true }).isEnabled(), true);
    await empty.getByRole("button", { name: "取消", exact: true }).click();
  } finally {
    await application.close(); await server.close(); await isolated.dispose();
  }
});

test("M4 内容变化先刷新预览，普通失败保留选择并可重试", { timeout: 40000 }, async () => {
  const { isolated, server, application, page } = await openM4Fixture();
  try {
    await installM4ExportFixture(page);
    await page.evaluate(() => { window.__m4CanExport = true; window.__m4ExportMode = "changed"; });
    await page.locator(".work-name").filter({ hasText: "雾港来信" }).click();
    await page.getByRole("button", { name: "导出分镜", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "选择格式与集", exact: true });
    await dialog.waitFor();
    await dialog.getByRole("radio", { name: /PDF 分镜脚本/ }).check();
    const before = await page.evaluate(() => window.__m4PreviewCalls.length);
    await dialog.getByRole("button", { name: "导出 PDF 分镜脚本", exact: true }).click();
    await dialog.getByText("分镜内容已变化，已刷新导出范围，请核对后重试。", { exact: true }).waitFor();
    assert.equal(await page.evaluate(() => window.__m4PreviewCalls.length), before + 1);
    assert.equal(await page.evaluate(() => window.__m4ExportCalls.length), 1, "export_changed 不得自动再次导出");
    await page.evaluate(() => { window.__m4ExportMode = "failed"; });
    await dialog.getByRole("button", { name: "导出 PDF 分镜脚本", exact: true }).click();
    const failure = page.getByRole("dialog", { name: "暂时无法导出", exact: true });
    await failure.waitFor();
    await failure.getByText("后端未能写出文件，请按提示处理。", { exact: true }).waitFor();
    await failure.getByText("已保留“PDF 分镜脚本”和本次集范围，可按原选择重试。", { exact: true }).waitFor();
    await page.evaluate(() => { window.__m4ExportMode = "saved"; });
    await failure.getByRole("button", { name: "重试导出", exact: true }).click();
    await page.getByRole("dialog", { name: "分镜已导出", exact: true }).waitFor();
    assert.equal(await page.evaluate(() => window.__m4ExportCalls.length), 3);
  } finally {
    await application.close(); await server.close(); await isolated.dispose();
  }
});

test("M4 关闭包含未确认后由后端恢复默认集并可正常导出", { timeout: 35000 }, async () => {
  const { isolated, server, application, page } = await openM4Fixture();
  try {
    await installM4ExportFixture(page);
    await page.evaluate(() => { window.__m4CanExport = true; });
    await page.locator(".work-name").filter({ hasText: "雾港来信" }).click();
    await page.getByRole("button", { name: "导出分镜", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "选择格式与集", exact: true });
    await dialog.waitFor();
    const include = dialog.getByRole("checkbox", { name: /包含未确认内容/ });
    await include.check();
    await dialog.getByRole("checkbox", { name: /第 2 集/ }).check();
    await include.uncheck();
    assert.deepEqual(await page.evaluate(() => window.__m4PreviewCalls.at(-1).selection),
      { format: "xlsx", episodeIds: null, includeUnconfirmed: false },
      "关闭包含未确认必须让后端重新给出默认集范围");
    const second = dialog.getByRole("checkbox", { name: /第 2 集/ });
    assert.equal(await second.isChecked(), false);
    assert.equal(await second.isDisabled(), true);
    const exportButton = dialog.getByRole("button", { name: "导出 Excel 分镜表", exact: true });
    assert.equal(await exportButton.isEnabled(), true);
    await exportButton.click();
    await page.getByRole("dialog", { name: "分镜已导出", exact: true }).waitFor();
    assert.deepEqual(await page.evaluate(() => window.__m4ExportCalls.at(-1).request),
      { format: "xlsx", episodeIds: ["E01"], includeUnconfirmed: false, revision: "revision-1" });
  } finally {
    await application.close(); await server.close(); await isolated.dispose();
  }
});

test("M4 评测报告按白名单渲染、隐藏空元信息且文本不成为链接或脚本", { timeout: 35000 }, async () => {
  const { isolated, server, application, page } = await openM4Fixture();
  try {
    await page.evaluate(async () => {
      const { m4 } = await import("/src/m4.ts");
      m4.getEvaluationReport = async () => ({ ok: true, data: {
        title: "测试评测报告", sourceName: "report.md", sourceSha256: "test-sha", metadataLabel: null,
        notices: ["这是随应用附带的历史报告。", "引用文件未随应用收录"],
        blocks: [
          { kind: "heading", level: 2, content: [{ kind: "text", text: "0. 一页结论" }] },
          { kind: "paragraph", content: [
            { kind: "text", text: "普通文字" }, { kind: "strong", children: [{ kind: "text", text: "重点" }] },
            { kind: "emphasis", children: [{ kind: "text", text: "斜体" }] }, { kind: "strike", children: [{ kind: "text", text: "删除线" }] },
            { kind: "break" }, { kind: "code", text: "<img src=x onerror=window.__reportScript=1>" },
          ] },
          { kind: "quote", children: [{ kind: "paragraph", content: [{ kind: "text", text: "方向性证据，不是统计定论。" }] }] },
          { kind: "list", ordered: true, start: 3, items: [
            [{ kind: "paragraph", content: [{ kind: "text", text: "有序条目" }] }],
            [{ kind: "paragraph", content: [{ kind: "text", text: "嵌套条目" }] },
              { kind: "list", ordered: false, start: 1, items: [[{ kind: "paragraph", content: [{ kind: "text", text: "无序子项" }] }]] }],
          ] },
          { kind: "table", header: [[{ kind: "text", text: "指标" }], [{ kind: "text", text: "结果" }]],
            rows: [[[{ kind: "text", text: "钩子具体性" }], [{ kind: "text", text: "4.0" }]]] },
          { kind: "code", text: "只读代码块" }, { kind: "rule" },
          { kind: "heading", level: 3, content: [{ kind: "text", text: "三级小节" }] },
          { kind: "heading", level: 4, content: [{ kind: "text", text: "四级小节" }] },
          { kind: "heading", level: 5, content: [{ kind: "text", text: "五级小节" }] },
          { kind: "heading", level: 6, content: [{ kind: "text", text: "六级小节" }] },
          { kind: "heading", level: 1, content: [{ kind: "text", text: "一级标题" }] },
        ],
      } });
    });
    await page.getByRole("button", { name: "评测报告", exact: true }).click();
    const article = page.locator(".report-article");
    await article.waitFor();
    await page.getByRole("heading", { name: "测试评测报告", exact: true }).waitFor();
    const articleText = await article.innerText();
    for (const text of ["普通文字", "重点", "斜体", "删除线", "方向性证据，不是统计定论。", "有序条目", "无序子项", "钩子具体性", "只读代码块", "六级小节"])
      assert.ok(articleText.includes(text), `报告应保留白名单文本：${text}`);
    await article.getByText("<img src=x onerror=window.__reportScript=1>", { exact: true }).waitFor();
    assert.equal(await page.evaluate(() => window.__reportScript), undefined);
    assert.equal(await article.locator("a").count(), 0);
    assert.equal(await article.locator("script, iframe, img, svg").count(), 0);
    assert.equal(await article.locator("ol").first().getAttribute("start"), "3");
    assert.equal(await article.locator("hr").count(), 1);
    const reportBody = article.locator(".report-body");
    for (const selector of ["h1", "h2", "h3", "h4", "h5", "h6", "strong", "em", "del", "blockquote", "pre code", "br"])
      assert.equal(await reportBody.locator(selector).count(), 1, `报告应渲染白名单元素：${selector}`);
    assert.equal(await page.locator(".toolbar").innerText(), "评测报告");
    await page.getByRole("button", { name: "0. 一页结论", exact: true }).click();
    assert.equal(await page.locator("#report-heading-0").count(), 1);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  } finally {
    await application.close(); await server.close(); await isolated.dispose();
  }
});


function dashboardTestMetric(key, label, value, state = "ok", extra = {}) {
  const percent = key.endsWith("rate") || key.endsWith("ratio") || key.includes("coverage") || key === "accuracy";
  const unit = key.includes("cost") ? "yuan" : key.endsWith("_ms") ? "ms" : key.includes("token") ? "token"
    : key.includes("episodes") ? "episode" : key.includes("shots") ? "shot" : percent ? "percent" : "count";
  return { key, label, value, state, unit, numerator: null, denominator: null, source: "recorded",
    knownCount: null, unknownCount: null, note: `${label}的口径说明`, ...extra };
}

function dashboardTestData(request) {
  return {
    scope: request.scope, range: request.range, projectId: request.projectId ?? null, isExample: false,
    capturedAt: "2026-11-28T12:00:00.000Z", recordingSince: "2026-11-01T00:00:00.000Z",
    state: "partial", reason: "unreadable", message: "一部作品的部分记录无法读取，其余数据仍可查看。",
    coverage: { projectCount: 4, availableProjects: 3, unavailableProjects: 1, invalidRecords: 2,
      gapEvents: 1, simulatedResponses: 0, unknownSourceResponses: null, datedResponses: 106,
      earliestVisibleAt: "2026-11-01T00:00:00.000Z", latestVisibleAt: "2026-11-28T12:00:00.000Z",
      completeHistory: false, note: "只覆盖本地已经保存且能够可靠理解的记录，不代表供应商账单。" },
    dateUnknownCount: 22,
    dateUnknownCost: dashboardTestMetric("estimated_cost", "日期未知记录估算费用", 0.7400, "partial", { source: "legacyCall" }),
    historical: [dashboardTestMetric("responses", "全时间历史累计响应", 128, "ok", { source: "legacyCall" })],
    selectedResponses: [
      dashboardTestMetric("responses", "已记录模型响应", 128),
      dashboardTestMetric("input_tokens", "已记录输入 token", 90123, "partial", { knownCount: 106, unknownCount: 22 }),
      dashboardTestMetric("output_tokens", "已记录输出 token", 12045),
      dashboardTestMetric("estimated_cost", "已记录估算费用", 12.3456, "partial", { note: "旧记录估算，非实扣；不含未知失败费用。" }),
      dashboardTestMetric("response_ms", "已返回响应平均耗时", 2345.67, "ok", { numerator: 246800, denominator: 106 }),
    ],
    recorded: [
      dashboardTestMetric("generation_ms", "已记录完整生成耗时", null, "unrecorded", { note: "历史记录没有完整生成起止。" }),
      dashboardTestMetric("content_retries", "内容重试次数", 3, "partial", { knownCount: 46, unknownCount: null }),
      dashboardTestMetric("first_pass_rate", "修复记录一次通过率", 66.6667, "ok", { numerator: 4, denominator: 6 }),
      dashboardTestMetric("network_retries", "网络重试次数", null, "unrecorded"),
      dashboardTestMetric("author_saves", "已记录作者内容保存", 7, "ok"),
      dashboardTestMetric("author_handles", "已记录处理", 5, "ok"),
      dashboardTestMetric("author_deletes", "已记录删除", 2, "ok"),
      dashboardTestMetric("author_approvals", "已记录审核确认", 8, "ok"),
    ],
    legacy: [dashboardTestMetric("first_pass_rate", "旧摘要的一次通过率", null, "unknown", {
      source: "legacySummary", note: "旧摘要字段含义无法可靠确认，不能按零次计算。" })],
    current: [
      dashboardTestMetric("needs_human", "当前待人工处理镜头", 4, "partial", {
        source: "current", numerator: 4, denominator: 120, note: "当前正式快照；另有一集无法读取。" }),
      dashboardTestMetric("approval_rate", "当前有效审核进度", null, "empty", {
        source: "current", numerator: 0, denominator: 0, note: "分母为零时不计算比例。" }),
      dashboardTestMetric("planned_episodes", "当前计划剧集", null, "unavailable", {
        source: "current", note: "当前索引损坏，不能将缺失值当成零集。" }),
    ],
    groups: [
      { dimension: "node", name: "n5 · 分镜拆解", metrics: [dashboardTestMetric("responses", "响应", 64)] },
      { dimension: "node", name: "n4 · 剧本化", metrics: [dashboardTestMetric("responses", "响应", 42)] },
      { dimension: "model", name: "用于长篇中文剧本理解与结构化分镜生成的模型名称", metrics: [dashboardTestMetric("estimated_cost", "估算费用", 8.7654)] },
    ],
    trend: [
      { date: "2026-11-27", unknownProjectCount: 1,
        responses: dashboardTestMetric("responses", "响应", 18),
        estimatedCost: dashboardTestMetric("estimated_cost", "估算费用", 1.2345) },
      { date: "2026-11-28", unknownProjectCount: 2,
        responses: dashboardTestMetric("responses", "响应", 24),
        estimatedCost: dashboardTestMetric("estimated_cost", "估算费用", 2.3456) },
    ],
    unavailableProjects: [{ projectId: "workshop", reason: "busy", message: "作品正在生成或保存，请稍后刷新" }],
    partialProjects: [{ projectId: "tide", reason: "unreadable", message: "第 3 集产物损坏；历史调用仍可读，当前快照不可用。" }],
    example: { projectId: "example", state: "ok", reason: null, message: "内置示例单独展示，不进入真实作品汇总。",
      current: [dashboardTestMetric("omitted_episodes", "示例未收录剧集", 9, "ok", { source: "example" })] },
  };
}

function dashboardTestEvaluation() {
  return {
    state: "ok", reason: null, message: null, schemaVersion: 1,
    sources: [{ sha256: "abcdef1234567890abcdef1234567890", sizeBytes: 2048 }],
    groups: [{
      identity: { datasetName: "用于验证长中文元信息不会溢出卡片的小说改编冻结评测集", datasetVersion: "v1",
        datasetFingerprint: "dataset-fingerprint-1234567890", node: "n5", rubricVersion: 2,
        rubricFingerprint: "rubric-fingerprint-1234567890", experiment: "拆节点与一次生成对照实验",
        configVersion: "config-v3", repeat: 1, judgeModel: "用于独立评分的长名称评委模型",
        dataDate: "2026-11-26", annotationSource: "ai_assisted" },
      variant: "baseline", judgeNode: "judge", calibrationKind: "label_agreement", sampleCount: 12,
      rubricVersionLabel: "评分卡 v2 · 已冻结", unknownReasons: {},
      limitations: ["AI 助手代标注，非作者本人评分。", "本组仅一次重复且样本量小，只作实验线索。"],
      sourceSha256s: ["abcdef1234567890abcdef1234567890"],
      program: [dashboardTestMetric("shots_in_target", "目标镜数范围", 75, "ok", {
        source: "evaluation", numerator: 9, denominator: 12, unit: "percent" })],
      judge: [dashboardTestMetric("drawable", "可绘制性评委均分", 4.25, "partial", {
        source: "evaluation", knownCount: 10, unknownCount: 2, unit: "score", note: "无效评分已排除，不当作零分。" })],
      exact: [dashboardTestMetric("accuracy", "人工与评委完全一致率", null, "unknown", {
        source: "evaluation", numerator: null, denominator: null, unknownCount: null, note: "尚无可靠的人工配对结果。" })],
      withinOne: [dashboardTestMetric("accuracy", "人工与评委相差不超过 1 分", null, "unknown", {
        source: "evaluation", numerator: null, denominator: null, unknownCount: null, note: "尚无可靠的人工配对结果。" })],
    }],
  };
}

async function installDashboardTestData(page) {
  await page.evaluate(async () => {
    const { dashboard } = await import("/src/dashboard.ts");
    window.__dashboardRequests = [];
    dashboard.getDashboard = async request => {
      window.__dashboardRequests.push(structuredClone(request));
      if (window.__dashboardFailure === "throw") throw new Error("模拟读取失败");
      if (window.__dashboardFailure === "result") return { ok: false, issues: [{ code: "dashboard_unavailable",
        where: "getDashboard", message: "模拟看板读取失败，请稍后重试。" }] };
      return { ok: true, data: window.__dashboardResponse };
    };
    dashboard.getEvaluationDashboard = async () => window.__evaluationFailure
      ? { ok: false, issues: [{ code: "evaluation_unavailable", where: "getEvaluationDashboard", message: "模拟评测数据不可用。" }] }
      : { ok: true, data: window.__evaluationResponse };
  });
}

test("数据看板按冻结合同筛选、分开展示并保留全部状态与限制", { timeout: 45000 }, async () => {
  const { isolated, server, application, page } = await openM4Fixture();
  try {
    await page.evaluate(data => {
      window.__dashboardResponse = data.works;
      window.__evaluationResponse = data.evaluation;
    }, { works: dashboardTestData({ scope: "project", projectId: "harbor", range: "all" }), evaluation: dashboardTestEvaluation() });
    await installDashboardTestData(page);
    await page.getByRole("button", { name: "数据看板", exact: true }).click();
    const works = page.getByRole("region", { name: "作品数据", exact: true });
    const evaluation = page.getByRole("region", { name: "评测数据", exact: true });
    await works.waitFor();
    await works.getByText("12.3456", { exact: false }).waitFor();
    assert.deepEqual(await page.evaluate(() => window.__dashboardRequests[0]), { scope: "project", projectId: "harbor", range: "all" });
    assert.equal(await evaluation.getByText("不是当前作品的质量评分", { exact: false }).count(), 1);
    assert.equal(await works.getByText("评分卡 v2 · 已冻结", { exact: true }).count(), 0);
    assert.equal(await works.getByText("暂无数据", { exact: true }).count(), 1);
    assert.equal(await works.getByText("0%", { exact: true }).count(), 0);
    for (const state of ["正常", "无样本", "未记录", "未知", "部分记录", "不可用"])
      assert.ok(await works.getByText(state, { exact: true }).count() >= 1, `应显示状态：${state}`);
    for (const text of ["22", "0.74", "日期未知", "作品正在生成或保存，请稍后刷新", "第 3 集产物损坏", "未知作品数"])
      assert.ok((await works.innerText()).includes(text), `作品区应保留：${text}`);
    assert.equal(await works.locator(".dashboard-example").count(), 0, "单部作品不显示全部汇总专用示例卡");
    await evaluation.getByText("评分卡 v2 · 已冻结", { exact: true }).waitFor();
    await evaluation.locator("details.evaluation-group").first().locator("summary").click();
    await evaluation.getByText("AI 助手代标注，非作者本人评分。", { exact: true }).waitFor();
    assert.ok((await evaluation.innerText()).includes("排除 2 个样本"));
    assert.ok((await evaluation.innerText()).includes("人工与评委完全一致率"));
    assert.ok((await evaluation.innerText()).includes("人工与评委相差不超过 1 分"));
    assert.equal(await evaluation.getByText("0%", { exact: true }).count(), 0);
    assert.ok((await evaluation.innerText()).includes("rubric-fingerprint-1234567890"));

    await page.getByRole("button", { name: "全部作品", exact: true }).click();
    await page.locator(".dashboard-example").waitFor();
    assert.deepEqual(await page.evaluate(() => window.__dashboardRequests.at(-1)), { scope: "all", range: "all" });
    assert.equal(await page.evaluate(() => Object.hasOwn(window.__dashboardRequests.at(-1), "projectId")), false);
    await page.locator(".dashboard-example").getByText("示例未收录剧集", { exact: true }).waitFor();
    const recent = page.getByRole("button", { name: "近 7 天", exact: true });
    await recent.focus();
    await page.keyboard.press("Enter");
    assert.deepEqual(await page.evaluate(() => window.__dashboardRequests.at(-1)), { scope: "all", range: "last7Days" });
    await page.getByRole("button", { name: "单部作品", exact: true }).click();
    await page.getByLabel("选择作品", { exact: true }).selectOption("tide");
    assert.deepEqual(await page.evaluate(() => window.__dashboardRequests.at(-1)), { scope: "project", projectId: "tide", range: "last7Days" });

    for (const theme of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: theme });
      await page.waitForFunction(value => document.documentElement.dataset.theme === value, theme);
      assert.equal(await page.locator(".dashboard-page").evaluate(element => getComputedStyle(element).color),
        theme === "light" ? "rgb(24, 24, 24)" : "rgb(236, 231, 243)");
    }
    await application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setSize(960, 800));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    assert.equal(await page.locator(".dashboard-page").evaluate(element => element.scrollWidth <= element.clientWidth + 1), true);
    assert.deepEqual(await page.locator(".dashboard-page").evaluate(element => [...element.querySelectorAll("*")]
      .filter(node => node.scrollWidth > node.clientWidth + 1 && getComputedStyle(node).overflowX !== "auto")
      .map(node => `${node.tagName}.${node.className}`)), []);
  } finally {
    await application.close(); await server.close(); await isolated.dispose();
  }
});

test("数据看板可靠空值、日期未知及读取失败均不伪造数字", { timeout: 40000 }, async () => {
  const { isolated, server, application, page } = await openM4Fixture();
  try {
    const empty = dashboardTestData({ scope: "all", range: "last7Days" });
    empty.state = "empty";
    empty.message = "所选时间范围没有样本。";
    empty.selectedResponses = [
      dashboardTestMetric("responses", "已记录模型响应", 0, "empty"),
      dashboardTestMetric("estimated_cost", "已记录估算费用", 0, "empty"),
      dashboardTestMetric("response_ms", "已返回响应平均耗时", null, "empty", { numerator: 0, denominator: 0 }),
    ];
    empty.dateUnknownCount = null;
    empty.dateUnknownCost = dashboardTestMetric("estimated_cost", "日期未知记录估算费用", null, "unknown");
    empty.trend = [];
    empty.example = null;
    await page.evaluate(data => {
      window.__dashboardResponse = data.works;
      window.__evaluationResponse = data.evaluation;
    }, { works: empty, evaluation: dashboardTestEvaluation() });
    await installDashboardTestData(page);
    await page.getByRole("button", { name: "数据看板", exact: true }).click();
    const works = page.getByRole("region", { name: "作品数据", exact: true });
    await works.getByText("所选时间范围没有样本。", { exact: true }).waitFor();
    await page.getByRole("button", { name: "全部作品", exact: true }).click();
    await page.getByRole("button", { name: "近 7 天", exact: true }).click();
    const emptyText = await works.innerText();
    assert.ok(emptyText.includes("暂无数据"));
    assert.ok(emptyText.includes("日期未知"));
    assert.ok(emptyText.includes("数量未知"));
    assert.equal(await works.getByText("0 次", { exact: false }).count(), 1);
    assert.equal(await works.getByText("0%", { exact: true }).count(), 0);
    assert.equal(await works.locator(".dashboard-empty-trend").count(), 2);
    await page.evaluate(() => { window.__dashboardFailure = "result"; window.__evaluationFailure = true; });
    await page.getByRole("button", { name: "刷新数据", exact: true }).click();
    await page.getByRole("heading", { name: "作品数据暂不可用", exact: true }).waitFor();
    await page.getByText("模拟看板读取失败，请稍后重试。", { exact: true }).waitFor();
    await page.getByRole("heading", { name: "评测数据暂不可用", exact: true }).waitFor();
    await page.getByText("模拟评测数据不可用。", { exact: true }).waitFor();
    assert.equal(await page.getByText("12.3456", { exact: false }).count(), 0);
    await page.evaluate(() => { window.__dashboardFailure = "throw"; });
    await page.getByRole("button", { name: "刷新数据", exact: true }).click();
    await page.getByText("暂时无法读取作品数据，请稍后刷新。", { exact: true }).waitFor();
    assert.equal(await page.locator(".dashboard-metric-card").count(), 0);
  } finally {
    await application.close(); await server.close(); await isolated.dispose();
  }
});


test("看板显示小修：集中精度、北京时间、零分母与 66 组键盘折叠", { timeout: 45000 }, async () => {
  const { isolated, server, application, page } = await openM4Fixture();
  try {
    const works = dashboardTestData({ scope: "project", projectId: "harbor", range: "all" });
    works.selectedResponses = [
      dashboardTestMetric("responses", "带千分位响应", 1234567),
      dashboardTestMetric("input_tokens", "带千分位 token", 1234567, "partial", { knownCount: 1234567, unknownCount: 1234 }),
      dashboardTestMetric("estimated_cost", "长小数金额", 0.125542),
      dashboardTestMetric("response_ms", "长小数毫秒", 1234.56, "ok", { numerator: 246800.4, denominator: 1234 }),
    ];
    works.recorded = [
      dashboardTestMetric("first_pass_rate", "长小数百分比", 33.333333333, "ok", { numerator: 1234567, denominator: 12345678 }),
      dashboardTestMetric("content_retry_rate", "整数百分比", 50),
      dashboardTestMetric("fallback_shots", "镜头千分位", 1234),
    ];
    works.current = [
      dashboardTestMetric("planned_episodes", "集数千分位", 1234, "ok"),
      dashboardTestMetric("approval_rate", "未知状态的零分母", null, "unknown", { numerator: 0, denominator: 0 }),
      dashboardTestMetric("needs_human", "其他空值仍是未知", null, "unknown", { numerator: null, denominator: null }),
    ];
    works.coverage.projectCount = 1234;
    const evaluation = dashboardTestEvaluation();
    evaluation.groups[0].judge = [
      dashboardTestMetric("drawable", "两位评分", 4.2, "ok", { unit: "score", numerator: 42.126, denominator: 10 }),
      dashboardTestMetric("playable", "全排除评分", null, "partial", { unit: "score", numerator: 0, denominator: 0, unknownCount: 12 }),
    ];
    const template = evaluation.groups[0];
    evaluation.groups = Array.from({ length: 66 }, (_, index) => {
      const group = structuredClone(template);
      group.identity.experiment = `键盘折叠实验 ${index + 1}`;
      return group;
    });
    await page.evaluate(data => {
      window.__dashboardResponse = data.works;
      window.__evaluationResponse = data.evaluation;
    }, { works, evaluation });
    await installDashboardTestData(page);
    await page.getByRole("button", { name: "数据看板", exact: true }).click();
    const worksRegion = page.getByRole("region", { name: "作品数据", exact: true });
    await worksRegion.getByText("0.1255", { exact: false }).waitFor();
    async function assertMetric(label, expected) {
      const card = worksRegion.locator(".dashboard-metric-card").filter({ hasText: label });
      assert.equal(await card.locator(".dashboard-metric-value").innerText(), expected, label);
      return card;
    }
    await assertMetric("带千分位响应", "1,234,567 次");
    const tokens = await assertMetric("带千分位 token", "1,234,567 token");
    assert.ok((await tokens.innerText()).includes("已知数量：1,234,567"));
    assert.ok((await tokens.innerText()).includes("未知数量：1,234"));
    await assertMetric("长小数金额", "¥ 0.1255");
    const milliseconds = await assertMetric("长小数毫秒", "1,235 毫秒");
    assert.ok((await milliseconds.innerText()).includes("分子 / 分母：246,800 / 1,234"));
    const percent = await assertMetric("长小数百分比", "33.3%");
    assert.ok((await percent.innerText()).includes("分子 / 分母：1,234,567 / 12,345,678"));
    await assertMetric("整数百分比", "50%");
    await assertMetric("镜头千分位", "1,234 镜");
    await assertMetric("集数千分位", "1,234 集");
    await assertMetric("未知状态的零分母", "暂无数据");
    await assertMetric("其他空值仍是未知", "未知");
    assert.equal(await worksRegion.locator(".dashboard-coverage dl dd").first().innerText(), "1,234");
    const coverageText = await worksRegion.locator(".dashboard-coverage-times").innerText();
    assert.equal((coverageText.match(/2026-11-28 20:00/g) ?? []).length, 2);
    assert.equal((coverageText.match(/2026-11-01 08:00/g) ?? []).length, 2);
    assert.equal(await worksRegion.getByText("2026-11-28T12:00:00.000Z", { exact: true }).count(), 0);
    assert.ok(await worksRegion.locator(".dashboard-day time").first().innerText() === "2026-11-27", "趋势日期不重新转换");

    const groups = page.locator("details.evaluation-group");
    assert.equal(await groups.count(), 66);
    assert.equal(await page.locator("details.evaluation-group[open]").count(), 0);
    const first = groups.first();
    assert.equal(await first.locator(".evaluation-identity").isVisible(), false);
    assert.equal(await first.getByText("评分卡 v2 · 已冻结", { exact: true }).isVisible(), true);
    assert.ok((await first.locator("summary").innerText()).includes("样本数 12"));
    assert.ok((await first.locator("summary").innerText()).includes("两位评分 4.20 分"));
    assert.ok((await first.locator("summary").innerText()).includes("全排除评分 暂无数据（有效样本为 0）"));
    const summary = first.locator("summary");
    await summary.focus();
    await page.keyboard.press("Enter");
    assert.equal(await first.getAttribute("open"), "");
    assert.equal(await first.locator(".evaluation-identity").isVisible(), true);
    assert.equal(await first.locator(".evaluation-metric-groups").isVisible(), true);
    assert.equal(await first.locator(".evaluation-limitations").isVisible(), true);
    assert.ok((await first.innerText()).includes("来源 SHA-256"));
    const score = first.locator(".dashboard-metric-card").filter({ hasText: "两位评分" });
    assert.ok((await score.innerText()).includes("分子 / 分母：42.13 / 10"));
    await summary.focus();
    await page.keyboard.press("Space");
    assert.equal(await first.getAttribute("open"), null);
    for (const theme of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: theme });
      await page.waitForFunction(value => document.documentElement.dataset.theme === value, theme);
      assert.equal(await summary.evaluate(element => getComputedStyle(element).color),
        theme === "light" ? "rgb(24, 24, 24)" : "rgb(236, 231, 243)");
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    }
  } finally {
    await application.close(); await server.close(); await isolated.dispose();
  }
});

test("看板显示小修：不可用指标与评委分式", { timeout: 30000 }, async t => {
  const { isolated, server, application, page } = await openM4Fixture();
  try {
    const works = dashboardTestData({ scope: "project", projectId: "harbor", range: "all" });
    works.state = "unavailable";
    works.message = "作品数据损坏或暂时无法读取。";
    works.current = [
      dashboardTestMetric("approval_rate", "当前有效审核进度", null, "unavailable", {
        numerator: 0, denominator: 0, note: "作品索引损坏，暂时无法读取审核进度。" }),
      dashboardTestMetric("first_pass_rate", "修复记录一次通过率", null, "empty", {
        numerator: 0, denominator: 0, note: "没有可供统计的修复样本。" }),
    ];
    const evaluation = dashboardTestEvaluation();
    evaluation.groups[0].judge = [
      dashboardTestMetric("drawable", "情节点准确", 35 / 9, "ok", { unit: "score", numerator: 35, denominator: 9 }),
      dashboardTestMetric("playable", "全排除评分", null, "partial", { unit: "score", numerator: 0, denominator: 0, unknownCount: 12 }),
    ];
    await page.evaluate(data => {
      window.__dashboardResponse = data.works;
      window.__evaluationResponse = data.evaluation;
    }, { works, evaluation });
    await installDashboardTestData(page);
    await page.getByRole("button", { name: "数据看板", exact: true }).click();
    const worksArea = page.getByRole("region", { name: "作品数据", exact: true });
    const current = worksArea.locator(".dashboard-metric-section").filter({
      has: page.getByRole("heading", { name: "当前快照", exact: true }),
    });
    const evaluationGroup = page.locator("details.evaluation-group").first();
    const card = (area, title) => area.getByRole("article").filter({ has: page.getByRole("heading", { name: title, exact: true }) });
    const value = (area, title) => card(area, title).locator(".dashboard-metric-value").innerText();
    async function capture(area, name) {
      const directory = process.env.JINGSHU_M5_DASHBOARD_SCREENSHOTS;
      if (!directory) return;
      await mkdir(directory, { recursive: true });
      for (const [theme, label] of [["light", "浅色"], ["dark", "深色"]]) {
        await page.emulateMedia({ colorScheme: theme });
        await page.waitForFunction(value => document.documentElement.dataset.theme === value, theme);
        await area.evaluate(element => element.scrollIntoView({ block: "center", behavior: "instant" }));
        await page.screenshot({ path: join(directory, `${name}-${label}.png`), animations: "disabled" });
      }
    }
    await t.test("坏作品的不可用状态优先于零分母", async () => {
      await worksArea.getByText(works.message, { exact: true }).waitFor();
      assert.equal(await value(current, "修复记录一次通过率"), "暂无数据");
      assert.equal(await value(current, "当前有效审核进度"), "暂不可用");
      await capture(card(current, "当前有效审核进度"), "坏作品");
    });
    await t.test("评委分式使用整数分子，均分仍为两位小数", async () => {
      await evaluationGroup.locator("summary").click();
      assert.equal(await value(evaluationGroup, "全排除评分"), "暂无数据（有效样本为 0）");
      assert.equal(await value(evaluationGroup, "情节点准确"), "3.89 分");
      const score = card(evaluationGroup, "情节点准确");
      assert.equal(await score.locator(".dashboard-metric-meta").innerText(), "分子 / 分母：35 / 9");
      await capture(score, "评测组展开");
    });
  } finally {
    await application.close(); await server.close(); await isolated.dispose();
  }
});

test("看板第二轮小修：求和指标隐藏分母，比例保留未知分母", { timeout: 30000 }, async () => {
  const { isolated, server, application, page } = await openM4Fixture();
  try {
    const works = dashboardTestData({ scope: "project", projectId: "harbor", range: "all" });
    works.selectedResponses = [
      dashboardTestMetric("responses", "求和响应", 1, "ok", { numerator: 1, denominator: null }),
      dashboardTestMetric("input_tokens", "求和 token", 1234, "partial", {
        numerator: 1234, denominator: null, knownCount: 1000, unknownCount: 234 }),
      dashboardTestMetric("estimated_cost", "求和费用", 0.125542, "ok", { numerator: 0.125542, denominator: null }),
    ];
    works.recorded = [dashboardTestMetric("first_pass_rate", "比例分母未知", 50, "partial", {
      numerator: null, denominator: null })];
    await page.evaluate(data => {
      window.__dashboardResponse = data.works;
      window.__evaluationResponse = data.evaluation;
    }, { works, evaluation: dashboardTestEvaluation() });
    await installDashboardTestData(page);
    await page.getByRole("button", { name: "数据看板", exact: true }).click();
    const worksRegion = page.getByRole("region", { name: "作品数据", exact: true });
    await worksRegion.getByText("求和响应", { exact: true }).waitFor();
    for (const label of ["求和响应", "求和 token", "求和费用"]) {
      const text = await worksRegion.locator(".dashboard-metric-card").filter({ hasText: label }).innerText();
      assert.equal(text.includes("分子 / 分母"), false, `${label}不应显示未知分母`);
      assert.equal(text.includes("/ 未知"), false, `${label}不应出现“/ 未知”`);
    }
    const tokens = await worksRegion.locator(".dashboard-metric-card").filter({ hasText: "求和 token" }).innerText();
    assert.ok(tokens.includes("已知数量：1,000"));
    assert.ok(tokens.includes("未知数量：234"));
    const percent = await worksRegion.locator(".dashboard-metric-card").filter({ hasText: "比例分母未知" }).innerText();
    assert.ok(percent.includes("分母：未知"));
    assert.equal(percent.includes("分子 / 分母"), false);
  } finally {
    await application.close(); await server.close(); await isolated.dispose();
  }
});

test("看板第二轮小修：折叠标题顺序对齐与窄窗口不重叠", { timeout: 30000 }, async () => {
  const { isolated, server, application, page } = await openM4Fixture();
  try {
    await page.evaluate(data => {
      window.__dashboardResponse = data.works;
      window.__evaluationResponse = data.evaluation;
    }, { works: dashboardTestData({ scope: "project", projectId: "harbor", range: "all" }), evaluation: dashboardTestEvaluation() });
    await installDashboardTestData(page);
    await page.getByRole("button", { name: "数据看板", exact: true }).click();
    const summary = page.locator("details.evaluation-group summary").first();
    await summary.waitFor();
    const selectors = ["evaluation-summary-marker", "evaluation-summary-index", "evaluation-summary-name",
      "evaluation-summary-context", "evaluation-rubric", "evaluation-sample-count", "evaluation-summary-judges"];
    const actualOrder = await summary.evaluate((root, names) => [...root.children].map(child =>
      names.find(name => child.classList.contains(name)) ?? child.className), selectors);
    assert.deepEqual(actualOrder, selectors);
    async function boxes() {
      const result = {};
      for (const selector of selectors) {
        const box = await summary.locator(`.${selector}`).boundingBox();
        assert.ok(box, `${selector}应可见`);
        result[selector] = { left: box.x, right: box.x + box.width, top: box.y, bottom: box.y + box.height,
          middle: box.y + box.height / 2 };
      }
      return result;
    }
    const wide = await boxes();
    for (let index = 1; index < 6; index += 1) {
      const previous = wide[selectors[index - 1]];
      const current = wide[selectors[index]];
      assert.ok(previous.right <= current.left + 1, `${selectors[index - 1]}应在${selectors[index]}左侧且不重叠`);
      assert.ok(Math.abs(previous.middle - current.middle) <= 2, `${selectors[index]}应位于第一行`);
    }
    assert.ok(Math.abs(wide["evaluation-summary-name"].left - wide["evaluation-summary-judges"].left) <= 1,
      "评委均分应与实验名左对齐");
    assert.ok(wide["evaluation-summary-judges"].top >= wide["evaluation-summary-name"].bottom,
      "评委均分应独立位于第二行");

    await application.evaluate(({ BrowserWindow }) => {
      const window = BrowserWindow.getAllWindows()[0];
      window.setMinimumSize(720, 800);
      window.setSize(720, 800);
    });
    await page.waitForFunction(() => innerWidth === 720);
    const narrow = await boxes();
    assert.ok(narrow["evaluation-summary-name"].right - narrow["evaluation-summary-name"].left >= 120,
      "窄窗应给实验名保留可读宽度，不能逐字竖排");
    assert.ok(narrow["evaluation-summary-context"].right - narrow["evaluation-summary-context"].left >= 60,
      "窄窗应给变体与节点保留完整词语的换行宽度");
    for (let left = 0; left < selectors.length; left += 1) {
      for (let right = left + 1; right < selectors.length; right += 1) {
        const a = narrow[selectors[left]];
        const b = narrow[selectors[right]];
        assert.ok(a.right <= b.left + 1 || b.right <= a.left + 1 || a.bottom <= b.top + 1 || b.bottom <= a.top + 1,
          `窄窗口中${selectors[left]}与${selectors[right]}不应重叠`);
      }
    }
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  } finally {
    await application.close(); await server.close(); await isolated.dispose();
  }
});
