import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import { test } from "node:test";
import { createBackend, backendCommand } from "../dist-electron/backend.js";

function fixture({ probe = async () => true, graceful = true, timeout = 200, credentials, credentialsTimeoutMs, appDataDir, defaultConfigPath, exampleDir, evalReportPath, errorLog } = {}) {
  const child = new EventEmitter();
  Object.assign(child, { pid: 321, stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough() });
  const calls = [];
  const signals = [];
  let launches = 0;
  if (graceful) child.stdin.on("finish", () => queueMicrotask(() => child.emit("exit", 0, null)));
  const backend = createBackend({
    command: { file: "/项目/.venv/bin/python", args: ["-m", "novel2storyboard.server", "--watch-stdin"], cwd: "/项目" },
    environment: { PATH: "/bin", HOME: "/用户", LANG: "zh_CN.UTF-8", OTEL_EXPORTER_OTLP_ENDPOINT: "不应继承", JINGSHU_SERVER_TOKEN: "旧令牌", DEEPSEEK_API_KEY: "虚构密钥", PYTHONPATH: "不应继承", JINGSHU_APP_DATA_DIR: "/不可信目录", JINGSHU_DEFAULT_CONFIG: "/不可信配置", JINGSHU_EXAMPLE_DIR: "/不可信示例", JINGSHU_EVAL_REPORT_PATH: "/不可信报告" },
    startupTimeoutMs: timeout,
    stopTimeoutMs: 10,
    credentials,
    credentialsTimeoutMs,
    appDataDir,
    defaultConfigPath,
    exampleDir,
    evalReportPath,
    errorLog,
  }, {
    launch: (command, env) => { launches++; calls.push({ command, env }); return child; },
    probe,
    signal: (pid, signal) => { signals.push([pid, signal]); if (signal === "SIGKILL") child.emit("exit", null, signal); },
  });
  return { backend, child, calls, signals, launches: () => launches,
    ready: () => child.stdout.write('{"event":"ready","port":23456}\n') };
}

test("白名单隔离环境，每次生成新令牌，健康检查完成后才连接", async () => {
  let finishProbe;
  let received;
  const f = fixture({ probe: (port, token) => { received = { port, token }; return new Promise(resolve => { finishProbe = resolve; }); } });
  const started = f.backend.start();
  f.ready();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(f.backend.getStatus().state, "starting");
  const env = f.calls[0].env;
  assert.deepEqual(Object.keys(env).sort(), ["HOME", "JINGSHU_SERVER_TOKEN", "LANG", "PATH", "PYTHONIOENCODING", "PYTHONUNBUFFERED"].sort());
  assert.match(env.JINGSHU_SERVER_TOKEN, /^[a-f0-9]{64}$/);
  assert.deepEqual(received, { port: 23456, token: env.JINGSHU_SERVER_TOKEN });
  assert.ok(!JSON.stringify(f.calls[0].command).includes(env.JINGSHU_SERVER_TOKEN));
  finishProbe(true);
  await started;
  assert.deepEqual(f.backend.getStatus(), { state: "connected", message: "本地服务已连接" });
  const other = fixture();
  const second = other.backend.start(); other.ready(); await second;
  assert.notEqual(other.calls[0].env.JINGSHU_SERVER_TOKEN, env.JINGSHU_SERVER_TOKEN);
  await Promise.all([f.backend.stop(), other.backend.stop()]);
});

test("能力句柄仅在健康就绪后可用，停止与异常退出使旧能力失效", async () => {
  for (const mode of ["停止", "异常"]) {
    const f = fixture();
    assert.equal(f.backend.getConnection(), undefined);
    const started = f.backend.start(); f.ready(); await started;
    const connection = f.backend.getConnection();
    assert.equal(f.backend.getConnection(), connection);
    assert.equal(connection.port, 23456);
    assert.equal(connection.token, f.calls[0].env.JINGSHU_SERVER_TOKEN);
    assert.equal(connection.signal.aborted, false);
    if (mode === "停止") await f.backend.stop(); else f.child.emit("exit", 1, null);
    assert.equal(connection.signal.aborted, true);
    assert.equal(f.backend.getConnection(), undefined);
    await f.backend.stop();
  }
});

