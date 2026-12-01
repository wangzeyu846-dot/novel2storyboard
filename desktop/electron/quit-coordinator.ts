// starting 也属于活动任务，此时可能尚无可供取消的任务编号。
export interface QuitActivity {
  isActive(): boolean;
  blockStarts(): void;
  requestBoundaryStop(): void;
  waitForIdle(): Promise<void>;
}

export type QuitPhase = "active" | "waiting";
export type QuitChoice = "continue" | "stop" | "force";
interface Options {
  activity(): QuitActivity | undefined;
  ask(phase: QuitPhase, signal: AbortSignal): Promise<QuitChoice>;
  cleanup(): Promise<void>;
  quit(): void;
  onFailure(): void;
  waitMs?: number;
}

// 清理时删除监听和定时器，用户多次选择继续等待也不会积累回调。
function waitUntil(signal: AbortSignal, milliseconds: number): Promise<void> {
  return new Promise(resolve => {
    const finish = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", finish);
      resolve();
    };
    const timer = setTimeout(finish, milliseconds);
    if (signal.aborted) finish();
    else signal.addEventListener("abort", finish, { once: true });
  });
}

export function createQuitCoordinator(options: Options) {
  let pending = false;
  let cleaning = false;
  let cleaned = false;
  let blocked = false;
  const shutdown = new AbortController();

  function blockStarts(): void {
    if (blocked) return;
    blocked = true;
    options.activity()?.blockStarts();
  }

  function cleanup(): void {
    if (cleaning) return;
    cleaning = true;
    blockStarts();
    shutdown.abort();
    void options.cleanup().then(() => {
      cleaned = true;
      options.quit();
    }).catch(options.onFailure);
  }

  async function waitForBoundary(activity: QuitActivity): Promise<void> {
    blockStarts();
    activity.requestBoundaryStop();
    const terminal = new AbortController();
    // 收到终态或外部中断时同时关闭超时提示，避免任务已结束仍等待用户点选。
    const signal = AbortSignal.any([terminal.signal, shutdown.signal]);
    void activity.waitForIdle().then(() => terminal.abort()).catch(() => {
      // 无法确认终态就继续等待，仍允许用户在超时提示中选择强退。
    });
    while (!signal.aborted) {
      await waitUntil(signal, options.waitMs ?? 60000);
      if (signal.aborted) break;
      if (await options.ask("waiting", signal) === "force") break;
    }
    cleanup();
  }

  async function decide(activity: QuitActivity): Promise<void> {
    try {
      const answer = await options.ask("active", shutdown.signal);
      if (cleaning || answer === "continue") return;
      if (answer === "stop") await waitForBoundary(activity);
      else cleanup();
    } finally { pending = false; }
  }

  return {
    intercept(): boolean {
      if (cleaned) return false;
      if (!pending && !cleaning) {
        const activity = options.activity();
        if (activity?.isActive()) {
          pending = true;
          // 显示确认框失败时保留窗口，用户可以再次请求退出。
          void decide(activity).catch(() => {});
        } else cleanup();
      }
      return true;
    },
    interrupt: cleanup,
  };
}
