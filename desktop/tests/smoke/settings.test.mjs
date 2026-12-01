import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "node:test";
import { _electron as electron } from "playwright";
import { isolatedEnvironment } from "./isolated-environment.mjs";
import { backendAddress, assertPortClosed } from "./backend-helpers.mjs";

test("设置行添加、更换、取消与失败保留输入，密钥重启保留且可移除", { timeout: 35000 }, async () => {
  const isolated = await isolatedEnvironment();
  let application;
  async function openSettings() {
    application = await electron.launch({ args: isolated.args, env: isolated.env, timeout: 10000 });
    assert.equal(await application.evaluate(({ app }) => app.getPath("userData")), isolated.directory);
    const window = await application.firstWindow();
    window.setDefaultTimeout(4000);
    await window.getByText("本地服务已连接", { exact: false }).waitFor();
    await window.getByRole("button", { name: "设置", exact: true }).click();
    return window;
  }
  try {
    let window = await openSettings();
    let card = window.getByRole("region", { name: "DeepSeek", exact: true });
    const rowHeight = await card.evaluate(element => element.getBoundingClientRect().height);
    await card.getByRole("button", { name: "添加", exact: true }).click();
    let input = window.getByLabel("DeepSeek 密钥", { exact: true });
    assert.equal(await input.getAttribute("type"), "password");
    const fictional = "fictional-smoke-deepseek-7391";
    await input.fill(fictional);
    await card.getByRole("button", { name: "保存", exact: true }).click();
    await card.getByText("尾号 7391", { exact: true }).waitFor();
    await input.waitFor({ state: "hidden" });
    await card.getByRole("status").waitFor();
    assert.equal(await card.evaluate(element => element.getBoundingClientRect().height), rowHeight);
    await card.getByRole("status").waitFor({ state: "hidden" });
    assert.equal(await card.evaluate(element => element.getBoundingClientRect().height), rowHeight);
    assert.deepEqual(await window.evaluate(() => window.jingshu.getSecretStatus("deepseek")), { configured: true, lastFour: "7391" });
    assert.ok(!(await readFile(join(isolated.directory, "secrets/deepseek.json"), "utf8")).includes(fictional));
    await card.getByRole("button", { name: "更换", exact: true }).click();
    assert.equal(await input.inputValue(), "");
    await input.fill("取消的虚构值-1234");
    await card.getByRole("button", { name: "取消", exact: true }).click();
    await application.close();
    window = await openSettings();
    card = window.getByRole("region", { name: "DeepSeek", exact: true });
    await card.getByText("尾号 7391", { exact: true }).waitFor();
    await card.getByRole("button", { name: "更换", exact: true }).click();
    input = window.getByLabel("DeepSeek 密钥", { exact: true });
    assert.equal(await input.inputValue(), "");
    // 加密失败来自真实保存链路，检查页面保留输入且磁盘旧值不被覆盖。
    await application.evaluate(({ safeStorage }) => {
      globalThis.restoreEncryption = safeStorage.encryptStringAsync;
      safeStorage.encryptStringAsync = async () => { throw new Error("模拟系统加密失败"); };
    });
    await input.fill("fictional-replacement-8264");
    await card.getByRole("button", { name: "保存", exact: true }).click();
    await card.getByRole("alert").waitFor();
    assert.equal(await input.inputValue(), "fictional-replacement-8264");
    assert.deepEqual(await window.evaluate(() => window.jingshu.getSecretStatus("deepseek")), { configured: true, lastFour: "7391" });
    await application.evaluate(({ safeStorage }) => { safeStorage.encryptStringAsync = globalThis.restoreEncryption; });
    await card.getByRole("button", { name: "保存", exact: true }).click();
    await card.getByText("尾号 8264", { exact: true }).waitFor();
    await input.waitFor({ state: "hidden" });
    await card.getByRole("button", { name: "更换", exact: true }).click();
    assert.equal(await input.inputValue(), "");
    await card.getByRole("button", { name: "取消", exact: true }).click();
    await card.getByRole("button", { name: "移除", exact: true }).click();
    let confirmation = card.getByRole("group", { name: "移除 DeepSeek 密钥", exact: true });
    await confirmation.waitFor();
    assert.deepEqual(await window.evaluate(() => window.jingshu.getSecretStatus("deepseek")), { configured: true, lastFour: "8264" });
    await confirmation.getByRole("button", { name: "取消", exact: true }).click();
    await card.getByText("尾号 8264", { exact: true }).waitFor();
    await card.getByRole("button", { name: "移除", exact: true }).click();
    confirmation = card.getByRole("group", { name: "移除 DeepSeek 密钥", exact: true });
    await confirmation.getByRole("button", { name: "确认移除", exact: true }).click();
    await card.getByText("未设置", { exact: true }).waitFor();
    await card.getByRole("status").waitFor();
    const removedHeight = await card.evaluate(element => element.getBoundingClientRect().height);
    await card.getByRole("status").waitFor({ state: "hidden" });
    assert.equal(await card.evaluate(element => element.getBoundingClientRect().height), removedHeight);
    assert.deepEqual(await window.evaluate(() => window.jingshu.getSecretStatus("deepseek")), { configured: false, lastFour: "" });
    const backend = await backendAddress(application.process().pid);
    process.kill(backend.pid, "SIGTERM");
    await window.getByText("本地服务已停止，请重新打开应用", { exact: true }).waitFor();
    await assertPortClosed(backend.port);
  } finally {
    await application?.close();
    await isolated.dispose();
  }
});
