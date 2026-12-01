import type { ApiResult, BackendStatus } from "../shared/contracts.js";
import type { BackendHandle } from "./backend.js";
import type { BackendSecrets } from "./secrets.js";
import { problem } from "./bridge-common.js";

type Options = {
  load: () => Promise<BackendSecrets>;
  create: (snapshot: BackendSecrets) => BackendHandle;
  onSecrets?: (snapshot: BackendSecrets) => void;
  credentialsTimeoutMs?: number;
};

type Operation = () => Promise<ApiResult<unknown>>;
export interface BackendSession extends BackendHandle {
  credentialsChanged(): void;
  withCredentials(kind: "quote" | "start", active: () => boolean | Promise<boolean>, run: Operation): ReturnType<Operation>;
}

// 两家服务商逐项比较；删除密钥也是一次更改。
const same = (a: BackendSecrets | undefined, b: BackendSecrets) => a !== undefined
  && a.DEEPSEEK_API_KEY === b.DEEPSEEK_API_KEY && a.DASHSCOPE_API_KEY === b.DASHSCOPE_API_KEY;

export function createBackendSession(options: Options): BackendSession {
  let handle: BackendHandle | undefined;
  let applied: BackendSecrets | undefined;
  let storeVersion = 0;
  let initialReadFailed = false;
  let ready: Promise<void> | undefined;
  let pending: Promise<void> = Promise.resolve();
  let status: BackendStatus = { state: "starting", message: "正在连接本地服务" };
  let notice: BackendStatus | undefined;
  const closing = new AbortController();
  const checkOpen = () => { if (closing.signal.aborted) throw new Error("本地服务已停止"); };

  async function snapshot(): Promise<BackendSecrets> {
    checkOpen();
    let reject!: (error: Error) => void;
    const cancelled = new Promise<never>((_, fail) => { reject = fail; });
    const cancel = () => reject(new Error("密钥读取已取消"));
    const timer = setTimeout(() => reject(new Error("密钥读取已超时")), options.credentialsTimeoutMs ?? 120000);
    const hint = setTimeout(() => { notice = { state: "starting", message: "正在等待系统钥匙串授权…" }; }, 1000);
    closing.signal.addEventListener("abort", cancel, { once: true });
    try {
      const keys = await Promise.race([options.load(), cancelled]);
      checkOpen();
      const values = Object.freeze({ ...keys });
      options.onSecrets?.(values);
      return values;
    } finally {
      clearTimeout(timer);
      clearTimeout(hint);
      closing.signal.removeEventListener("abort", cancel);
      notice = undefined;
    }
  }

  async function replace(keys: BackendSecrets): Promise<void> {
    // 后端句柄是一次性的。只有关闭成功才创建下一代，关闭失败保留句柄供退出清理。
    if (handle) await handle.stop();
    checkOpen();
    handle = options.create(keys);
    applied = keys;
    await handle.start();
  }

  async function initialSnapshot(): Promise<BackendSecrets> {
    while (true) {
      checkOpen();
      const version = storeVersion;
      try {
        const keys = await snapshot();
        if (version === storeVersion) return keys;
      } catch {
        checkOpen();
        // 排队的保存可能与上一次读取的失败同时返回，使用修复后的快照。
        if (version !== storeVersion) continue;
        initialReadFailed = true;
        status = { state: "failed", message: "密钥读取失败或授权超时，请在设置中检查密钥并允许钥匙串授权。" };
        throw new Error(status.message);
      }
    }
  }

  function start(): Promise<void> {
    if (closing.signal.aborted) return Promise.reject(new Error("本地服务已停止"));
    return ready ??= initialSnapshot().then(replace);
  }

  async function refresh(kind: "quote" | "start", active: () => boolean | Promise<boolean>, run: Operation): ReturnType<Operation> {
    const startup = start();
    try { await startup; }
    catch {
      // 首次解密失败要等设置真正改变。所有首次启动共用 start()，报价不另起后台。
      if (!handle || startup !== ready) {
        return problem("credentials_unavailable", "settings", "请在设置中检查密钥并允许钥匙串授权。");
      }
    }
    let latest: BackendSecrets;
    try { latest = await snapshot(); }
    catch { return problem("credentials_unavailable", "settings", "密钥读取失败或授权超时，请在设置中检查密钥并允许钥匙串授权。"); }
    if ((!same(applied, latest) || !handle?.getConnection()) && !await active()) {
      try { await (ready = replace(latest)); }
      catch { return problem("backend_unavailable", "backend", "本地服务启动失败，请重新打开应用。"); }
      if (kind === "start") return problem("quote_changed", "quoteId", "密钥或本地服务已更换，请重新报价并确认。");
    }
    if (closing.signal.aborted) return problem("backend_unavailable", "backend", "本地服务正在退出。");
    return run();
  }

  return {
    start,
    credentialsChanged() {
      storeVersion++;
      if (initialReadFailed && !closing.signal.aborted) {
        initialReadFailed = false;
        ready = undefined;
        status = { state: "starting", message: "正在连接本地服务" };
        void start().catch(() => {});
      }
    },
    getStatus: () => closing.signal.aborted ? { state: "stopped", message: "本地服务已停止" }
      : notice ?? handle?.getStatus() ?? status,
    getConnection: () => closing.signal.aborted ? undefined : handle?.getConnection(),
    stop: async () => {
      closing.abort();
      await handle?.stop();
    },
    withCredentials(kind, active, run) {
      // 报价直到收到响应才交还会话。并行的开始请求不会读到另一代连接。
      const result = pending.then(() => refresh(kind, active, run));
      pending = result.then(() => undefined, () => undefined);
      return result;
    },
  };
}
