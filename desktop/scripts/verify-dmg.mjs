import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtemp, mkdir, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const desktop = fileURLToPath(new URL("..", import.meta.url));
const version = JSON.parse(await readFile(join(desktop, "package.json"), "utf8")).version;
const temporary = await mkdtemp(join(tmpdir(), "镜书 DMG 验证-"));
const mount = join(temporary, "磁盘映像");
const application = join(temporary, "应用 副本/镜书.app");
const env = Object.fromEntries(["PATH", "HOME", "TMPDIR", "LANG", "LC_ALL"]
  .flatMap(name => process.env[name] === undefined ? [] : [[name, process.env[name]]]));
let mounted = false;
function run(command, args, extra = {}) {
  const result = spawnSync(command, args, { cwd: desktop, env, stdio: "inherit", timeout: 120000, ...extra });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`验收命令失败：${command}（退出码 ${result.status}）`);
}
try {
  await mkdir(mount);
  run("/usr/bin/hdiutil", ["attach", "-readonly", "-nobrowse", "-mountpoint", mount,
    join(desktop, `release/novel2storyboard-${version}-arm64.dmg`)]);
  mounted = true;
  await mkdir(join(temporary, "应用 副本"));
  run("/usr/bin/ditto", [join(mount, "镜书.app"), application]);
  run("/usr/bin/hdiutil", ["detach", mount]);
  mounted = false;
  // 从 DMG 复制的程序须与最新构建一致；不会修改包内入口或安装到用户应用程序目录。
  for (const name of ["app.asar", "backend/jingshu-server", "reports/dashboard-summary.json"]) {
    const checksum = async path => createHash("sha256").update(await readFile(path)).digest("hex");
    assert.equal(await checksum(join(application, "Contents/Resources", name)),
      await checksum(join(desktop, "release/mac-arm64/镜书.app/Contents/Resources", name)));
  }
  run(process.execPath, ["--test", "--test-concurrency=1",
    "tests/packaging/backend.test.mjs", "tests/packaging/contents.test.mjs", "tests/packaging/app.test.mjs",
    "tests/packaging/dashboard-package.test.mjs"], {
    env: { ...env, JINGSHU_PACKAGED_APP: application,
      JINGSHU_PACKAGED_BACKEND: join(application, "Contents/Resources/backend/jingshu-server") },
  });
} finally {
  if (mounted) run("/usr/bin/hdiutil", ["detach", mount]);
  await rm(temporary, { recursive: true, force: true });
}