test("应用目录、公开配置与随包示例只来自主进程显式选项", async () => {
  const f = fixture({ appDataDir: "/隔离作品", defaultConfigPath: "/项目/n2s.example.toml", exampleDir: "/应用/examples/webnovel" });
  const started = f.backend.start(); f.ready(); await started;
  assert.equal(f.calls[0].env.JINGSHU_APP_DATA_DIR, "/隔离作品");
  assert.equal(f.calls[0].env.JINGSHU_DEFAULT_CONFIG, "/项目/n2s.example.toml");
  assert.equal(f.calls[0].env.JINGSHU_EXAMPLE_DIR, "/应用/examples/webnovel");
  await f.backend.stop();
});

test("每个后端将标准错误交给绑定本次令牌及启动密钥的脱敏器", async () => {
  const events = [];
  let protection;
  const credentials = { DASHSCOPE_API_KEY: "fictional-launch-qwen" };
  const f = fixture({ credentials: async () => credentials, errorLog: {
    forProcess: (token, keys) => {
      protection = { token, keys };
      return { write: bytes => events.push(bytes.toString()), end: () => events.push("结束") };
    }, record: () => {},
  } });
  const started = f.backend.start();
  await new Promise(done => setImmediate(done));
  f.ready();
  await started;
  try {
    f.child.stderr.end("模拟子进程错误");
    await new Promise(done => setImmediate(done));
    assert.deepEqual(protection, { token: f.calls[0].env.JINGSHU_SERVER_TOKEN, keys: credentials });
    assert.deepEqual(events, ["模拟子进程错误", "结束"]);
  } finally { await f.backend.stop(); }
});

test("仅启动时读取保存的密钥，按两个固定环境变量注入且不返回页面", async () => {
  let reads = 0;
  const credentials = async () => { reads++; return {
    DEEPSEEK_API_KEY: "fictional-deepseek-1234", DASHSCOPE_API_KEY: "fictional-qwen-5678", EXTRA_KEY: "不应注入",
  }; };
  const f = fixture({ credentials });
  assert.equal(reads, 0);
  const started = f.backend.start();
  await new Promise(resolve => setImmediate(resolve));
  f.ready(); await started; await f.backend.start();
  assert.equal(reads, 1);
  assert.equal(f.calls[0].env.DEEPSEEK_API_KEY, "fictional-deepseek-1234");
  assert.equal(f.calls[0].env.DASHSCOPE_API_KEY, "fictional-qwen-5678");
  assert.equal(f.calls[0].env.EXTRA_KEY, undefined);
  assert.ok(!JSON.stringify([f.calls[0].command, f.backend.getStatus()]).includes("fictional-"));
  await f.backend.stop();
});

test("密钥读取失败或拒绝授权给重新设置的中文提示，不启动后端或泄露错误内容", async () => {
  const f = fixture({ credentials: async () => { throw new Error("fictional-sensitive-value"); } });
  await assert.rejects(f.backend.start(), /本地服务/);
  assert.equal(f.launches(), 0);
  assert.match(f.backend.getStatus().message, /重新设置/);
  assert.ok(!f.backend.getStatus().message.includes("fictional"));
  await f.backend.stop();
});

test("解密超过启动超时仍可等待授权，允许后正常启动连接", async () => {
  let allow;
  const f = fixture({ timeout: 20, credentials: () => new Promise(resolve => { allow = resolve; }) });
  const started = f.backend.start();
  // 旧实现会提前拒绝；立即接住异常，后面仍用原 Promise 验证成功。
  void started.catch(() => {});
  try {
    await new Promise(resolve => setTimeout(resolve, 1100));
    assert.deepEqual(f.backend.getStatus(), { state: "starting", message: "正在等待系统钥匙串授权…" });
    assert.equal(f.launches(), 0);
    allow({ DEEPSEEK_API_KEY: "fictional-authorized-1234" });
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(f.backend.getStatus(), { state: "starting", message: "正在连接本地服务" });
    f.ready(); await started;
    assert.equal(f.backend.getStatus().state, "connected");
    assert.equal(f.calls[0].env.DEEPSEEK_API_KEY, "fictional-authorized-1234");
  } finally {
    await f.backend.stop();
    await started.catch(() => {});
  }
});

