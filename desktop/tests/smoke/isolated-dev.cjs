// NODE_OPTIONS 早于 Electron 内置模块初始化；在开发脚本创建 Electron 时改用 -r。
// 测试只注入隔离配置，不替换真正的开发脚本、子进程或后端。
const childProcess = require("node:child_process");
const { syncBuiltinESMExports } = require("node:module");
const { join } = require("node:path");
const spawn = childProcess.spawn;
childProcess.spawn = function (file, args, options) {
  if (String(file).endsWith("/MacOS/Electron")) {
    const env = { ...(options?.env ?? process.env) };
    delete env.NODE_OPTIONS;
    return spawn(file, ["-r", join(__dirname, "isolated-app.cjs"), ...args], { ...options, env });
  }
  return spawn(file, args, options);
};
syncBuiltinESMExports();
