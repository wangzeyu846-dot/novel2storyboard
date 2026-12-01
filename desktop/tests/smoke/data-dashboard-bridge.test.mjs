import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "node:test";
import { openDashboardIntegration as open } from "./data-dashboard-fixtures.mjs";
import { data, inspectSaved, preview, save } from "./m4-helpers.mjs";
import { selectDestination } from "./m4-fixtures.mjs";

const timeout = 15000;
const exampleId = "example-webnovel";

const button = (page, name) => page.getByRole("button", { name, exact: true });
const works = page => page.getByRole("region", { name: "作品数据", exact: true });
const evaluations = page => page.getByRole("region", { name: "评测数据", exact: true });

function card(page, section, label) {
  const heading = name => page.getByRole("heading", { name, exact: true });
  return page.locator(".dashboard-metric-section").filter({ has: heading(section) })
    .locator("article").filter({ has: heading(label) });
}

async function ready(page) {
  await works(page).locator(".dashboard-works-result").waitFor({ timeout });
}

async function selectProject(page, projectId) {
  if (await button(page, "单部作品").getAttribute("aria-pressed") !== "true") {
    await button(page, "单部作品").click();
  }
  await page.getByLabel("选择作品", { exact: true }).selectOption(projectId);
  await ready(page);
}

async function snapshot(context, name, position) {
  await mkdir(context.evidence, { recursive: true });
  await position.evaluate(node => node.scrollIntoView({ block: "start" }));
  await context.page.screenshot({ path: join(context.evidence, name + ".png"), animations: "disabled" });
}

async function expandEvaluationGroup(group) {
  assert.equal(await group.getAttribute("open"), null, "评测组默认折叠");
  await group.locator(":scope > summary").click();
  const judge = group.getByRole("region", { name: "评委维度均分", exact: true });
  await judge.waitFor({ timeout });
  return judge;
}

const fetchWorks = (page, request) => page.evaluate(query => window.jingshu.getDashboard(query), request).then(data);
const fetchEvaluation = page => page.evaluate(() => window.jingshu.getEvaluationDashboard()).then(data);
const projectQuery = (projectId, range = "all") => ({ scope: "project", projectId, range });
const allQuery = (range = "all") => ({ scope: "all", range });

function metric(section, key) {
  const found = section.find(item => item.key === key);
  assert.ok(found, `缺少指标 ${key}`);
  return found;
}

function value(section, key, expected) {
  const item = metric(section, key);
  if (typeof expected === "number") {
    assert.ok(typeof item.value === "number" && Math.abs(item.value - expected) < 0.00000001,
      `${key} 应为 ${expected}，实际为 ${item.value}`);
  } else assert.equal(item.value, expected, key);
  return item;
}

function ratio(section, key, numerator, denominator, expected) {
  const item = value(section, key, expected);
  assert.equal(item.numerator, numerator, key);
  assert.equal(item.denominator, denominator, key);
}

async function unchanged(context, label, results) {
  const after = await context.fingerprint();
  assert.deepEqual(after, context.before, "读取前后作品、索引、调用、观察事件、示例和评测资源都须逐字节一致");
  assert.equal(context.modelRequests.length, 0, "联调不应向本机模型陷阱发出请求");
  await mkdir(context.evidence, { recursive: true });
  await writeFile(join(context.evidence, label + ".json"),
    JSON.stringify({ ...results, before: context.before, after, modelRequests: context.modelRequests.length }, null, 2));
}

function checkNew(report, recent) {
  const response = report.selectedResponses;
  const recorded = report.recorded;
  value(response, "responses", 3);
  value(response, "input_tokens", 3000);
  value(response, "output_tokens", 1500);
  value(response, "estimated_cost", 0.018);
  ratio(response, "response_ms", 1200, 3, 400);
  ratio(recorded, "logical_ms", 4000, 4, 1000);
  value(recorded, "network_retries", 2);
  ratio(recorded, "network_retry_rate", 2, 4, 50);
  value(recorded, "content_retries", 1);
  ratio(recorded, "content_retry_rate", 1, 2, 50);
  ratio(recorded, "first_pass_rate", 1, 2, 50);
  value(recorded, "fallback_shots", 3);
  ratio(recorded, "fallback_shot_rate", 3, 10, 30);
  ratio(recorded, "fallback_generation_rate", 2, 3, 200 / 3);
  for (const key of ["author_saves", "author_handles", "author_approvals", "author_rejected"]) value(recorded, key, 1);
  const deleted = metric(recorded, "author_deletes");
  if (recent) assert.ok(deleted.value === null || deleted.value === 0, "八天前的删除不得进入近七天");
  else assert.equal(deleted.value, 1);
  assert.equal(report.dateUnknownCount, 0);
}

