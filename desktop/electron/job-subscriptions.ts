import type { BrowserWindow, IpcMain, WebContents } from "electron";
import type { JobSnapshot, JobStreamMessage } from "../shared/contracts.js";
import { subscribeBackendEvents } from "./backend-events.js";
import { parseJobStream } from "./backend-dto.js";
import { assertTrustedSender } from "./ipc.js";
import { id } from "./bridge-input.js";
import { requestData, type BridgeDependencies } from "./bridge-common.js";
import { isTerminal } from "./job-activity.js";

export type StreamDependencies = BridgeDependencies & { subscribe?: typeof subscribeBackendEvents };

export function registerJobSubscriptions(
  ipc: Pick<IpcMain, "on">, window: () => BrowserWindow | undefined, deps: StreamDependencies, observe: (value: JobSnapshot) => void,
): void {
  const subscriptions = new Map<WebContents, Map<string, () => void>>();
  const validSubscription = (value: unknown): value is string => typeof value === "string" && /^[a-zA-Z0-9-]{1,80}$/.test(value);
  ipc.on("jingshu:watchJob", (event, subscription: unknown, job: unknown, after: unknown) => {
    try { assertTrustedSender(event, window()); } catch { return; }
    if (!validSubscription(subscription)) return;
    const sender = event.sender;
    const frame = event.senderFrame;
    const channel = `jingshu:job-stream:${subscription}`;
    const send = (message: JobStreamMessage) => {
      try {
        assertTrustedSender({ sender, senderFrame: frame }, window());
        sender.send(channel, message);
      } catch { /* 页面已离开时不向新页面转发旧订阅。 */ }
    };
    const error = () => send({ kind: "error", issues: [{ code: "job_stream_lost", where: "jobId",
      message: "任务进度连接已断开或响应无效，请查询任务状态；任务不会因此停止。" }] });
    let jobId: string;
    try {
      jobId = id(job);
      if (typeof after !== "number" || !Number.isSafeInteger(after) || after < 0) throw new Error();
    } catch { error(); return; }
    const connection = deps.connection();
    if (!connection || connection.signal.aborted) { error(); return; }
    let map = subscriptions.get(sender);
    if (!map) {
      const owned = new Map<string, () => void>();
      map = owned;
      subscriptions.set(sender, map);
      const closeAll = () => { for (const close of owned.values()) close(); };
      sender.once("destroyed", () => { closeAll(); subscriptions.delete(sender); });
      sender.on("render-process-gone", closeAll);
      sender.on("did-start-navigation", (_event, _url, inPlace, isMainFrame) => {
        if (isMainFrame && !inPlace) closeAll();
      });
    }
    map.get(subscription)?.();
    if (map.size >= 32) { error(); return; }
    let closed = false;
    let cleanup = () => {};
    let cursor = after as number;
    const close = () => {
      if (closed) return;
      closed = true;
      cleanup();
      connection.signal.removeEventListener("abort", onAbort);
      map.delete(subscription);
    };
    const fail = () => { if (!closed) { error(); close(); } };
    const lost = async () => {
      if (closed) return;
      // 终态游标可能已追平且服务端正常结束；只查询核实，不重连或重发付费请求。
      const result = await requestData(deps, "getJob", "GET", `/jobs/${jobId}`);
      if (closed) return;
      if (result.ok) {
        try {
          const message = parseJobStream({ kind: "snapshot", snapshot: result.data }, jobId);
          if (message.kind === "snapshot" && isTerminal(message.snapshot.state)) {
            observe(message.snapshot); send(message); close(); return;
          }
        } catch { /* 无法确认已结束时明确显示断流，并保持后端任务运行。 */ }
      }
      fail();
    };
    const onAbort = () => fail();
    map.set(subscription, close);
    connection.signal.addEventListener("abort", onAbort, { once: true });
    try {
      cleanup = (deps.subscribe ?? subscribeBackendEvents)(connection, jobId, cursor, raw => {
        if (closed) return;
        if (deps.connection() !== connection) { fail(); return; }
        try {
          const message = parseJobStream(raw, jobId);
          if (message.kind === "error") { send(message); close(); return; }
          const snapshot = message.kind === "snapshot" ? message.snapshot : message.event.snapshot;
          if (message.kind === "event" && message.event.seq <= cursor) return;
          // 后端在游标超出历史窗口时给权威快照，允许它重置游标。
          cursor = snapshot.lastSeq;
          observe(snapshot);
          send(message);
          if (isTerminal(snapshot.state)) close();
        } catch { fail(); }
      }, () => { void lost(); });
      if (closed) cleanup();
    } catch { fail(); }
  });
  ipc.on("jingshu:unwatchJob", (event, subscription: unknown) => {
    try { assertTrustedSender(event, window()); } catch { return; }
    if (validSubscription(subscription)) subscriptions.get(event.sender)?.get(subscription)?.();
  });
}
