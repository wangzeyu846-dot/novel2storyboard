import { request, type ClientRequest } from "node:http";
import type { BackendConnection } from "./backend.js";
import { validConnection } from "./backend-http.js";

const EVENT_LIMIT = 256 * 1024;

/** 此层只解码固定事件流；业务 DTO 与任务归属由 IPC 层再校验。 */
export function subscribeBackendEvents(
  connection: BackendConnection, jobId: string, afterSeq: number,
  onMessage: (raw: unknown) => void, onError: () => void,
  options: { timeoutMs?: number } = {},
): () => void {
  let closed = false;
  let req: ClientRequest | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const close = (): void => {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    connection.signal.removeEventListener("abort", close);
    req?.destroy();
  };
  const fail = (): void => {
    if (closed) return;
    close();
    onError();
  };
  if (!validConnection(connection) || !/^[a-zA-Z0-9_-]{1,200}$/.test(jobId)
    || !Number.isSafeInteger(afterSeq) || afterSeq < 0) {
    queueMicrotask(fail);
    return close;
  }
  if (connection.signal.aborted) { close(); return close; }
  connection.signal.addEventListener("abort", close, { once: true });
  const renewTimeout = (): void => {
    clearTimeout(timer);
    timer = setTimeout(fail, options.timeoutMs ?? 45000);
  };
  try {
    req = request({ hostname: "127.0.0.1", port: connection.port, method: "GET", agent: false,
      path: `/jobs/${jobId}/events?afterSeq=${afterSeq}`,
      headers: { Authorization: `Bearer ${connection.token}`, Accept: "text/event-stream" },
    }, response => {
      if (response.statusCode !== 200 || !/^text\/event-stream(?:;|$)/i.test(response.headers["content-type"] ?? "")
        || (response.headers["content-encoding"] && response.headers["content-encoding"] !== "identity")) { fail(); return; }
      const decoder = new TextDecoder("utf-8", { fatal: true });
      let pending = "";
      let data: string[] = [];
      let eventBytes = 0;
      const line = (raw: string): void => {
        eventBytes += Buffer.byteLength(raw) + 1;
        if (eventBytes > EVENT_LIMIT) throw new Error("事件过大");
        const content = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
        if (!content) {
          if (data.length) onMessage(JSON.parse(data.join("\n")));
          data = [];
          eventBytes = 0;
        } else if (content.startsWith(":")) {
          // 心跳不进入页面；未知控制字段也不会改变重连或目标地址。
        } else if (content.startsWith("data:")) {
          const value = content.slice(5);
          data.push(value.startsWith(" ") ? value.slice(1) : value);
        } else if (!/^id: ?[0-9]+$/.test(content)) throw new Error("事件字段无效");
      };
      response.on("data", (chunk: Buffer) => {
        if (closed) return;
        renewTimeout();
        try {
          pending += decoder.decode(chunk, { stream: true });
          let end = pending.indexOf("\n");
          while (end >= 0 && !closed) {
            line(pending.slice(0, end));
            pending = pending.slice(end + 1);
            end = pending.indexOf("\n");
          }
          if (eventBytes + Buffer.byteLength(pending) > EVENT_LIMIT) fail();
        } catch { fail(); }
      });
      response.once("error", fail);
      response.once("end", fail);
    });
    req.once("error", fail);
    renewTimeout();
    req.end();
  } catch { queueMicrotask(fail); }
  return close;
}
