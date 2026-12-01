import type { AdaptationParameters, QuoteRequest, StartJobInput } from "../shared/contracts.js";

export function object(value: unknown, keys: string[]): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)
    || Object.keys(value).some(key => !keys.includes(key)) || keys.some(key => !(key in value))) {
    throw new Error("请求字段不符合接口约定。");
  }
  return value as Record<string, unknown>;
}
export function text(value: unknown, max = 200): string {
  if (typeof value !== "string" || !value.trim() || value.length > max || value.includes("\0")) {
    throw new Error("请输入有效文字。");
  }
  return value;
}
export function id(value: unknown, example = false): string {
  const result = text(value);
  if (!(example && result === "example-webnovel")
    && !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(result)) {
    throw new Error("编号无效。");
  }
  return result;
}
export function episodeId(value: unknown): string {
  const result = text(value);
  if (!/^E\d{2,}$/.test(result)) throw new Error("集编号无效。");
  return result;
}
export function artifactKey(value: unknown): string {
  const result = text(value);
  // 这里只限制传输形状；作品内是否真有此产物由 Python 的正式计划裁决。
  if (!/^(?:n1\/ch\d{2,}|n2\/bible_draft|n3\/plan_draft|n[45]\/E\d{2,})$/.test(result)) throw new Error("产物编号无效。");
  return result;
}
export function parameters(value: unknown): AdaptationParameters {
  const v = object(value, ["durationSec", "shots", "aspectRatio", "styleNote", "maxCostPerRun"]);
  for (const key of ["durationSec", "shots"]) {
    const pair = v[key];
    if (!Array.isArray(pair) || pair.length !== 2 || pair.some(n => typeof n !== "number"
      || !Number.isFinite(n) || n <= 0 || (key === "shots" && !Number.isSafeInteger(n)))) {
      throw new Error("参数范围无效。");
    }
  }
  if (!["9:16", "16:9"].includes(v.aspectRatio as string) || typeof v.styleNote !== "string"
    || Buffer.byteLength(v.styleNote) > 10 * 1024 * 1024 || typeof v.maxCostPerRun !== "number"
    || !Number.isFinite(v.maxCostPerRun) || v.maxCostPerRun <= 0) throw new Error("参数类型无效。");
  return v as unknown as AdaptationParameters;
}
export function quoteRequest(value: unknown): QuoteRequest {
  const action = value && typeof value === "object" ? (value as { action?: unknown }).action : undefined;
  if (action === "run") { object(value, ["action"]); return { action }; }
  const v = object(value, ["action", "key"]);
  if (action !== "rerun") throw new Error("运行操作无效。");
  return { action, key: artifactKey(v.key) };
}
export function startInput(value: unknown): StartJobInput {
  const v = object(value, ["projectId", "quoteId", "requestId", "force"]);
  if (typeof v.force !== "boolean") throw new Error("覆盖确认无效。");
  return { projectId: id(v.projectId, true), quoteId: id(v.quoteId), requestId: text(v.requestId), force: v.force };
}