function checkHistory(old, mixed, recent, empty, incomplete, broken) {
  assert.equal(old.dateUnknownCount, 2);
  value(old.selectedResponses, "responses", 2);
  value(old.selectedResponses, "input_tokens", 100);
  assert.equal(value(old.selectedResponses, "output_tokens", 20).state, "partial");
  value(old.selectedResponses, "estimated_cost", 1);
  ratio(old.selectedResponses, "response_ms", 2000, 2, 1000);
  assert.equal(metric(old.recorded, "network_retry_rate").state, "unrecorded");
  value(mixed.selectedResponses, "responses", 2);
  value(mixed.selectedResponses, "input_tokens", 1160);
  value(mixed.selectedResponses, "output_tokens", 580);
  value(mixed.selectedResponses, "estimated_cost", 0.256);
  ratio(mixed.selectedResponses, "response_ms", 950, 2, 475);
  for (const [key, count] of [["responses", 1], ["input_tokens", 1000], ["output_tokens", 500],
    ["estimated_cost", 0.006], ["response_ms", 200]]) {
    assert.equal(value(recent.selectedResponses, key, count).state, "partial");
  }
  assert.equal(recent.dateUnknownCount, 1);
  assert.equal(recent.dateUnknownCost.value, 0.25);
  assert.equal(metric(empty.selectedResponses, "responses").state, "unrecorded");
  value(empty.selectedResponses, "responses", null);
  for (const key of ["network_retry_rate", "author_saves"]) {
    const item = value(incomplete.recorded, key, null);
    assert.equal(item.state, "unknown");
    assert.equal(item.unknownCount, 1);
  }
  value(incomplete.recorded, "author_unknown", 1);
  assert.equal(broken.state, "unavailable");
  assert.equal(broken.reason, "unreadable");
}

function checkAll(report, count, amount, today, previousDay, brokenId) {
  assert.equal(report.scope, "all");
  assert.equal(report.coverage.projectCount, 7);
  assert.equal(report.coverage.availableProjects, 6);
  assert.equal(report.unavailableProjects.find(item => item.projectId === brokenId)?.reason, "unreadable");
  assert.equal(value(report.selectedResponses, "responses", count).state, "partial");
  assert.equal(value(report.selectedResponses, "estimated_cost", amount).unknownCount, null);
  assert.equal(report.dateUnknownCount, null, "损坏作品的未知总数不能只用其余作品冒充完整");
  assert.equal(report.dateUnknownCost.value, 1.25);
  assert.equal(report.example.projectId, exampleId);
  assert.equal(report.trend.length, 7);
  const current = report.trend.find(item => item.date === today);
  assert.equal(current.responses.value, 3);
  assert.equal(current.responses.state, "partial");
  assert.ok(current.unknownProjectCount > 0);
  assert.equal(report.trend.find(item => item.date === previousDay).responses.value, 1);
}

async function checkM4(context) {
  const { page, seed } = context;
  await button(page, "评测报告").click();
  await page.getByRole("heading", { name: "本报告目录", exact: true }).waitFor({ timeout });
  const report = data(await page.evaluate(() => window.jingshu.getEvaluationReport()));
  const source = await readFile(join(context.roots.evaluation, "report.md"));
  assert.equal(report.sourceSha256, createHash("sha256").update(source).digest("hex"));
  assert.ok(report.notices.includes("引用文件未随应用收录"));
  assert.ok(report.blocks.length > 0);
  const prepared = await preview(context, "json", false, ["E01"], seed.projectId);
  assert.equal(prepared.canExport, true);
  assert.deepEqual(prepared.selection.episodeIds, ["E01"]);
  const zip = join(context.output, "看板后原样导出.zip");
  await selectDestination(context, zip);
  const saved = data(await save(context, prepared, seed.projectId));
  assert.equal(saved.status, "saved");
  assert.equal(saved.episodeCount, 1);
  const facts = await inspectSaved(context, "json", zip, seed.project,
    { ids: ["E01"], unconfirmed: false, example: false });
  await copyFile(zip, join(context.evidence, "看板后原样导出.zip"));
  return { reportSha256: report.sourceSha256, exported: facts };
}

