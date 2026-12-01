import assert from "node:assert/strict";
import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";
import { mkdtemp, readFile, readdir, rm, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { createSecretStore } from "../dist-electron/secrets.js";

function fakeEncryption() {
  // 测试只在内存中生成加密材料，不触碰系统钥匙串。
  const key = randomBytes(32);
  return {
    available: true,
    checks: 0,
    decryptions: 0,
    async isAsyncEncryptionAvailable() { this.checks++; return this.available; },
    async encryptStringAsync(value) {
      const iv = randomBytes(12);
      const cipher = createCipheriv("aes-256-gcm", key, iv);
      const body = Buffer.concat([cipher.update(value, "utf8"), cipher.final()]);
      return Buffer.concat([iv, cipher.getAuthTag(), body]);
    },
    async decryptStringAsync(bytes) {
      this.decryptions++;
      const cipher = createDecipheriv("aes-256-gcm", key, bytes.subarray(0, 12));
      cipher.setAuthTag(bytes.subarray(12, 28));
      return { result: Buffer.concat([cipher.update(bytes.subarray(28)), cipher.final()]).toString("utf8"), shouldReEncrypt: false };
    },
  };
}

async function fixture(t) {
  const root = await mkdtemp(join(tmpdir(), "jingshu-secrets-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  const directory = join(root, "secrets");
  const encryption = fakeEncryption();
  return { directory, encryption, store: createSecretStore(directory, encryption) };
}

test("保存只落密文和末四位，权限收紧，状态查询不访问加密能力", async t => {
  const { directory, encryption, store } = await fixture(t);
  assert.deepEqual(await store.getSecretStatus("deepseek"), { configured: false, lastFour: "" });
  assert.deepEqual(await store.loadForBackend(), {});
  assert.equal(encryption.checks, 0);
  const value = "仅测试用的虚构密钥-AB12";
  assert.deepEqual(await store.saveSecret("deepseek", value), { configured: true, lastFour: "AB12" });
  const content = await readFile(join(directory, "deepseek.json"), "utf8");
  assert.ok(!content.includes(value));
  assert.deepEqual(Object.keys(JSON.parse(content)).sort(), ["ciphertext", "lastFour"]);
  assert.equal((await stat(directory)).mode & 0o777, 0o700);
  assert.equal((await stat(join(directory, "deepseek.json"))).mode & 0o777, 0o600);
  const checks = encryption.checks;
  assert.deepEqual(await store.getSecretStatus("deepseek"), { configured: true, lastFour: "AB12" });
  assert.equal(encryption.checks, checks);
  assert.equal(encryption.decryptions, 0);
});

test("保存先去除首尾空白，中间空白保留且末四位来自清理后的密钥", async t => {
  const { store } = await fixture(t);
  const status = await store.saveSecret("deepseek", " \n虚构 密钥\t中间空白-AB12\n ");
  assert.deepEqual(status, { configured: true, lastFour: "AB12" });
  assert.deepEqual(await store.getSecretStatus("deepseek"), { configured: true, lastFour: "AB12" });
  assert.deepEqual(await store.loadForBackend(), { DEEPSEEK_API_KEY: "虚构 密钥\t中间空白-AB12" });
});

test("覆盖与重新打开后仅后端可读取明文，移除互不影响且可重复", async t => {
  const { directory, encryption, store } = await fixture(t);
  await store.saveSecret("deepseek", "虚构旧值-AB12");
  await store.saveSecret("deepseek", "虚构新值-CD34");
  await store.saveSecret("qwen", "虚构千问值-EF56");
  const reopened = createSecretStore(directory, encryption);
  assert.deepEqual(await reopened.getSecretStatus("deepseek"), { configured: true, lastFour: "CD34" });
  assert.equal(encryption.decryptions, 0);
  assert.deepEqual(await reopened.loadForBackend(), { DEEPSEEK_API_KEY: "虚构新值-CD34", DASHSCOPE_API_KEY: "虚构千问值-EF56" });
  assert.deepEqual(await reopened.removeSecret("deepseek"), { configured: false, lastFour: "" });
  await reopened.removeSecret("deepseek");
  assert.deepEqual(await reopened.loadForBackend(), { DASHSCOPE_API_KEY: "虚构千问值-EF56" });
  assert.deepEqual(await readdir(directory), ["qwen.json"]);
});

test("加密不可用拒绝保存和解密，旧值不变，底层失败不泄露内容", async t => {
  const { directory, encryption, store } = await fixture(t);
  await store.saveSecret("deepseek", "虚构旧值-AB12");
  const path = join(directory, "deepseek.json");
  const old = await readFile(path, "utf8");
  encryption.available = false;
  await assert.rejects(store.saveSecret("deepseek", "虚构新值-CD34"), /加密.*不可用/);
  await assert.rejects(store.loadForBackend(), /加密.*不可用/);
  encryption.available = true;
  encryption.encryptStringAsync = async () => { throw new Error("不应泄露的虚构新值-CD34"); };
  await assert.rejects(store.saveSecret("deepseek", "虚构新值-CD34"), error => {
    assert.match(error.message, /加密.*失败/);
    assert.ok(!error.message.includes("CD34"));
    return true;
  });
  assert.equal(await readFile(path, "utf8"), old);
  assert.deepEqual(await readdir(directory), ["deepseek.json"]);
});

for (const stage of ["writeFile", "rename"]) {
  test(`${stage} 失败保留旧值并清理临时文件`, async t => {
    const { directory, encryption, store } = await fixture(t);
    await store.saveSecret("deepseek", "虚构旧值-AB12");
    const old = await readFile(join(directory, "deepseek.json"), "utf8");
    const failing = createSecretStore(directory, encryption, {
      [stage]: async (...args) => {
        if (stage === "writeFile") await writeFile(args[0], "未写完的密文", args[2]);
        throw new Error("不应泄露的文件路径与虚构新值-CD34");
      },
    });
    await assert.rejects(failing.saveSecret("deepseek", "虚构新值-CD34"), error => {
      assert.match(error.message, /保存.*失败/);
      assert.ok(!error.message.includes("CD34"));
      return true;
    });
    assert.equal(await readFile(join(directory, "deepseek.json"), "utf8"), old);
    assert.deepEqual(await readdir(directory), ["deepseek.json"]);
    assert.deepEqual(await store.loadForBackend(), { DEEPSEEK_API_KEY: "虚构旧值-AB12" });
  });
}

test("坏密文和坏格式提示重新设置，不覆盖原文件", async t => {
  const { directory, store } = await fixture(t);
  await store.saveSecret("deepseek", "虚构旧值-AB12");
  const path = join(directory, "deepseek.json");
  for (const damaged of ["不是 JSON", JSON.stringify({ ciphertext: "%%%", lastFour: "AB12" }), JSON.stringify({ ciphertext: Buffer.from("损坏密文").toString("base64"), lastFour: "AB12" })]) {
    await writeFile(path, damaged);
    await assert.rejects(store.loadForBackend(), /重新设置/);
    assert.equal(await readFile(path, "utf8"), damaged);
  }
});

test("服务商和密钥校验在触碰文件与加密前拒绝非法输入", async t => {
  const { directory, encryption, store } = await fixture(t);
  for (const provider of ["../deepseek", "DEEPSEEK_API_KEY", "toString", null, {}]) {
    await assert.rejects(store.saveSecret(provider, "虚构输入-AB12"), /服务商/);
    await assert.rejects(store.getSecretStatus(provider), /服务商/);
    await assert.rejects(store.removeSecret(provider), /服务商/);
  }
  for (const value of ["", "      ", "AB12", "虚构\0AB12", "a".repeat(4097), null, {}]) {
    await assert.rejects(store.saveSecret("deepseek", value), /密钥/);
  }
  assert.equal(encryption.checks, 0);
  await assert.rejects(stat(directory), { code: "ENOENT" });
});

test("连续异步保存和移除按调用顺序完成，失败不堵塞后续保存", async t => {
  const { directory, encryption, store } = await fixture(t);
  const original = encryption.encryptStringAsync;
  let finish;
  encryption.encryptStringAsync = async value => {
    if (value === "虚构首值-AB12") await new Promise(resolve => { finish = resolve; });
    if (value === "虚构失败-CD34") throw new Error("模拟失败");
    return original.call(encryption, value);
  };
  const first = store.saveSecret("deepseek", "虚构首值-AB12");
  const removed = store.removeSecret("deepseek");
  const failed = assert.rejects(store.saveSecret("deepseek", "虚构失败-CD34"), /失败/);
  const last = store.saveSecret("deepseek", "虚构末值-EF56");
  await new Promise(resolve => setImmediate(resolve));
  finish();
  await Promise.all([first, removed, failed, last]);
  assert.deepEqual(await store.loadForBackend(), { DEEPSEEK_API_KEY: "虚构末值-EF56" });
  assert.deepEqual(await readdir(directory), ["deepseek.json"]);
});
