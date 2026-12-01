import type { BrowserWindow, IpcMain } from "electron";
import type { DashboardResult } from "../shared/contracts.js";
import type { DashboardResponse } from "../shared/dashboard-models.js";
import { handleOperation, requestData, type BridgeDependencies } from "./bridge-common.js";
import { dashboardGetPath, dashboardRequest, evaluationDashboardPath } from "./dashboard-input.js";

function dashboardFailure(code: string, where: string, message: string): DashboardResult<never> {
  const issue = code === "untrusted_sender" ? "unauthorized"
    : code === "invalid_input" ? "invalid_parameter"
    : "dashboard_unavailable";
  return { ok: false, issues: [{ code: issue, where, message }] };
}

export function registerDashboardIPC(
  ipc: Pick<IpcMain, "handle">, window: () => BrowserWindow | undefined, deps: BridgeDependencies,
): void {
  // 只借用已经连接的本地服务，不等待准备模型凭据，也不因一次读取启动服务。
  const readDeps: BridgeDependencies = {
    connection: () => deps.connection(), request: deps.request, enabled: deps.enabled,
  };
  const projectOperation = "getDashboard";
  handleOperation(ipc, window, projectOperation, 1, async value => {
    const request = dashboardRequest(value);
    const result = await requestData(readDeps, projectOperation, "GET", dashboardGetPath(request),
      undefined, dashboardFailure);
    if (!result.ok) return result;
    const data = result.data as DashboardResponse;
    if (data.scope !== request.scope || data.range !== request.range || data.projectId !== (request.projectId ?? null)) {
      return dashboardFailure("backend_request_failed", projectOperation,
        "本地服务返回的作品或统计范围与请求不一致，请重新读取。");
    }
    return result;
  }, dashboardFailure);

  const evaluationOperation = "getEvaluationDashboard";
  handleOperation(ipc, window, evaluationOperation, 0, () =>
    requestData(readDeps, evaluationOperation, "GET", evaluationDashboardPath,
      undefined, dashboardFailure), dashboardFailure);
}