async function captureBoundaryStates(context, theme) {
  const { page, seed } = context;
  await selectProject(page, seed.newId);
  const response = card(page, "生成调用与成本", "已记录模型响应");
  await response.getByText("3 次", { exact: true }).waitFor({ timeout });
  await snapshot(context, `有数据-${theme}`, response);

  const empty = card(page, "当前快照", "当前待人工处理镜头占比");
  await empty.getByText("无样本", { exact: true }).waitFor({ timeout });
  await empty.getByText("暂无数据", { exact: true }).waitFor({ timeout });
  const metricRow = value((await fetchWorks(page, projectQuery(seed.newId))).current,
    "needs_human_rate", null);
  assert.equal(metricRow.state, "empty");
  assert.equal(metricRow.denominator, 0);
  await snapshot(context, `无样本-${theme}`, empty);

  await selectProject(page, seed.incompleteId);
  const network = card(page, "修复、网络与作者操作", "网络重试发生率");
  await network.locator(".dashboard-state").getByText("未知", { exact: true }).waitFor({ timeout });
  await snapshot(context, `缺终态未知-${theme}`, network);

  await button(page, "刷新数据").click();
  await selectProject(page, seed.brokenId);
  const failure = works(page).locator(".dashboard-result-state");
  await failure.getByText("不可用", { exact: true }).waitFor({ timeout });
  await failure.getByText("作品数据损坏或暂时无法读取。", { exact: true }).waitFor({ timeout });
  await snapshot(context, `坏作品刷新重选-${theme}`, failure);
}

test("真实 Python 与生产看板核对新旧、分母、独立评测和 M4 回归，读取零写入", { timeout: 90000 }, async () => {
  const context = await open();
  try {
    const { page, seed } = context;
    await context.goToDashboard();
    await selectProject(page, seed.newId);
    const response = card(page, "生成调用与成本", "已记录模型响应");
    await response.getByText("3 次", { exact: true }).waitFor({ timeout });
    await card(page, "修复、网络与作者操作", "网络重试发生率").getByText("分子 / 分母：2 / 4").waitFor({ timeout });
    const newAll = await fetchWorks(page, projectQuery(seed.newId));
    checkNew(newAll, false);
    const quietDay = newAll.trend.at(-3);
    assert.equal(quietDay.unknownProjectCount, 0);
    assert.equal(quietDay.responses.value, 0);
    assert.equal(quietDay.estimatedCost.value, 0);
    const row = page.getByRole("region", { name: "近七日 · 模型响应" })
      .locator(".dashboard-day").filter({ hasText: quietDay.date });
    await row.getByText("0 次", { exact: true }).waitFor({ timeout });
    await row.getByText("未知作品数 0", { exact: true }).waitFor({ timeout });
    await snapshot(context, "06-已覆盖空日-零响应", row);

    await button(page, "近 7 天").click();
    await selectProject(page, seed.mixedId);
    await page.getByRole("complementary", { name: "日期未知记录" }).getByText("1 次响应", { exact: true }).waitFor({ timeout });
    await response.getByText("1 次", { exact: true }).waitFor({ timeout });
    await response.getByText("部分记录", { exact: true }).waitFor({ timeout });
    await snapshot(context, "02-近七天与日期未知", page.getByRole("complementary", { name: "日期未知记录" }));
    checkNew(await fetchWorks(page, projectQuery(seed.newId, "last7Days")), true);

    await button(page, "全部时间").click();
    await selectProject(page, seed.emptyId);
    await response.getByText("未记录", { exact: true }).first().waitFor({ timeout });
    await snapshot(context, "03-作品从未记录", response);

    await captureBoundaryStates(context, "浅色");

    await button(page, "全部作品").click();
    await page.getByText("真实作品汇总，不含内置示例", { exact: true }).waitFor({ timeout });
    const example = page.getByRole("region", { name: "内置示例" });
    await example.getByText("示例不进入上方真实作品的统计。", { exact: true }).waitFor({ timeout });
    await page.getByRole("region", { name: "不可用作品" }).getByText(seed.brokenId, { exact: true }).waitFor({ timeout });
    const modelTrend = page.getByRole("region", { name: "近七日 · 模型响应" });
    await modelTrend.getByText(seed.today, { exact: true }).waitFor({ timeout });
    await context.setTheme("dark");
    await button(page, "全部作品").click();
    await example.getByText("示例不进入上方真实作品的统计。", { exact: true }).waitFor({ timeout });
    await snapshot(context, "04-全部作品与示例-深色", example);
    await captureBoundaryStates(context, "深色");

    await selectProject(page, exampleId);
    await page.getByText("当前为只读内置示例", { exact: true }).waitFor({ timeout });
    const standalone = await fetchWorks(page, projectQuery(exampleId));
    assert.equal(standalone.isExample, true);
    value(standalone.historical, "responses", null);

    const reads = {};
    for (const key of ["oldId", "mixedId", "emptyId", "incompleteId", "brokenId"]) {
      reads[key] = await fetchWorks(page, projectQuery(seed[key]));
    }
    const mixedRecent = await fetchWorks(page, projectQuery(seed.mixedId, "last7Days"));
    checkHistory(reads.oldId, reads.mixedId, mixedRecent, reads.emptyId, reads.incompleteId, reads.brokenId);
    const every = await fetchWorks(page, allQuery());
    const recent = await fetchWorks(page, allQuery("last7Days"));
    checkAll(every, 7, 1.274, seed.today, seed.previousDay, seed.brokenId);
    checkAll(recent, 4, 0.024, seed.today, seed.previousDay, seed.brokenId);

    await evaluations(page).getByText("不是当前作品的质量评分", { exact: true }).waitFor({ timeout });
    await evaluations(page).getByText("未知版本", { exact: true }).first().waitFor({ timeout });
    const evaluation = await fetchEvaluation(page);
    assert.equal(evaluation.schemaVersion, 1);
    assert.equal(evaluation.groups.length, 3);
    const group = name => evaluation.groups.find(item => item.identity.datasetName === name);
    const scored = group("联调有效评分");
    assert.equal(scored.identity.rubricVersion, 2);
    ratio(scored.judge, "basis_honesty", 11, 3, 11 / 3);
    assert.equal(metric(scored.judge, "basis_honesty").unknownCount, 0);
    const unknown = group("联调缺评分卡");
    assert.equal(unknown.identity.rubricVersion, null);
    assert.equal(unknown.rubricVersionLabel, "未知版本");
    const missingScore = value(unknown.judge, "basis_honesty", null);
    assert.equal(missingScore.state, "unknown");
    assert.equal(missingScore.denominator, null);
    const excluded = value(group("联调全部排除").judge, "basis_honesty", null);
    assert.equal(excluded.state, "partial");
    assert.equal(excluded.numerator, 0);
    assert.equal(excluded.denominator, 0);
    assert.equal(excluded.unknownCount, 2);
    assert.match(excluded.note, /有效样本为 0/);
    const groups = evaluations(page).locator("details.evaluation-group");
    assert.equal(await groups.count(), evaluation.groups.length);
    assert.equal(await evaluations(page).locator("details.evaluation-group[open]").count(), 0);
    const scoredGroup = groups.nth(evaluation.groups.indexOf(scored));
    await scoredGroup.locator("summary").getByText("依据标注诚实 3.67 分", { exact: true }).waitFor({ timeout });
    await snapshot(context, "评测区-折叠-深色", evaluations(page));
    const judge = await expandEvaluationGroup(scoredGroup);
    await judge.getByText("3.67 分", { exact: true }).waitFor({ timeout });
    await snapshot(context, "评测区-展开-深色", scoredGroup);

    const m4 = await checkM4(context);
    await button(page, "数据看板").click();
    await selectProject(page, seed.newId);
    await response.getByText("3 次", { exact: true }).waitFor({ timeout });
    await button(page, "刷新数据").click();
    await response.getByText("3 次", { exact: true }).waitFor({ timeout });
    await unchanged(context, "真实桥接数值与只读指纹", {
      newAll, mixedRecent, every, recent, standalone, reads,
      evaluation: { groupCount: evaluation.groups.length, scored, unknownRubric: unknown.rubricVersionLabel, excluded }, m4,
    });
  } finally { await context.close(); }
});

