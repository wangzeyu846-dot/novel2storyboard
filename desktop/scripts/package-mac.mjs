import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const desktop = fileURLToPath(new URL("..", import.meta.url));
if (process.platform !== "darwin" || process.arch !== "arm64") {
  throw new Error("镜书当前仅支持在 macOS 苹果芯片上打包");
}

// 构建不需要凭据；不要把终端中的模型密钥或签名配置传给打包工具。
const env = Object.fromEntries(["PATH", "HOME", "TMPDIR", "LANG", "LC_ALL"]
  .flatMap(name => process.env[name] === undefined ? [] : [[name, process.env[name]]]));
env.ELECTRON_BUILDER_CACHE = join(desktop, ".builder-cache");
env.CSC_IDENTITY_AUTO_DISCOVERY = "false";
const result = spawnSync(process.execPath, [
  join(desktop, "node_modules/electron-builder/out/cli/cli.js"),
  "--mac", "--arm64", "--publish", "never",
], { cwd: desktop, env, stdio: "inherit" });
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
