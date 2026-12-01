// 验收只操作可见控件；手算值来自隔离种子，实读值从页面取得。
import assert from "node:assert/strict";
import { join } from "node:path";

const generated = "生成调用与成本";
const recorded = "修复、网络与作者操作";
const button = (page, name) => page.getByRole("button", { name, exact: true });
const region = (page, name) => page.getByRole("region", { name, exact: true });
const exact = (root, name) => root.getByText(name, { exact: true });

export async function dashboard(page) {
  await button(page, "数据看板").click();
  await region(page, "作品数据").waitFor();
}

async function select(page, id) {
  if (await button(page, "单部作品").getAttribute("aria-pressed") !== "true") {
    await button(page, "单部作品").click();
  }
  await page.getByLabel("选择作品", { exact: true }).selectOption(id);
}

function section(page, title) {
  return page.locator(".dashboard-metric-section").filter({ has: page.getByRole("heading", { name: title, exact: true }) });
}

async function reading(page, title, label, expected, fraction) {
  const card = section(page, title).locator("article").filter({ has: page.getByRole("heading", { name: label, exact: true }) });
  const display = card.locator(".dashboard-metric-value");
  await display.filter({ hasText: expected }).waitFor();
  const actual = await display.innerText();
  assert.equal(actual, expected, label);
  if (fraction) await exact(card, "分子 / 分母：" + fraction).waitFor();
  return { card, text: label + " " + actual + (fraction ? "（" + fraction + "）" : "") };
}

export function screenshots(page, evidence, theme = "") {
  const files = [];
  return {
    files,
    async take(name, location) {
      const file = [name, theme].filter(Boolean).join("-") + ".png";
      await location.evaluate(node => node.scrollIntoView({ block: "start", behavior: "instant" }));
      await page.screenshot({ path: join(evidence, file), animations: "disabled" });
      files.push(file);
    },
  };
}

