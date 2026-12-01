import type { ApiResult, M4API } from "../shared/contracts";

export function hasM4Method(method: keyof M4API): boolean {
  return typeof window.jingshu?.[method] === "function";
}

function unavailable<T>(method: keyof M4API): ApiResult<T> {
  const feature = method === "getEvaluationReport" ? "评测报告" : "导出";
  return { ok: false, issues: [{ code: "m4_unavailable", where: method,
    message: `${feature}暂不可用：当前应用尚未接通${feature}接口。` }] };
}

async function getExportPreview(...args: Parameters<M4API["getExportPreview"]>): ReturnType<M4API["getExportPreview"]> {
  const real = window.jingshu?.getExportPreview;
  return typeof real === "function" ? real.apply(window.jingshu, args) : unavailable("getExportPreview");
}

async function exportProject(...args: Parameters<M4API["exportProject"]>): ReturnType<M4API["exportProject"]> {
  const real = window.jingshu?.exportProject;
  return typeof real === "function" ? real.apply(window.jingshu, args) : unavailable("exportProject");
}

async function revealExport(...args: Parameters<M4API["revealExport"]>): ReturnType<M4API["revealExport"]> {
  const real = window.jingshu?.revealExport;
  return typeof real === "function" ? real.apply(window.jingshu, args) : unavailable("revealExport");
}

async function getEvaluationReport(): ReturnType<M4API["getEvaluationReport"]> {
  const real = window.jingshu?.getEvaluationReport;
  return typeof real === "function" ? real.call(window.jingshu) : unavailable("getEvaluationReport");
}

// 方法只在实际存在时调用；接口替身由界面测试直接注入，不进入正式页面。
export const m4: M4API = { getExportPreview, exportProject, revealExport, getEvaluationReport };