for (const [variant, label] of [["missingEvaluation", "缺失"], ["badEvaluation", "损坏"]]) {
  test(`评测资源${label}仅使真实评测区不可用，作品和旧报告仍能读取`, { timeout: 60000 }, async () => {
    const context = await open({ variant });
    try {
      const { page, seed } = context;
      await context.goToDashboard();
      await selectProject(page, seed.newId);
      await card(page, "生成调用与成本", "已记录模型响应").getByText("3 次", { exact: true }).waitFor({ timeout });
      await evaluations(page).getByRole("heading", { name: "评测数据暂不可用", exact: true }).waitFor({ timeout });
      const evaluation = await fetchEvaluation(page);
      assert.equal(evaluation.state, "unavailable");
      assert.equal(evaluation.reason, "evaluation_unavailable");
      assert.deepEqual(evaluation.groups, []);
      await snapshot(context, `评测资源${label}-局部降级`, evaluations(page));
      const report = data(await page.evaluate(() => window.jingshu.getEvaluationReport()));
      assert.ok(report.blocks.length > 0);
      await unchanged(context, "局部降级与只读指纹", { evaluation, oldReportSha256: report.sourceSha256 });
    } finally { await context.close(); }
  });
}

test("旧 preload 缺看板能力时，生产页面明确不可用且不翻出开发夹具", { timeout: 60000 }, async () => {
  const context = await open({ variant: "legacy" });
  try {
    const { page } = context;
    assert.deepEqual(await page.evaluate(() => [typeof window.jingshu.getDashboard, typeof window.jingshu.getEvaluationDashboard]),
      ["undefined", "undefined"]);
    await context.goToDashboard();
    await works(page).getByRole("heading", { name: "作品数据暂不可用", exact: true }).waitFor({ timeout });
    await evaluations(page).getByRole("heading", { name: "评测数据暂不可用", exact: true }).waitFor({ timeout });
    assert.equal(await page.locator(".dashboard-metric-card").count(), 0);
    assert.equal(await page.locator(".evaluation-group").count(), 0);
    await snapshot(context, "旧桥接缺看板能力", works(page));
    const report = data(await page.evaluate(() => window.jingshu.getEvaluationReport()));
    assert.ok(report.blocks.length > 0);
    await unchanged(context, "旧桥接与只读指纹", { reportSha256: report.sourceSha256 });
  } finally { await context.close(); }
});

