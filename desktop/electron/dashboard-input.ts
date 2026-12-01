import type { DashboardRequest } from "../shared/dashboard-models.js";
import { id } from "./bridge-input.js";

const dashboardPrefix = "/dashboard?";
export const evaluationDashboardPath = "/dashboard/evaluation";

export function dashboardRequest(value: unknown): DashboardRequest {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("看板请求必须是参数对象。");
  }
  const prototype = Object.getPrototypeOf(value);
  if (prototype !== Object.prototype && prototype !== null) {
    throw new Error("看板请求必须是普通对象。");
  }

  // 描述符既检查所有自有键，也避免把访问器当作字段求值。
  const fields = Object.getOwnPropertyDescriptors(value);
  const scope: unknown = fields.scope?.value;
  const range: unknown = fields.range?.value;
  if ((scope !== "project" && scope !== "all") || (range !== "all" && range !== "last7Days")) {
    throw new Error("看板查询范围无效。");
  }
  const keys = scope === "project" ? ["scope", "range", "projectId"] : ["scope", "range"];
  if (Reflect.ownKeys(fields).length !== keys.length
    || keys.some(key => !Object.hasOwn(fields, key) || !Object.hasOwn(fields[key], "value") || !fields[key].enumerable)) {
    throw new Error("看板请求字段不符合接口约定。");
  }
  return scope === "all" ? { scope, range } : { scope, range, projectId: id(fields.projectId.value, true) };
}

export function dashboardGetPath(request: DashboardRequest): string {
  const query = new URLSearchParams({ scope: request.scope, range: request.range });
  if (request.scope === "project") query.set("projectId", request.projectId);
  return dashboardPrefix + query.toString();
}

export function isDashboardGetPath(path: string): boolean {
  if (path === evaluationDashboardPath) return true;
  // 规范 UUID 和固定字段序列的最长路径不足 100 字符。
  if (!path.startsWith(dashboardPrefix) || path.length > 100) return false;
  try {
    const values = Object.fromEntries(new URLSearchParams(path.slice(dashboardPrefix.length)));
    // 逐字匹配规范序列拒绝重复字段、转义的参数以及其他等价写法。
    return dashboardGetPath(dashboardRequest(values)) === path;
  } catch {
    return false;
  }
}
