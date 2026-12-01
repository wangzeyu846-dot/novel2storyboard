import { get, request } from "node:http";
import type { BackendConnection } from "./backend.js";
import { isDashboardGetPath } from "./dashboard-input.js";

type Method = "GET" | "POST" | "PUT" | "DELETE";
const RESPONSE_LIMIT = 32 * 1024 * 1024;
const REQUEST_LIMIT = 64 * 1024 * 1024;
const id = "[a-zA-Z0-9_-]{1,200}";
const review2 = "episodes/E[0-9]{2,}/(?:approve|shots/E[0-9]{2,}-S[0-9]{2,}-K[0-9]{2,}/(?:edit|handled|delete))";
const routes: Record<Method, RegExp> = {
  GET: new RegExp(`^/(?:projects(?:/defaults|/${id}/(?:parameters|overview|source|review1|episodes/E[0-9]+(?:/script)?))?|jobs/${id}|examples/webnovel|eval/report)$`),
  POST: new RegExp(`^/(?:imports/preview|projects(?:/${id}/(?:estimate|jobs(?:/resolve)?|artifacts/keep|review1/(?:edit|approve)|${review2}|exports/(?:preview|prepare)))?|jobs/${id}/cancel)$`),
  PUT: new RegExp(`^/projects/${id}/parameters$`),
  DELETE: new RegExp(`^/projects/${id}$`),
};

export function validConnection(connection: BackendConnection): boolean {
  return Number.isInteger(connection.port) && connection.port > 0 && connection.port <= 65535
    && typeof connection.token === "string" && /^[\x21-\x7e]{1,4096}$/.test(connection.token);
}

export async function backendRequest(
  connection: BackendConnection, method: Method, path: string, body?: unknown,
  options: { timeoutMs?: number } = {},
): Promise<{ status: number; body: unknown }> {
  const dashboardGet = method === "GET" && body === undefined && isDashboardGetPath(path);
  if (!validConnection(connection) || !Object.hasOwn(routes, method)
    || (!dashboardGet && !routes[method].test(path))) {
    throw new Error("本地服务请求无效。");
  }
  let payload: string | undefined;
  try { payload = body === undefined ? undefined : JSON.stringify(body); }
  catch { throw new Error("本地服务请求无效。"); }
  if (payload !== undefined && Buffer.byteLength(payload) > REQUEST_LIMIT) throw new Error("本地服务请求过大，请减少导入内容。");
  if (connection.signal.aborted) throw new Error("本地服务连接已失效，请重新打开应用。");
  const responseLimit = method === "POST" && path.endsWith("/exports/prepare") ? 24 * 1024 * 1024 : RESPONSE_LIMIT;
  return new Promise((resolveResult, reject) => {
    let settled = false;
    const finish = (message?: string, result?: { status: number; body: unknown }): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (message) { req.destroy(); reject(new Error(message)); } else resolveResult(result!);
    };
    // Node 原生 HTTP 不继承系统代理、不跟随重定向，地址永远来自主进程能力句柄。
    const req = request({ hostname: "127.0.0.1", port: connection.port, path, method,
      signal: connection.signal, agent: false,
      headers: { Authorization: `Bearer ${connection.token}`, Accept: "application/json",
        ...(payload === undefined ? {} : { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(payload) }) },
    }, response => {
      const status = response.statusCode ?? 0;
      const length = Number(response.headers["content-length"]);
      if (length > responseLimit) { finish("本地服务响应过大，请缩小读取范围。"); return; }
      if ((status >= 300 && status < 400) || status < 200
        || !/^application\/json(?:;|$)/i.test(response.headers["content-type"] ?? "")
        || (response.headers["content-encoding"] && response.headers["content-encoding"] !== "identity")) {
        finish("本地服务响应无效，请重试。"); return;
      }
      const chunks: Buffer[] = [];
      let bytes = 0;
      response.on("data", (chunk: Buffer) => {
        bytes += chunk.length;
        if (bytes > responseLimit) { finish("本地服务响应过大，请缩小读取范围。"); return; }
        if (!settled) chunks.push(chunk);
      });
      response.once("error", () => finish("本地服务连接中断，请查询任务状态后再操作。"));
      response.once("end", () => {
        if (settled) return;
        try {
          const text = new TextDecoder("utf-8", { fatal: true }).decode(Buffer.concat(chunks));
          finish(undefined, { status, body: JSON.parse(text) });
        } catch { finish("本地服务响应无效，请重试。"); }
      });
    });
    const timer = setTimeout(() => finish("本地服务请求超时，请查询任务状态后再操作。"), options.timeoutMs ?? 30000);
    req.once("error", () => finish("本地服务连接中断，请查询任务状态后再操作。"));
    req.end(payload);
  });
}

export function checkHealth(port: number, token: string, signal: AbortSignal): Promise<boolean> {
  return new Promise((resolve, reject) => {
    // 使用本机 HTTP 直连，不继承代理；令牌只放请求头。
    const request = get({
      hostname: "127.0.0.1", port, path: "/health", signal,
      headers: { Authorization: `Bearer ${token}` },
    }, (response) => {
      let body = "";
      response.setEncoding("utf8");
      response.on("data", (chunk: string) => {
        body += chunk;
        if (body.length > 256) request.destroy(new Error("本地服务响应无效"));
      });
      response.once("error", reject);
      response.once("end", () => {
        try { resolve(response.statusCode === 200 && JSON.parse(body).status === "ok"); }
        catch { resolve(false); }
      });
    });
    request.once("error", reject);
  });
}
