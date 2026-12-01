import type { DashboardAPI, DashboardMetric, DashboardMetricKey, DashboardMetricState, DashboardRequest,
  DashboardResponse, DashboardUnit, EvaluationDashboard } from "../../shared/contracts";

// 数据看板专用开发夹具：只在测试明确打开的 Vite 开关下动态加载。
export type DashboardFixtureScenario = "data" | "unknown" | "empty" | "failure";
let scenario: DashboardFixtureScenario = "data";

export function setDashboardFixtureScenario(next: DashboardFixtureScenario): void {
  scenario = next;
}

function metric(key: DashboardMetricKey, label: string, value: number | null, state: DashboardMetricState = "ok",
  extra: Partial<DashboardMetric> = {}): DashboardMetric {
  const percent = key.endsWith("rate") || key.endsWith("ratio") || key.includes("coverage");
  const unit: DashboardUnit = key.includes("cost") ? "yuan" : key.endsWith("_ms") ? "ms" : key.includes("token") ? "token"
    : key.includes("episodes") ? "episode" : key.includes("shots") ? "shot" : percent ? "percent" : "count";
  return { key, label, value, state, unit, numerator: null, denominator: null, source: "recorded",
    knownCount: null, unknownCount: null, note: `${label}只使用符合该口径的记录。`, ...extra };
}

