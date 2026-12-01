import { spawnSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const desktop = fileURLToPath(new URL("../", import.meta.url));
const repository = fileURLToPath(new URL("../../", import.meta.url));

if (process.platform !== "darwin" || process.arch !== "arm64") {
  console.error("后端打包仅支持 macOS 苹果芯片，请在对应 Mac 上运行。");
  process.exit(1);
}

const workDirectory = join(desktop, "build/pyinstaller");
const outputDirectory = join(desktop, "build/backend");
mkdirSync(workDirectory, { recursive: true });
const environment = { PYINSTALLER_CONFIG_DIR: join(workDirectory, "cache") };
// 构建钩子只需要系统运行环境，不继承终端中的模型凭据。
for (const name of ["PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE"]) {
  if (process.env[name] !== undefined) environment[name] = process.env[name];
}

// 固定 Mac 虚拟环境和绝对路径；打包时不安装依赖，不受调用目录与空格影响。
const result = spawnSync(join(repository, ".venv/bin/python"), [
  "-I", "-m", "PyInstaller", "--noconfirm", "--clean",
  "--workpath", workDirectory,
  "--distpath", outputDirectory,
  join(desktop, "packaging/backend.spec"),
], {
  cwd: repository,
  env: environment,
  stdio: "inherit",
});

if (result.error || result.status !== 0) {
  console.error("后端打包失败，请先按 README 准备 Mac 开发环境并检查上方构建输出。");
  process.exit(result.status ?? 1);
}
console.log(`后端打包完成：${join(outputDirectory, "jingshu-server")}`);
