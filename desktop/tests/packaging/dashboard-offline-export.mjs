// 原样包代验的第八步。页面内只使用可见控件，存储位置由原生面板选择。
import assert from "node:assert/strict";
import { mkdir, readdir } from "node:fs/promises";
import { join } from "node:path";
import { runPython } from "../smoke/m4-fixtures.mjs";

export async function checkOfflineExport(page, { evidence, seed }) {
  const output = join(evidence, "导出文件");
  await mkdir(output);
  const button = name => page.getByRole("button", { name, exact: true });
  const screenshot = name => page.screenshot({ path: join(evidence, name + ".png") });
  await page.context().setOffline(true);
  try {
    assert.equal(await page.evaluate(() => navigator.onLine), false);
    await button("数据看板").click();
    await button("刷新数据").click();
    await page.getByRole("region", { name: "评测数据", exact: true }).locator("details.evaluation-group summary").first().waitFor();
    await button("评测报告").click();
    await page.getByRole("heading", { name: "本报告目录", exact: true }).waitFor();
    const limits = page.getByRole("button", { name: /11\. 局限与适用范围/ });
    await limits.click();
    const heading = page.locator(".report-article").getByRole("heading", { name: /局限与适用范围/ });
    await heading.scrollIntoViewIfNeeded();
    const reportHeading = await heading.innerText();
    await screenshot("08-离线阅读评测报告");
    assert.equal(await page.locator(".report-article").getByRole("link").count(), 0);

    await button("书架").click();
    await page.locator(".work-row").filter({ hasText: "M4 免费联调夹具" }).getByRole("button", { name: "打开作品" }).click();
    await button("导出分镜").click();
    const dialog = page.getByRole("dialog");
    await dialog.locator("label").getByText("JSON 原样", { exact: true }).click();
    const selection = "已选 1 集 · 共 9 镜";
    await dialog.getByText(selection, { exact: true }).waitFor();
    await screenshot("08-离线导出范围");
    console.log("在系统存储面板中选择目录：" + output);
    await dialog.getByRole("button", { name: "导出 JSON 原样", exact: true }).click();
    await dialog.getByRole("heading", { name: "分镜已导出", exact: true }).waitFor({ timeout: 300000 });
    await screenshot("08-离线导出完成");
    const files = await readdir(output);
    assert.equal(files.length, 1);
    assert.match(files[0], /\.zip$/i);
    const zip = runPython("m4_check_export.py", ["json", join(output, files[0]), seed.project,
      JSON.stringify({ ids: ["E01"], unconfirmed: false, example: false })]);
    assert.equal(zip.shotCount, 9);
    return { actual: `渲染器离线时点击刷新看板、展开报告“${reportHeading}”，从书架打开作品，系统存储面板保存 E01，独立核对 ZIP 中 ${zip.shotCount} 镜及原件字节。`,
      offline: "渲染器模拟断网，保留本机 IPC 和随包后端", reportHeading,
      selection, exported: zip, screenshots: ["08-离线阅读评测报告.png", "08-离线导出范围.png", "08-离线导出完成.png"] };
  } finally { await page.context().setOffline(false); }
}
