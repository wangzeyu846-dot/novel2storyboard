import type { DashboardAPI, DashboardRequest, DashboardResult, DashboardResponse, EvaluationDashboard } from "../shared/contracts";

// 与 M1 共用测试专用开关；普通开发和正式构建都不会加载看板夹具。
const useFixtures = import.meta.env.DEV && Boolean(import.meta.env.VITE_JINGSHU_FIXTURES);

export function hasDashboardMethod(method: keyof DashboardAPI): boolean {
  return useFixtures || typeof window.jingshu?.[method] === "function";
}

function unavailable<T>(method: keyof DashboardAPI): DashboardResult<T> {
  return { ok: false, issues: [{ code: "dashboard_unavailable", where: method,
    message: "暂不可用：当前应用尚未接通数据看板接口。" }] };
}

export const dashboard: DashboardAPI = {
  async getDashboard(request: DashboardRequest): Promise<DashboardResult<DashboardResponse>> {
    if (useFixtures) {
      const { fixtureDashboard } = await import("./dev-fixtures/dashboard");
      return fixtureDashboard.getDashboard(request);
    }
    const method = window.jingshu?.getDashboard;
    return typeof method === "function" ? method.call(window.jingshu, request) : unavailable("getDashboard");
  },
  async getEvaluationDashboard(): Promise<DashboardResult<EvaluationDashboard>> {
    if (useFixtures) {
      const { fixtureDashboard } = await import("./dev-fixtures/dashboard");
      return fixtureDashboard.getEvaluationDashboard();
    }
    const method = window.jingshu?.getEvaluationDashboard;
    return typeof method === "function" ? method.call(window.jingshu) : unavailable("getEvaluationDashboard");
  },
};