function works(request: DashboardRequest): DashboardResponse {
  const dates = ["2026-11-22", "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-28"];
  const responses = [12, 18, 0, 21, 16, 18, 24];
  const costs = [0.68, 0.92, 0, 1.26, 0.88, 1.2345, 2.3456];
  return {
    scope: request.scope, range: request.range, projectId: request.projectId ?? null, isExample: request.projectId === "example",
    capturedAt: "2026-11-28T12:00:00.000Z", recordingSince: "2026-11-01T00:00:00.000Z",
    state: "partial", reason: "unreadable", message: "一部作品的部分记录无法读取，其余数据仍可查看。",
    coverage: { projectCount: request.scope === "all" ? 4 : 1, availableProjects: request.scope === "all" ? 3 : 1,
      unavailableProjects: request.scope === "all" ? 1 : 0, invalidRecords: 2, gapEvents: 1, simulatedResponses: 0,
      unknownSourceResponses: null, datedResponses: 106, earliestVisibleAt: "2026-11-01T00:00:00.000Z",
      latestVisibleAt: "2026-11-28T12:00:00.000Z", completeHistory: false,
      note: "只覆盖本地已经保存且能够可靠理解的记录，不代表供应商账单。" },
    dateUnknownCount: 22,
    dateUnknownCost: metric("estimated_cost", "日期未知记录估算费用", 0.74, "partial", {
      source: "legacyCall", note: "旧记录估算，非实扣；不分配给任何日期。" }),
    historical: [metric("responses", "全时间历史累计响应", 128, "ok", { source: "legacyCall", note: "包含日期未知的旧调用。" })],
    selectedResponses: [
      metric("responses", "已记录模型响应", 128, "ok", { note: "有效响应总数；无比例分母。" }),
      metric("input_tokens", "已记录输入 token", 90123, "partial", { knownCount: 106, unknownCount: 22 }),
      metric("output_tokens", "已记录输出 token", 12045),
      metric("estimated_cost", "已记录估算费用", 12.3456, "partial", { note: "旧记录估算，非实扣；不含未知失败费用。" }),
      metric("response_ms", "已返回响应平均耗时", 2345.67, "ok", { numerator: 246800, denominator: 106,
        note: "服务端已按合法成功响应计算；不含失败与退避。" }),
    ],
    recorded: [
      metric("generation_ms", "已记录完整生成耗时", null, "unrecorded", { note: "历史记录没有完整生成起止。" }),
      metric("content_retries", "内容重试次数", 3, "partial", { knownCount: 46, unknownCount: null }),
      metric("first_pass_rate", "修复记录一次通过率", 66.6667, "ok", { numerator: 4, denominator: 6,
        note: "程序修补后的记录一次通过率，不是艺术质量。" }),
      metric("network_retries", "网络重试次数", null, "unrecorded", { note: "旧版本没有网络链字段。" }),
      metric("fallback_shots", "实际保底镜头数", 2, "partial", { numerator: 2, denominator: 80 }),
      metric("author_saves", "已记录作者内容保存", 7),
      metric("author_handles", "已记录处理", 5), metric("author_deletes", "已记录删除", 2),
      metric("author_approvals", "已记录审核确认", 8),
    ],
    legacy: [metric("first_pass_rate", "旧摘要的一次通过率", null, "unknown", {
      source: "legacySummary", note: "旧摘要字段含义无法可靠确认，不能按零次计算。" })],
    current: [
      metric("needs_human", "当前待人工处理镜头", 4, "partial", { source: "current", numerator: 4, denominator: 120,
        note: "当前正式快照；另有一集无法读取。" }),
      metric("approval_rate", "当前有效审核进度", null, "empty", { source: "current", numerator: 0, denominator: 0,
        note: "分母为零时不计算比例。" }),
      metric("planned_episodes", "当前计划剧集", null, "unavailable", { source: "current", note: "当前索引损坏，不能将缺失值当成零集。" }),
    ],
    groups: [
      { dimension: "node", name: "n1 · 章节理解", metrics: [metric("responses", "响应", 22)] },
      { dimension: "node", name: "n4 · 剧本化", metrics: [metric("responses", "响应", 42)] },
      { dimension: "node", name: "n5 · 分镜拆解", metrics: [metric("responses", "响应", 64)] },
      { dimension: "model", name: "DeepSeek 中文长上下文模型", metrics: [metric("estimated_cost", "估算费用", 8.7654)] },
      { dimension: "model", name: "通义千问结构校订模型", metrics: [metric("estimated_cost", "估算费用", 3.5802)] },
    ],
    trend: dates.map((date, index) => ({ date, unknownProjectCount: index === 5 ? 1 : index === 6 ? 2 : 0,
      responses: metric("responses", "响应", responses[index], index === 5 ? "partial" : "ok"),
      estimatedCost: metric("estimated_cost", "估算费用", costs[index], index === 5 ? "partial" : "ok") })),
    unavailableProjects: [{ projectId: "workshop", reason: "busy", message: "作品正在生成或保存，请稍后刷新" }],
    partialProjects: [{ projectId: "tide", reason: "unreadable", message: "第 3 集产物损坏；历史调用仍可读，当前快照不可用。" }],
    example: { projectId: "example", state: "ok", reason: null, message: "内置示例单独展示，不进入真实作品汇总。",
      current: [metric("omitted_episodes", "示例未收录剧集", 9, "ok", { source: "example" }),
        metric("needs_human", "示例当前待人工处理镜头", 0, "ok", { source: "example", numerator: 0, denominator: 29 })] },
  };
}

function unknownWorks(request: DashboardRequest): DashboardResponse {
  const data = works(request);
  data.state = "unknown";
  data.reason = "unreadable";
  data.message = "部分历史记录损坏，字段含义无法可靠确认；当前快照暂不可读。";
  data.selectedResponses = data.selectedResponses.map(item => ({ ...item, state: "unknown", value: null,
    numerator: null, denominator: null, unknownCount: null, note: "损坏记录无法确认该值，不按零处理。" }));
  data.current = data.current.map(item => ({ ...item, state: "unavailable", value: null, numerator: null, denominator: null,
    note: "当前正式产物不可读，暂不显示数量或比例。" }));
  data.trend = data.trend.map(day => ({ ...day,
    responses: { ...day.responses, state: "unknown", value: null }, estimatedCost: { ...day.estimatedCost, state: "unknown", value: null } }));
  data.dateUnknownCount = null;
  data.dateUnknownCost = { ...data.dateUnknownCost, state: "unknown", value: null, note: "无法核实日期未知记录的数量与费用。" };
  return data;
}