test("授权等待达到独立上限后提示授权超时，迟到结果不启动后端", async () => {
  let allow;
  const f = fixture({ credentialsTimeoutMs: 10, credentials: () => new Promise(resolve => { allow = resolve; }) });
  await assert.rejects(f.backend.start(), /本地服务/);
  assert.match(f.backend.getStatus().message, /钥匙串授权超时/);
  allow({ DEEPSEEK_API_KEY: "fictional-late-1234" });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(f.launches(), 0);
  await f.backend.stop();
});

test("等待读取密钥时退出能及时取消，迟到结果不会创建子进程", async () => {
  let finish;
  const f = fixture({ credentials: () => new Promise(resolve => { finish = resolve; }) });
  const started = assert.rejects(f.backend.start(), /本地服务/);
  await f.backend.stop();
  await started;
  finish({ DEEPSEEK_API_KEY: "fictional-late-1234" });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(f.launches(), 0);
  assert.equal(f.backend.getStatus().state, "stopped");
});

for (const failure of ["启动失败", "等待超时", "无效就绪消息", "健康检查失败"]) {
  test(`${failure}有中文状态且清理本次进程`, async () => {
    const f = fixture({ probe: async () => false, timeout: 20 });
    const started = f.backend.start();
    const rejected = assert.rejects(started, /本地服务/);
    if (failure === "启动失败") f.child.emit("error", new Error("包含敏感配置的底层错误"));
    if (failure === "无效就绪消息") f.child.stdout.write('{"event":"ready","port":99999}\n');
    if (failure === "健康检查失败") f.ready();
    await rejected;
    assert.equal(f.backend.getStatus().state, "failed");
    if (failure === "等待超时") assert.match(f.backend.getStatus().message, /启动超时/);
    assert.ok(!f.backend.getStatus().message.includes("敏感配置"));
    assert.equal(f.child.stdin.writableEnded, true);
    await f.backend.stop();
  });
}

test("退出有界升级信号，重复清理不再次操作进程", async () => {
  const f = fixture({ graceful: false });
  const started = f.backend.start(); f.ready(); await started;
  await Promise.all([f.backend.stop(), f.backend.stop()]);
  assert.deepEqual(f.signals, [[321, "SIGTERM"], [321, "SIGKILL"]]);
  await f.backend.stop();
  assert.equal(f.signals.length, 2);
  assert.equal(f.backend.getStatus().state, "stopped");
});

test("启动期间退出会取消等待，不再把状态改回已连接", async () => {
  const f = fixture();
  const started = assert.rejects(f.backend.start(), /本地服务/);
  await f.backend.stop();
  await started;
  assert.equal(f.backend.getStatus().state, "stopped");
});

test("后端异常退出显示规定提示，不会自动重启", async () => {
  const f = fixture();
  const started = f.backend.start(); f.ready(); await started;
  f.child.emit("exit", 1, null);
  assert.deepEqual(f.backend.getStatus(), { state: "failed", message: "本地服务已停止，请重新打开应用" });
  assert.equal(f.launches(), 1);
  await f.backend.stop();
  assert.deepEqual(f.signals, []);
});

test("开发入口固定使用仓库 Mac 虚拟环境，打包入口使用资源目录", () => {
  assert.deepEqual(backendCommand(false, "/项目/desktop", "/资源"), {
    file: "/项目/.venv/bin/python", args: ["-m", "novel2storyboard.server", "--watch-stdin"], cwd: "/项目",
  });
  assert.deepEqual(backendCommand(true, "/应用", "/资源"), {
    file: "/资源/backend/jingshu-server", args: ["--watch-stdin", "--evaluation-resource-root", "/资源/reports"], cwd: "/资源",
  });
});


test("报告固定路径仅由主进程显式传入，终端环境不能改变", async () => {
  const f = fixture({ evalReportPath: "/项目/docs/eval/report.md" });
  const started = f.backend.start(); f.ready(); await started;
  assert.equal(f.calls[0].env.JINGSHU_EVAL_REPORT_PATH, "/项目/docs/eval/report.md");
  await f.backend.stop();
});
