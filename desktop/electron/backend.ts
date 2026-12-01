import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { randomBytes } from "node:crypto";
import { resolve } from "node:path";
import type { BackendStatus } from "../shared/contracts.js";
import { checkHealth } from "./backend-http.js";
import type { createErrorLog } from "./error-log.js";

type Command = { file: string; args: string[]; cwd: string };
type Credentials = { DEEPSEEK_API_KEY?: string; DASHSCOPE_API_KEY?: string };
type Options = {
  command: Command;
  environment: NodeJS.ProcessEnv;
  appDataDir?: string;
  defaultConfigPath?: string;
  exampleDir?: string;
  evalReportPath?: string;
  startupTimeoutMs?: number;
  credentialsTimeoutMs?: number;
  stopTimeoutMs?: number;
  credentials?: () => Promise<Credentials>;
  errorLog?: ReturnType<typeof createErrorLog>;
};
type Dependencies = {
  launch: (command: Command, environment: NodeJS.ProcessEnv) => ChildProcessWithoutNullStreams;
  probe: typeof checkHealth;
  signal: (pid: number, signal: NodeJS.Signals) => void;
};
/** 仅主进程持有；同一实例返回同一对象，退出后信号立即失效。 */
export interface BackendConnection { port: number; token: string; signal: AbortSignal }
export interface BackendHandle {
  start(): Promise<void>;
  stop(): Promise<void>;
  getStatus(): BackendStatus;
  getConnection(): BackendConnection | undefined;
}

export function backendCommand(
  packaged: boolean, appPath: string, resources: string, launchArgs: readonly string[] = [],
): Command {
  if (packaged) return {
    file: resolve(resources, "backend/jingshu-server"),
    args: ["--watch-stdin", "--evaluation-resource-root", resolve(resources, "reports")],
    cwd: resources,
  };
  const root = resolve(appPath, "..");
  const args = ["-m", "novel2storyboard.server", "--watch-stdin"];
  const evaluationRoot = resolve(root, "docs/eval");
  // 开发脚本只启用这个固定目录，其他命令行参数不会传给后端。
  if (launchArgs.includes(`--evaluation-resource-root=${evaluationRoot}`)) {
    args.push("--evaluation-resource-root", evaluationRoot);
  }
  return { file: resolve(root, ".venv/bin/python"), args, cwd: root };
}

function environmentForBackend(options: Options, token: string, credentials: Credentials): NodeJS.ProcessEnv {
  const source = options.environment;
  const env: NodeJS.ProcessEnv = {};
  // 密钥只来自安全存储，不继承终端中同名变量，也不展开任意凭据字段。
  for (const name of ["PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR"]) {
    if (source[name] !== undefined) env[name] = source[name];
  }
  if (credentials.DEEPSEEK_API_KEY) env.DEEPSEEK_API_KEY = credentials.DEEPSEEK_API_KEY;
  if (credentials.DASHSCOPE_API_KEY) env.DASHSCOPE_API_KEY = credentials.DASHSCOPE_API_KEY;
  if (options.appDataDir) env.JINGSHU_APP_DATA_DIR = options.appDataDir;
  if (options.defaultConfigPath) env.JINGSHU_DEFAULT_CONFIG = options.defaultConfigPath;
  if (options.exampleDir) env.JINGSHU_EXAMPLE_DIR = options.exampleDir;
  if (options.evalReportPath) env.JINGSHU_EVAL_REPORT_PATH = options.evalReportPath;
  return { ...env, PYTHONIOENCODING: "utf-8", PYTHONUNBUFFERED: "1", JINGSHU_SERVER_TOKEN: token };
}

async function readCredentials(load: () => Promise<Credentials>, signal: AbortSignal): Promise<Credentials> {
  let onAbort: () => void = () => {};
  try {
    return await Promise.race([load(), new Promise<never>((_, reject) => {
      onAbort = () => reject(new Error("本地服务启动已取消"));
      signal.addEventListener("abort", onAbort, { once: true });
      if (signal.aborted) onAbort();
    })]);
  } finally { signal.removeEventListener("abort", onAbort); }
}

function waitReady(child: ChildProcessWithoutNullStreams, signal: AbortSignal): Promise<number> {
  return new Promise((resolvePort, reject) => {
    let buffer = "";
    function finish(error?: Error, port?: number): void {
      child.stdout.off("data", onData);
      child.off("error", onError);
      child.off("exit", onExit);
      signal.removeEventListener("abort", onAbort);
      if (error) reject(error); else resolvePort(port!);
    }
    const onError = () => finish(new Error("本地服务启动失败，请重新打开应用"));
    const onExit = () => finish(new Error("本地服务已停止，请重新打开应用"));
    const onAbort = () => finish(new Error("本地服务启动已取消或超时，请重新打开应用"));
    function onData(chunk: Buffer): void {
      buffer += chunk.toString("utf8");
      if (buffer.length > 4096) { onError(); return; }
      const lineEnd = buffer.indexOf("\n");
      if (lineEnd < 0) return;
      try {
        const ready = JSON.parse(buffer.slice(0, lineEnd));
        if (ready.event !== "ready" || !Number.isInteger(ready.port) || ready.port < 1 || ready.port > 65535) {
          onError(); return;
        }
        finish(undefined, ready.port);
      } catch { onError(); }
    }
    child.stdout.on("data", onData);
    child.once("error", onError);
    child.once("exit", onExit);
    signal.addEventListener("abort", onAbort, { once: true });
    if (signal.aborted) onAbort();
  });
}