function emptyWorks(request: DashboardRequest): DashboardResponse {
  const data = works(request);
  data.state = "empty";
  data.reason = null;
  data.message = "所选时间范围没有样本；可靠的零次与零元照常保留。";
  data.selectedResponses = [metric("responses", "已记录模型响应", 0, "empty"),
    metric("input_tokens", "已记录输入 token", 0, "empty"), metric("output_tokens", "已记录输出 token", 0, "empty"),
    metric("estimated_cost", "已记录估算费用", 0, "empty"),
    metric("response_ms", "已返回响应平均耗时", null, "empty", { numerator: 0, denominator: 0, note: "零个有效响应，不计算平均耗时。" })];
  data.recorded = data.recorded.map(item => ({ ...item, state: "empty", value: item.unit === "ms" || item.unit === "percent" ? null : 0 }));
  data.legacy = [];
  data.current = data.current.map(item => ({ ...item, state: "empty", value: item.unit === "percent" ? null : 0, numerator: 0, denominator: 0 }));
  data.groups = [];
  data.trend = [];
  data.example = null;
  data.dateUnknownCount = null;
  data.dateUnknownCost = { ...data.dateUnknownCost, state: "unknown", value: null };
  data.unavailableProjects = [];
  data.partialProjects = [];
  return data;
}

function evaluation(): EvaluationDashboard {
  return { state: "ok", reason: null, message: null, schemaVersion: 1,
    sources: [{ sha256: "abcdef1234567890abcdef1234567890", sizeBytes: 2048 }],
    groups: [{ identity: { datasetName: "小说改编冻结评测集", datasetVersion: "v1", datasetFingerprint: "dataset-fingerprint-1234567890",
      node: "n5", rubricVersion: 2, rubricFingerprint: "rubric-fingerprint-1234567890", experiment: "拆节点与一次生成对照实验",
      configVersion: "config-v3", repeat: 1, judgeModel: "独立评分模型", dataDate: "2026-11-26", annotationSource: "ai_assisted" },
    variant: "baseline", judgeNode: "judge", calibrationKind: "label_agreement", sampleCount: 12,
    rubricVersionLabel: "评分卡 v2 · 已冻结", unknownReasons: {},
    limitations: ["AI 助手代标注，非作者本人评分。", "本组仅一次重复且样本量小，只作实验线索。"],
    sourceSha256s: ["abcdef1234567890abcdef1234567890"],
    program: [metric("shots_in_target", "目标镜数范围", 75, "ok", { source: "evaluation", numerator: 9, denominator: 12, unit: "percent" }),
      metric("duration_in_target", "目标时长范围", 66.6667, "partial", { source: "evaluation", numerator: 8, denominator: 12, unit: "percent" })],
    judge: [metric("drawable", "可绘制性评委均分", 4.25, "partial", { source: "evaluation", knownCount: 10, unknownCount: 2,
      unit: "score", note: "无效评分已排除，不当作零分。" })],
    exact: [metric("accuracy", "人工与评委完全一致率", null, "unknown", { source: "evaluation", unit: "percent",
      note: "尚无可靠的人工配对结果。" })],
    withinOne: [metric("accuracy", "人工与评委相差不超过 1 分", null, "unknown", { source: "evaluation", unit: "percent",
      note: "尚无可靠的人工配对结果。" })] }] };
}

export const fixtureDashboard: DashboardAPI = {
  async getDashboard(request) {
    if (scenario === "failure") return { ok: false, issues: [{ code: "dashboard_unavailable", where: "getDashboard",
      message: "开发夹具模拟：看板读取失败，请稍后重试。" }] };
    const data = scenario === "unknown" ? unknownWorks(request) : scenario === "empty" ? emptyWorks(request) : works(request);
    return { ok: true, data: structuredClone(data) };
  },
  async getEvaluationDashboard() {
    if (scenario === "failure") return { ok: false, issues: [{ code: "dashboard_unavailable", where: "getEvaluationDashboard",
      message: "开发夹具模拟：评测数据不可用。" }] };
    return { ok: true, data: structuredClone(evaluation()) };
  },
};