export async function inspectTheme(page, evidence, seed, theme, record) {
  await button(page, "设置").click();
  await button(page, theme).click();
  await page.waitForFunction(t => document.documentElement.dataset.theme === t, theme === "浅色" ? "light" : "dark");
  await dashboard(page);
  async function step(number, expected, action) {
    const shots = screenshots(page, evidence, theme);
    const actual = await action(shots.take);
    await record(number, expected, actual, shots.files, theme);
  }
  await step(1, "没有调用与观察记录的作品显示未记录", async take => {
    await select(page, seed.emptyId);
    const item = await reading(page, generated, "已记录模型响应", "未记录");
    await take("01-未记录作品", item.card);
    return item.text;
  });

  await step(2, "3 个返回响应，1,200 / 3 毫秒，3,000 输入与 1,500 输出 token，估算 0.018 元", async take => {
    await select(page, seed.newId);
    const rows = [];
    for (const [label, value, ratio] of [
      ["已记录模型响应", "3 次"], ["已记录输入 token", "3,000 token"],
      ["已记录输出 token", "1,500 token"], ["已记录估算费用", "¥ 0.018"],
      ["已返回响应平均耗时", "400 毫秒", "1,200 / 3"],
    ]) rows.push((await reading(page, generated, label, value, ratio)).text);
    await take("02-单部新记录", section(page, generated));
    return rows.join("；");
  });

  await step(3, "北京时间按日分桶，混合单部日期未知 1 次、0.25 元，全部作品 7 个响应，示例单列", async take => {
    const start = region(page, "作品数据").getByText("记录起始", { exact: true }).locator("..").locator("time");
    assert.equal(await start.innerText(), seed.olderDay + " 23:00");
    await take("03-北京时间", region(page, "记录覆盖说明"));
    await button(page, "近 7 天").click();
    await select(page, seed.mixedId);
    const unknown = page.getByRole("complementary", { name: "日期未知记录" });
    await exact(unknown, "1 次响应").waitFor();
    await exact(unknown, "估算费用 ¥ 0.25").waitFor();
    await take("03-混合作品日期未知", unknown);
    await button(page, "全部时间").click();
    await button(page, "全部作品").click();
    const all = await reading(page, generated, "已记录模型响应", "7 次");
    await exact(region(page, "内置示例"), "示例不进入上方真实作品的统计。").waitFor();
    await exact(region(page, "不可用作品"), seed.brokenId).waitFor();
    await take("03-全部作品", section(page, generated));
    await select(page, "example-webnovel");
    const example = exact(region(page, "作品数据"), "当前为只读内置示例");
    await example.waitFor();
    await take("03-单独选择示例", example);
    return seed.olderDay + " 23:00；日期未知 1 次响应、¥ 0.25；全部" + all.text + "；" + await example.innerText();
  });

  await step(4, "有变更的保存、处理、删除、审核确认与失败各 1 次", async take => {
    await select(page, seed.newId);
    const actual = [];
    for (const label of ["已记录作者内容保存", "已记录处理", "已记录删除", "已记录审核确认", "未保存或被拒绝的操作"]) {
      actual.push((await reading(page, recorded, label, "1 次")).text);
    }
    await take("04-作者操作分别计数", section(page, recorded));
    return actual.join("；");
  });

  await step(5, "重试逻辑调用 2/4、首次内容通过 1/2，保底生成 2/3、镜头 3/10；缺终态保持未知", async take => {
    const actual = [];
    for (const [label, value, fraction, name] of [
      ["网络重试发生率", "50%", "2 / 4", "05-网络重试与总耗时"],
      ["逻辑调用平均耗时", "1,000 毫秒", "4,000 / 4"],
      ["修复记录一次通过率", "50%", "1 / 2", "05-内容修复"],
      ["内容重试发生率", "50%", "1 / 2"],
      ["实际保底镜头比例", "30%", "3 / 10", "05-保底镜头"],
      ["发生保底的生成比例", "66.7%", "2 / 3"],
    ]) {
      const item = await reading(page, recorded, label, value, fraction);
      actual.push(item.text);
      if (name) await take(name, item.card);
    }
    await select(page, seed.incompleteId);
    const incomplete = section(page, recorded).locator("article").filter({ has: page.getByRole("heading", { name: "网络重试发生率", exact: true }) });
    await exact(incomplete.locator(".dashboard-state"), "未知").waitFor();
    await take("05-缺少终态", incomplete);
    return actual.join("；") + "；缺终态状态为未知。网络次数依据预制逻辑调用汇总（含最终失败与零请求），无逐请求诊断。";
  });

  await step(6, "批准快照的 66 组默认折叠，可展开查看评分、版本及身份未知说明", async take => {
    const area = region(page, "评测数据");
    await exact(area, "不是当前作品的质量评分").waitFor();
    const groups = area.locator("details.evaluation-group");
    assert.equal(await groups.count(), 66);
    assert.equal(await area.locator("details.evaluation-group[open]").count(), 0);
    const scored = groups.first();
    const summary = scored.locator("summary");
    await exact(summary, "第 1 版").waitFor();
    await exact(summary, "3.89 分").first().waitFor();
    await take("06-评测折叠摘要", area);
    await summary.click();
    const judge = region(scored, "评委维度均分");
    const accuracy = judge.locator("article").filter({ has: page.getByRole("heading", { name: "情节点准确", exact: true }) });
    await exact(accuracy, "3.89 分").waitFor();
    await take("06-展开核对评分", judge);
    const unknownGroup = groups.filter({ has: page.locator("summary").getByText("未知版本", { exact: true }) }).last();
    await unknownGroup.locator("summary").click();
    const unknownScore = region(unknownGroup, "评委维度均分").locator(".dashboard-metric-value").first();
    assert.equal(await unknownScore.innerText(), "未知");
    await take("06-缺版本的未知分数", region(unknownGroup, "评委维度均分"));
    return "66 组折叠；第 1 版“情节点准确”3.89 分；缺版本组评委均分" + await unknownScore.innerText() + "；独立实验说明可见。";
  });
}

export async function inspectReopen(context, evidence, seed, record) {
  const shots = [];
  let page = context.page();
  await select(page, seed.newId);
  await button(page, "刷新数据").click();
  await select(page, seed.newId);
  const first = await reading(page, generated, "已记录模型响应", "3 次");
  let camera = screenshots(page, evidence);
  await camera.take("07-刷新后读回", first.card);
  shots.push(...camera.files);
  await context.reopen();
  page = context.page();
  await dashboard(page);
  await select(page, seed.brokenId);
  const failure = region(page, "作品数据").locator(".dashboard-result-state");
  await exact(failure, "作品数据损坏或暂时无法读取。").waitFor();
  await region(page, "评测数据").locator("details.evaluation-group summary").first().waitFor();
  camera = screenshots(page, evidence);
  await camera.take("07-重开后局部损坏", failure);
  await select(page, seed.newId);
  const healthy = await reading(page, generated, "已记录模型响应", "3 次");
  await camera.take("07-重开后健康作品", healthy.card);
  await record(7, "刷新与完整关闭重开后数据仍可读，损坏作品局部降级",
    "刷新及重新启动后均读到 3 次；损坏作品显示不可读，评测组可浏览，切回健康作品读到 " + healthy.text,
    [...shots, ...camera.files], "深色");
}