test("生产页面将真实接口值格式化为约定的读数和北京时间", { timeout: 60000 }, async () => {
  const context = await open();
  try {
    const { page, seed } = context;
    await context.goToDashboard();
    await selectProject(page, seed.newId);
    await card(page, "生成调用与成本", "已记录模型响应").getByText("3 次", { exact: true }).waitFor({ timeout });
    const report = await fetchWorks(page, projectQuery(seed.newId));
    const comparisons = [];

    async function compare(label, raw, locator, expected) {
      const actual = (await locator.innerText()).trim();
      // 数字与单位之间允许排版空格，日期与说明则直接核对。
      const compact = text => text.replace(/\s+(?=(?:分|毫秒|token|%|次)$)|(?<=¥)\s+/g, "");
      comparisons.push({ label, raw, actual, expected, ok: compact(actual) === compact(expected) });
    }

    async function compareCard(section, items, key, expected) {
      const item = metric(items, key);
      const display = card(page, section, item.label).locator(".dashboard-metric-value");
      await compare(item.label, item.value, display, expected);
    }

    await compareCard("生成调用与成本", report.selectedResponses, "input_tokens", "3,000 token");
    await compareCard("生成调用与成本", report.selectedResponses, "estimated_cost", "¥0.018");
    await compareCard("修复、网络与作者操作", report.recorded, "network_retry_rate", "50%");
    await compareCard("修复、网络与作者操作", report.recorded, "fallback_generation_rate", "66.7%");
    const elapsed = metric(report.recorded, "generation_ms");
    const elapsedDisplay = card(page, "修复、网络与作者操作", elapsed.label).locator(".dashboard-metric-value");
    const elapsedText = (await elapsedDisplay.innerText()).trim();
    comparisons.push({ label: elapsed.label, raw: elapsed.value, actual: elapsedText,
      expected: "3667 毫秒", ok: /^(?:3667|3,667)\s*毫秒$/.test(elapsedText) });

    const noShots = metric(report.current, "needs_human_rate");
    assert.equal(noShots.denominator, 0);
    await compareCard("当前快照", report.current, noShots.key, "暂无数据");
    const beijing = new Intl.DateTimeFormat("sv-SE", {
      timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    });
    await compare("记录起始", report.recordingSince,
      works(page).getByText("记录起始", { exact: true }).locator("..").locator("time"),
      beijing.format(new Date(report.recordingSince)));

    const evaluation = await fetchEvaluation(page);
    async function compareJudge(matches, expected) {
      const index = evaluation.groups.findIndex(group => group.judge.some(matches));
      assert.ok(index >= 0, "评测种子须包含该评分场景");
      const item = evaluation.groups[index].judge.find(matches);
      const group = evaluations(page).locator(".evaluation-group").nth(index);
      const judge = await expandEvaluationGroup(group);
      const score = judge.locator("article").filter({ has: page.getByRole("heading", { name: item.label, exact: true }) });
      await compare(item.label, item.value, score.locator(".dashboard-metric-value"), expected);
    }
    await compareJudge(m => m.numerator === 11 && m.denominator === 3, "3.67 分");
    await compareJudge(m => m.denominator === 0 && m.state === "partial", "暂无数据（有效样本为 0）");

    await writeFile(join(context.evidence, "页面显示逐项核对.json"), JSON.stringify(comparisons, null, 2));
    const failures = comparisons.filter(item => !item.ok);
    assert.deepEqual(failures, [], "界面格式与冻结口径的逐项差异见 " + context.evidence);
  } finally { await context.close(); }
});
