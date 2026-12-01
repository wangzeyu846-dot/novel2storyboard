// 仅由测试的 -r 加载；生产入口不导入，不提供模拟加密开关。
if (process.versions.electron && process.type === "browser") {
  const { app, safeStorage } = require("electron");
  const { createCipheriv, createDecipheriv, randomBytes } = require("node:crypto");
  const { isAbsolute } = require("node:path");
  const { writeFileSync } = require("node:fs");
  const { join } = require("node:path");
  const directory = process.env.JINGSHU_TEST_USER_DATA;
  if (!directory || !isAbsolute(directory)) throw new Error("冒烟测试必须指定隔离的应用目录");
  app.setPath("userData", directory);
  app.setPath("sessionData", directory);
  app.commandLine.appendSwitch("use-mock-keychain");
  app.commandLine.appendSwitch("disable-background-networking");
  // 固定测试密钥只用于虚构值，使重开应用的用例可解密；绝不触碰系统钥匙串。
  const key = Buffer.alloc(32, 7);
  safeStorage.isAsyncEncryptionAvailable = async () => true;
  safeStorage.encryptStringAsync = async value => {
    const iv = randomBytes(12);
    const cipher = createCipheriv("aes-256-gcm", key, iv);
    const encrypted = Buffer.concat([cipher.update(value, "utf8"), cipher.final()]);
    return Buffer.concat([iv, cipher.getAuthTag(), encrypted]);
  };
  safeStorage.decryptStringAsync = async value => {
    const decipher = createDecipheriv("aes-256-gcm", key, value.subarray(0, 12));
    decipher.setAuthTag(value.subarray(12, 28));
    return { result: Buffer.concat([decipher.update(value.subarray(28)), decipher.final()]).toString("utf8"), shouldReEncrypt: false };
  };
  for (const name of ["isEncryptionAvailable", "encryptString", "decryptString", "setUsePlainTextEncryption"]) {
    safeStorage[name] = () => { throw new Error("冒烟测试禁止访问真实钥匙串或明文回退"); };
  }
  writeFileSync(join(directory, "isolation.json"), JSON.stringify({ directory: app.getPath("userData"), mockEncryption: true }));
}
