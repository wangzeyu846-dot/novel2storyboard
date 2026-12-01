import type { BrowserWindow, IpcMain, IpcMainInvokeEvent } from "electron";
import type { ApiResult } from "../shared/contracts.js";
import type { BackendConnection } from "./backend.js";
import { backendRequest } from "./backend-http.js";
import { parseBackendData, parseBackendIssues } from "./backend-dto.js";
import { assertTrustedSender } from "./ipc.js";

export type BridgeDependencies = {
  connection: () => BackendConnection | undefined;
  ready?: () => Promise<void>;
  enabled?: boolean;
  request?: typeof backendRequest;
};
export const problem = (code: string, where: string, message: string): ApiResult<never> =>
  ({ ok: false, issues: [{ code, where, message }] });

export async function requestData(
  deps: BridgeDependencies, operation: string, method: "GET" | "POST" | "PUT" | "DELETE", path: string, body?: unknown,
  failure = problem,
): Promise<ApiResult<unknown>> {
  const unavailable = () => failure("m1_unavailable", operation, "此功能尚未接入本地服务，请等待后续版本。");
  if (deps.enabled === false) return unavailable();
  try {
    if (deps.ready) await deps.ready();
    const connection = deps.connection();
    if (!connection || connection.signal.aborted) return failure("backend_unavailable", operation, "本地服务未连接，请稍后重试。");
    const response = await (deps.request ?? backendRequest)(connection, method, path, body);
    if (connection.signal.aborted || deps.connection() !== connection) {
      return failure("backend_changed", operation, "本地服务已更换，请重新读取状态。");
    }
    if (response.status >= 200 && response.status < 300) {
      return { ok: true, data: parseBackendData(operation, response.body) };
    }
    if (response.status === 404 && typeof response.body === "object" && response.body !== null
      && "detail" in response.body) return unavailable();
    const issues = parseBackendIssues(response.body, operation);
    if (response.status === 404 && issues.some(issue => issue.code === "http_error")) return unavailable();
    return { ok: false, issues };
  } catch {
    return failure("backend_request_failed", operation, "本地服务请求失败、超时或响应超出限制，请查询状态后重试。");
  }
}

export function handleOperation(
  ipc: Pick<IpcMain, "handle">, window: () => BrowserWindow | undefined,
  operation: string, count: number, run: (...args: unknown[]) => Promise<ApiResult<unknown>>,
  failure = problem,
): void {
  ipc.handle(`jingshu:${operation}`, async (event: IpcMainInvokeEvent, ...args: unknown[]) => {
    try { assertTrustedSender(event, window()); }
    catch { return failure("untrusted_sender", operation, "操作被拒绝：请求来源无效。"); }
    if (args.length !== count) return failure("invalid_input", operation, "请求字段不符合接口约定。");
    try { return await run(...args); }
    catch { return failure("invalid_input", operation, "输入无效，请检查编号、文件或参数后重试。"); }
  });
}
