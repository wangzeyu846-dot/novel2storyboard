import type { ApiResult, JobSnapshot, StartJobInput } from "../shared/contracts.js";
import type { BackendConnection } from "./backend.js";
import type { BackendSession } from "./backend-session.js";
import { problem, requestData, type BridgeDependencies } from "./bridge-common.js";

type Result = ApiResult<unknown>;
type Attempt = {
  input: StartJobInput;
  signature: string;
  response: Promise<Result>;
  idle: Promise<void>;
  release(): void;
  connection?: BackendConnection;
  onAbort?: () => void;
  snapshot?: JobSnapshot;
  timer?: NodeJS.Timeout;
  checking: boolean;
  sent: boolean;
  stopping: boolean;
  cancelSent: boolean;
};

export const isTerminal = (state: JobSnapshot["state"]) =>
  state === "cancelled" || state === "finished" || state === "failed" || state === "interrupted";

export function createJobActivity(deps: BridgeDependencies & { session?: BackendSession }) {
  let current: Attempt | undefined;
  let blocked = false;
  // 这些查证结果由后端在付费占用之前作出，或已在同一把锁下撤回报价。
  const neverStarted = new Set(["job_not_started", "request_conflict", "read_only_example", "invalid_request_id"]);
  const quitting = () => problem("app_quitting", "requestId", "应用准备退出，请稍后再开始。");

  function release(a: Attempt) {
    if (current !== a) return;
    clearTimeout(a.timer);
    if (a.onAbort) a.connection?.signal.removeEventListener("abort", a.onAbort);
    current = undefined;
    a.release();
  }

  function observe(value: JobSnapshot) {
    const a = current;
    if (!a?.snapshot || a.snapshot.jobId !== value.jobId || a.input.projectId !== value.projectId
      || a.snapshot.lastSeq > value.lastSeq) return;
    a.snapshot = value;
    if (isTerminal(value.state)) release(a);
  }

  function schedule(a: Attempt) {
    if (current !== a) return;
    clearTimeout(a.timer);
    // 页面关闭、退订或断流不能丢失活动状态，主进程独立查询直到真实终态。
    a.timer = setTimeout(() => { void check(a); }, 750);
    a.timer.unref();
  }

  function accept(a: Attempt, result: Result) {
    if (current !== a || !result.ok) return false;
    const snapshot = result.data as JobSnapshot;
    if (snapshot.projectId !== a.input.projectId || (a.snapshot && a.snapshot.jobId !== snapshot.jobId)) return false;
    if (!a.snapshot) a.snapshot = snapshot;
    observe(snapshot);
    return true;
  }

  async function check(a: Attempt): Promise<void> {
    if (current !== a || a.checking) return;
    a.checking = true;
    try {
      const { projectId, ...body } = a.input;
      if (!a.snapshot) {
        // 请求可能已被接受，按同一确认核对；绝不重发开始。
        const resolved = await requestData(deps, "getJob", "POST", `/projects/${projectId}/jobs/resolve`, body);
        if (!resolved.ok && resolved.issues.some(i => neverStarted.has(i.code))) {
          release(a);
        } else accept(a, resolved);
      } else {
        const snapshot = await requestData(deps, "getJob", "GET", `/jobs/${a.snapshot.jobId}`);
        accept(a, snapshot);
      }
    } finally {
      a.checking = false;
      if (current === a && a.stopping && !a.cancelSent && a.snapshot) void cancel(a);
      else schedule(a);
    }
  }

  async function cancel(a: Attempt) {
    if (current !== a || !a.snapshot || a.cancelSent) return;
    a.cancelSent = true;
    const result = await requestData(deps, "stopJob", "POST", `/jobs/${a.snapshot.jobId}/cancel`);
    // 停止请求幂等；断流时保留活动占位，后续查询仍为运行态则补发。
    a.cancelSent = accept(a, result);
    schedule(a);
  }

  function start(input: StartJobInput): Promise<Result> {
    if (blocked) return Promise.resolve(quitting());
    const signature = JSON.stringify(input);
    if (current) {
      if (current.signature === signature) return current.snapshot
        ? Promise.resolve({ ok: true, data: current.snapshot }) : current.response;
      return Promise.resolve(problem("job_busy", "requestId", "已有任务正在确认或运行，请在结束后开始。"));
    }
    let releaseIdle!: () => void;
    let respond!: (result: Result) => void;
    const a: Attempt = {
      input, signature, sent: false, stopping: false, cancelSent: false, checking: false,
      idle: new Promise(done => { releaseIdle = done; }),
      response: new Promise(done => { respond = done; }), release: releaseIdle,
    };
    current = a;
    const send = async () => {
      if (current !== a || blocked) return quitting();
      const { projectId, ...body } = input;
      const connection = deps.connection();
      if (!connection || connection.signal.aborted) return problem("backend_unavailable", "backend", "本地服务未连接。");
      a.sent = true;
      a.connection = connection;
      a.onAbort = () => release(a);
      connection.signal.addEventListener("abort", a.onAbort, { once: true });
      return requestData(deps, "startProjectJob", "POST", `/projects/${projectId}/jobs`, body);
    };
    const prepared = deps.session ? deps.session.withCredentials("start", () => false, send) : send();
    void prepared.catch(() => problem("backend_request_failed", "startProjectJob", "请求未能确认，请查询任务状态。")).then(result => {
      const accepted = accept(a, result);
      if (accepted) {
        if (a.stopping) void cancel(a);
        else schedule(a);
      } else if (a.sent && (result.ok || result.issues.some(i =>
        ["backend_request_failed", "internal_error", "backend_changed", "storage_error"].includes(i.code)))) {
        void check(a);
      } else release(a);
      respond(result.ok && !accepted ? problem("backend_request_failed", "startProjectJob", "无法核对任务状态。") : result);
    });
    return a.response;
  }

  return {
    start, observe,
    isActive: () => !!current,
    async activeBeforeReplacement() {
      const a = current;
      if (a?.snapshot) {
        // 订阅可能比任务先结束。换密钥报价前直接查证，避免空闲时沿用旧实例。
        const latest = await requestData(deps, "getJob", "GET", `/jobs/${a.snapshot.jobId}`);
        accept(a, latest);
      }
      return !!current;
    },
    blockStarts: () => { blocked = true; },
    waitForIdle: () => current?.idle ?? Promise.resolve(),
    requestBoundaryStop() {
      const a = current;
      if (!a) return;
      a.stopping = true;
      // 仍在等钥匙串时可直接取消占位；迟到的读取经过 send 再次校验。
      if (!a.sent) release(a);
      else if (a.snapshot) void cancel(a);
    },
  };
}
