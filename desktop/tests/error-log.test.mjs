import assert from "node:assert/strict";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { createErrorLog } from "../dist-electron/error-log.js";

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), "jingshu-error-log-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const dir = join(root, "logs");
  return { root, dir, path: join(dir, "backend-error.log"), log: createErrorLog(root) };
}

test("错误流只接收约定诊断，跨块、跨行和最后半行均不会留下敏感片段", t => {
  const { log, path } = fixture(t);
  const stream = log.forProcess("虚构-启动令牌", {
    DEEPSEEK_API_KEY: "虚构-旧值甲\n仍属旧值甲", DASHSCOPE_API_KEY: "虚构-旧值乙",
  });
  log.setLatest({ DEEPSEEK_API_KEY: "虚构-新值甲", DASHSCOPE_API_KEY: "虚构-新值乙" });
  const source = Buffer.from("未知供应商异常，虚构-启动令牌\n虚构-旧值甲\n仍属旧值甲\n"
    + "虚构-旧值乙\n虚构-新值甲\n虚构-新值乙\n小说原文\nAuthorization: Bearer x\n"
    + "JINGSHU_DIAG model_failed\r\n无法启动本地服务，请重新打开应用。\n被截断的原始回复");
  for (const byte of source) stream.write(Buffer.from([byte]));
  stream.end();
  const saved = readFileSync(path, "utf8");
  assert.match(saved, /model_failed/);
  assert.match(saved, /backend_start_failed/);
  assert.match(saved, /stderr_discarded/);
  assert.doesNotMatch(saved, /仍属|虚构|旧值|新值|小说|Authorization|原始回复|供应商异常/);
});

test("实际密钥与最新读取密钥即使碰巧等于合法诊断也不会复制到文件", t => {
  const { log, path } = fixture(t);
  const stream = log.forProcess("model_failed", { DEEPSEEK_API_KEY: "runtime_failed" });
  log.setLatest({ DASHSCOPE_API_KEY: "backend_exited", DEEPSEEK_API_KEY: "虚构前缀\njob_failed" });
  for (const code of ["model_failed", "runtime_failed", "backend_exited", "job_failed"])
    stream.write(Buffer.from("JINGSHU_DIAG " + code + "\n"));
  log.record("backend_exited");
  stream.write(Buffer.from("无法启动本地服务，请重新打开应用。\n"));
  stream.end();
  const saved = readFileSync(path, "utf8");
  assert.doesNotMatch(saved, /runtime_failed|model_failed|backend_exited|job_failed/);
  assert.match(saved, /backend_start_failed/);
});

test("无换行超长输入丢弃整行，下一行仍能记录", t => {
  const { log, path } = fixture(t);
  const stream = log.forProcess("虚构值", {});
  const chunk = Buffer.alloc(1024 * 1024, 120);
  for (let index = 0; index < 8; index++) stream.write(chunk);
  stream.write(Buffer.from("JINGSHU_DIAG model_failed\nJINGSHU_DIAG job_failed\n"));
  stream.end();
  const saved = readFileSync(path, "utf8");
  assert.match(saved, /stderr_oversize/);
  assert.match(saved, /job_failed/);
  assert.doesNotMatch(saved, /xxxx|model_failed/);
  assert.ok(Buffer.byteLength(saved) < 512);
});

test("文件按字节超出 1 MiB 前轮换，只保留一个受保护的备份", t => {
  const { log, dir, path } = fixture(t);
  mkdirSync(dir);
  const full = "字".repeat(349525);
  writeFileSync(path, full);
  chmodSync(path, 0o644);
  log.record("backend_exited");
  assert.equal(readFileSync(path + ".1", "utf8"), full);
  assert.match(readFileSync(path, "utf8"), /backend_exited/);
  writeFileSync(path, "续".repeat(349525));
  log.record("backend_start_failed");
  assert.equal(readFileSync(path + ".1", "utf8"), "续".repeat(349525));
  assert.deepEqual(readdirSync(dir).sort(), ["backend-error.log", "backend-error.log.1"]);
  for (const file of [path, path + ".1"]) {
    assert.equal(statSync(file).mode & 0o777, 0o600);
    assert.ok(statSync(file).size <= 1024 * 1024);
  }
});

test("无法写日志或日志指向外部文件时，继续消费错误流且不写入目标", t => {
  const { log, root, dir, path } = fixture(t);
  writeFileSync(dir, "占位");
  const stream = log.forProcess("虚构令牌", {});
  assert.doesNotThrow(() => stream.write(Buffer.from("JINGSHU_DIAG model_failed\n")));
  rmSync(dir);
  mkdirSync(dir);
  const external = join(root, "外部文件");
  writeFileSync(external, "原内容");
  symlinkSync(external, path);
  stream.write(Buffer.from("JINGSHU_DIAG job_failed\n"));
  stream.end();
  assert.equal(readFileSync(external, "utf8"), "原内容");
  assert.equal(existsSync(path + ".1"), false);
});

test("正好 1 MiB 仍写当前文件，下一条才轮换", t => {
  const { log, path } = fixture(t);
  log.record("backend_exited");
  const lineBytes = statSync(path).size;
  writeFileSync(path, Buffer.alloc(1024 * 1024 - lineBytes, 120));
  log.record("backend_exited");
  assert.equal(statSync(path).size, 1024 * 1024);
  assert.equal(existsSync(path + ".1"), false);
  log.record("backend_exited");
  assert.equal(statSync(path + ".1").size, 1024 * 1024);
  assert.equal(statSync(path).size, lineBytes);
});

test("已有日志超过上限时丢弃损坏内容，避免把超大文件保留为备份", t => {
  const { log, dir, path } = fixture(t);
  mkdirSync(dir);
  writeFileSync(path, Buffer.alloc(1024 * 1024 + 1, 120));
  log.record("backend_exited");
  assert.match(readFileSync(path, "utf8"), /backend_exited/);
  assert.equal(existsSync(path + ".1"), false);
});