const defaults: Dependencies = {
  launch: (command, env) => spawn(command.file, command.args, {
    cwd: command.cwd, env, stdio: "pipe", detached: true,
  }),
  probe: checkHealth,
  signal: (pid, signal) => {
    // 只针对本次创建的独立进程组，包含它可能产生的子进程。
    try { process.kill(-pid, signal); }
    catch (error) { if ((error as NodeJS.ErrnoException).code !== "ESRCH") throw error; }
  },
};

export function createBackend(options: Options, dependencies: Partial<Dependencies> = {}): BackendHandle {
  const deps = { ...defaults, ...dependencies };
  let status: BackendStatus = { state: "starting", message: "正在连接本地服务" };
  let child: ChildProcessWithoutNullStreams | undefined;
  let exited = false;
  let connected = false;
  let connection: BackendConnection | undefined;
  let stopping = false;
  let startPromise: Promise<void> | undefined;
  let cleanupPromise: Promise<void> | undefined;
  const abort = new AbortController();
  let acknowledgeExit: () => void;
  const exit = new Promise<void>(resolveExit => { acknowledgeExit = resolveExit; });
  const failed = () => { status = { state: "failed", message: "本地服务已停止，请重新打开应用" }; };

  async function waitExit(milliseconds: number): Promise<void> {
    let timer: ReturnType<typeof setTimeout>;
    await Promise.race([exit, new Promise<void>(done => { timer = setTimeout(done, milliseconds); })]);
    clearTimeout(timer!);
  }

  async function terminate(): Promise<void> {
    if (!child) return;
    // 关闭控制管道也是父进程异常结束时的退出协议；不写命令或令牌到管道。
    child.stdin.end();
    if (exited || !child.pid) return;
    const timeout = options.stopTimeoutMs ?? 2000;
    await waitExit(timeout);
    if (!exited) { deps.signal(child.pid, "SIGTERM"); await waitExit(timeout); }
    if (!exited) { deps.signal(child.pid, "SIGKILL"); await waitExit(timeout); }
    if (!exited) throw new Error("无法停止本地服务，请退出应用后重试");
  }
  const cleanup = () => cleanupPromise ??= terminate();

  async function start(): Promise<void> {
    let timedOut = false;
    let readingCredentials = false;
    let timeout: ReturnType<typeof setTimeout> | undefined;
    let notice: ReturnType<typeof setTimeout> | undefined;
    const onTimeout = () => { timedOut = true; abort.abort(); };
    try {
      if (stopping) throw new Error("本地服务启动已取消");
      let credentials: Credentials = {};
      if (options.credentials) {
        readingCredentials = true;
        // 系统授权可能需要用户操作，不能消耗后端进程的启动时间。
        timeout = setTimeout(onTimeout, options.credentialsTimeoutMs ?? 120000);
        notice = setTimeout(() => {
          if (!abort.signal.aborted) status = { state: "starting", message: "正在等待系统钥匙串授权…" };
        }, 1000);
        credentials = await readCredentials(options.credentials, abort.signal);
        clearTimeout(timeout);
        clearTimeout(notice);
        readingCredentials = false;
      }
      // 加密服务可能晚于窗口退出才回应，不能因此重新创建后端。
      if (stopping || abort.signal.aborted) throw new Error("本地服务启动已取消");
      status = { state: "starting", message: "正在连接本地服务" };
      timeout = setTimeout(onTimeout, options.startupTimeoutMs ?? 10000);
      const token = randomBytes(32).toString("hex");
      child = deps.launch(options.command, environmentForBackend(options, token, credentials));
      child.once("exit", () => {
        exited = true;
        acknowledgeExit();
        if (!stopping && connected) {
          failed();
          options.errorLog?.record("backend_exited");
        }
        abort.abort();
      });
      // 错误对象可能包含配置，只记录固定诊断。
      child.on("error", () => {
        if (!child?.pid) { exited = true; acknowledgeExit(); }
        abort.abort();
      });
      child.stdin.on("error", () => { /* 管道提前关闭由退出事件和清理兜底处理。 */ });
      const diagnostics = options.errorLog?.forProcess(token, credentials);
      if (diagnostics) {
        child.stderr.on("data", chunk => diagnostics.write(chunk));
        child.stderr.once("end", () => diagnostics.end());
      } else child.stderr.resume();
      const port = await waitReady(child, abort.signal);
      child.stdout.resume();
      if (!await deps.probe(port, token, abort.signal) || abort.signal.aborted) {
        throw new Error("本地服务健康检查失败");
      }
      connected = true;
      connection = Object.freeze({ port, token, signal: abort.signal });
      status = { state: "connected", message: "本地服务已连接" };
    } catch {
      if (!stopping) options.errorLog?.record("backend_start_failed");
      if (!stopping) status = { state: "failed", message: readingCredentials
        ? timedOut ? "等待系统钥匙串授权超时，请重新打开应用后允许授权" : "密钥读取失败，请在设置中重新设置后重新打开应用"
        : timedOut ? "本地服务启动超时，请重新打开应用" : "本地服务启动失败，请重新打开应用" };
      await cleanup();
      throw new Error("本地服务启动失败，请重新打开应用");
    } finally { clearTimeout(timeout); clearTimeout(notice); }
  }
  return {
    start: () => startPromise ??= start(),
    stop: async () => {
      stopping = true;
      abort.abort();
      await cleanup();
      status = { state: "stopped", message: "本地服务已停止" };
    },
    getStatus: () => ({ ...status }),
    getConnection: () => status.state === "connected" && !abort.signal.aborted ? connection : undefined,
  };
}
