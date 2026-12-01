import assert from "node:assert/strict";
import * as fs from "node:fs";
import { mkdtemp, realpath, mkdir, readFile, readdir, writeFile, symlink, rename, rm, link } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
const files = await import("../dist-electron/export-file.js").catch(() => ({}));
const registry = await import("../dist-electron/export-registry.js").catch(() => ({}));
async function setup(t) {
  const root = await realpath(await mkdtemp(join(tmpdir(), "jingshu-export-")));
  t.after(() => rm(root, { recursive: true, force: true }));
  const protectedRoot = join(root, "作品"); await mkdir(protectedRoot);
  return { root, protectedRoot, target: join(root, "分镜.xlsx"), signal: new AbortController().signal };
}
test("保存到同目录临时文件后原子替换，失败及取消保留旧文件并清理", async t => {
  assert.equal(typeof files.inspectExportTarget, "function");
  const f = await setup(t); await writeFile(f.target, "原文件");
  const selected = files.inspectExportTarget(f.target, "xlsx", [f.protectedRoot]);
  await assert.rejects(files.writeExportFile(selected, Buffer.from("新文件"), f.signal,
    { open: fs.promises.open, renameSync() { throw new Error("秘密路径"); } }));
  assert.equal(await readFile(f.target, "utf8"), "原文件");
  assert.deepEqual((await readdir(f.root)).sort(), ["作品", "分镜.xlsx"]);
  const cancelled = new AbortController(); cancelled.abort();
  await assert.rejects(files.writeExportFile(selected, Buffer.from("新文件"), cancelled.signal));
  await files.writeExportFile(selected, Buffer.from("新文件"), f.signal);
  assert.equal(await readFile(f.target, "utf8"), "新文件");
  assert.equal(fs.statSync(f.target).mode & 0o777, 0o600);
});
test("等待磁盘刷盘时主线程仍处理取消，迟到写入清理临时文件且不覆盖旧结果", async t => {
  const f = await setup(t); await writeFile(f.target, "原文件");
  const target = files.inspectExportTarget(f.target, "xlsx", [f.protectedRoot]);
  const controller = new AbortController();
  let release, markStarted;
  const waiting = new Promise(resolve => { release = resolve; });
  const started = new Promise(resolve => { markStarted = resolve; });
  const pending = files.writeExportFile(target, Buffer.from("新文件"), controller.signal, {
    ...fs,
    open: async (...args) => {
      const handle = await fs.promises.open(...args);
      return { writeFile: bytes => handle.writeFile(bytes), close: () => handle.close(),
        sync: async () => { markStarted(); await waiting; return handle.sync(); } };
    },
  });
  assert.equal(typeof pending?.then, "function", "写入必须异步等待磁盘");
  try {
    await started;
    await new Promise(resolve => setImmediate(() => { controller.abort(); resolve(); }));
    assert.equal(await readFile(f.target, "utf8"), "原文件");
  } finally { release(); }
  await assert.rejects(pending, /取消/);
  assert.deepEqual((await readdir(f.root)).sort(), ["作品", "分镜.xlsx"]);
});
test("保护根、任意层符号链接、错误后缀和硬链接均拒绝", async t => {
  assert.equal(typeof files.inspectExportTarget, "function");
  const f = await setup(t); await writeFile(f.target, "原文件");
  await symlink(f.root, join(f.root, "链接"));
  await symlink(f.target, join(f.root, "文件链接.xlsx"));
  await link(f.target, join(f.root, "硬链接.xlsx"));
  for (const path of [join(f.protectedRoot, "结果.xlsx"), join(f.root, "链接/结果.xlsx"), join(f.root, "文件链接.xlsx"),
    join(f.root, "硬链接.xlsx"), join(f.root, "分镜.csv")]) assert.throws(() => files.inspectExportTarget(path, "xlsx", [f.protectedRoot]));
  assert.equal(await readFile(f.target, "utf8"), "原文件");
});
test("大小写或 Unicode 拼写别名不能绕过实际保护目录", async t => {
  const f = await setup(t);
  const protectedRoot = join(f.root, "Application Support"); await mkdir(protectedRoot);
  const alias = join(f.root, "application support");
  if (!fs.existsSync(alias)) { t.skip("当前卷区分大小写，不存在同目录拼写别名"); return; }
  assert.equal(fs.statSync(alias).ino, fs.statSync(protectedRoot).ino);
  assert.throws(() => files.inspectExportTarget(join(alias, "结果.xlsx"), "xlsx", [protectedRoot]));
  const unicode = join(f.root, "caf\u00e9"); await mkdir(unicode);
  const decomposed = join(f.root, "cafe\u0301");
  if (fs.existsSync(decomposed)) {
    assert.equal(fs.statSync(unicode).ino, fs.statSync(decomposed).ino);
    assert.throws(() => files.inspectExportTarget(join(decomposed, "结果.xlsx"), "xlsx", [unicode]));
  }
});
test("等待期间父目录、目标文件被换或新增时拒绝覆盖，尺寸超限不落盘", async t => {
  assert.equal(typeof files.inspectExportTarget, "function");
  const f = await setup(t);
  let selected = files.inspectExportTarget(f.target, "xlsx", [f.protectedRoot]);
  await writeFile(f.target, "后来出现的文件");
  await assert.rejects(files.writeExportFile(selected, Buffer.from("结果"), f.signal));
  assert.equal(await readFile(f.target, "utf8"), "后来出现的文件");
  selected = files.inspectExportTarget(f.target, "xlsx", [f.protectedRoot]);
  await assert.rejects(files.writeExportFile(selected, Buffer.alloc(16 * 1024 * 1024 + 1), f.signal));
  const parent = join(f.root, "待替换"); await mkdir(parent);
  selected = files.inspectExportTarget(join(parent, "结果.xlsx"), "xlsx", [f.protectedRoot]);
  await rename(parent, parent + "旧"); await symlink(f.protectedRoot, parent);
  await assert.rejects(files.writeExportFile(selected, Buffer.from("结果"), f.signal));
  assert.deepEqual(await readdir(f.protectedRoot), []);
});
test("导出标识限定会话和窗口，允许重复定位，替换或链接使标识失效", async t => {
  assert.equal(typeof registry.ExportRegistry, "function");
  const f = await setup(t); await writeFile(f.target, "内容");
  const r = new registry.ExportRegistry(); const owner = {};
  const id = r.register(owner, f.target); assert.match(id, /^[0-9a-f-]{36}$/);
  assert.equal(r.resolve(owner, id), f.target); assert.equal(r.resolve(owner, id), f.target);
  assert.throws(() => r.resolve({}, id)); assert.throws(() => new registry.ExportRegistry().resolve(owner, id));
  await rename(f.target, f.target + "旧"); await writeFile(f.target, "替代");
  assert.throws(() => r.resolve(owner, id));
  const next = r.register(owner, f.target); r.clear(owner); assert.throws(() => r.resolve(owner, next));
  const moved = r.register(owner, f.target); await rm(f.target); await symlink(f.target + "旧", f.target);
  assert.throws(() => r.resolve(owner, moved));
});
test("导出后调整权限或原地编辑仍可定位，覆盖前检查仍拒绝内容变化", async t => {
  const f = await setup(t); await writeFile(f.target, "内容");
  const r = new registry.ExportRegistry(), owner = {};
  const id = r.register(owner, f.target);
  const before = files.inspectExportTarget(f.target, "xlsx", [f.protectedRoot]);
  fs.chmodSync(f.target, 0o640);
  assert.equal(r.resolve(owner, id), f.target);
  fs.appendFileSync(f.target, "，追加编辑");
  assert.equal(r.resolve(owner, id), f.target);
  await assert.rejects(files.writeExportFile(before, Buffer.from("覆盖"), f.signal));
});
test("保存位置仅返回人可读标签，不泄露家目录绝对路径", () => {
  assert.equal(typeof registry.saveLocationLabel, "function");
  const locations = { home: "/Users/测试", desktop: "/Users/测试/Desktop", downloads: "/Users/测试/Downloads" };
  for (const [path, expected] of [["/Users/测试/Desktop/结果.pdf", "桌面"], ["/Users/测试/Downloads/结果.pdf", "下载"],
    ["/Users/测试/Documents/结果.pdf", "~/Documents"], ["/Users/测试/结果.pdf", "~"], ["/Volumes/交付/结果.pdf", "文件夹「交付」"]]) {
    assert.equal(registry.saveLocationLabel(path, locations), expected);
  }
});
