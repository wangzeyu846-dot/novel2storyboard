/** 日趋势固定为同一请求基准下的北京时间近七天。range 选择主卡的统计范围。 */
export type DashboardScope = "project" | "all";
export type DashboardRange = "all" | "last7Days";
export type DashboardRequest =
  | { scope: "all"; range: DashboardRange; projectId?: never }
  | { scope: "project"; range: DashboardRange; projectId: string };

export type DashboardMetricState = "ok" | "empty" | "unrecorded" | "unknown" | "partial" | "unavailable";
export type DashboardUnit = "count" | "token" | "yuan" | "ms" | "percent" | "score" | "shot" | "episode";
export type DashboardSource = "recorded" | "legacyCall" | "legacySummary" | "history" | "current" | "example" | "evaluation";
export type DashboardReason = "busy" | "not_found" | "unreadable" | "unsafe" | "changed"
  | "too_large" | "recovery_required" | "invalid_index" | "evaluation_unavailable";
export type DashboardErrorCode = "invalid_parameter" | "unauthorized" | "dashboard_unavailable" | "http_error" | "storage_error";

export type DashboardMetricKey =
  | "responses" | "input_tokens" | "output_tokens" | "estimated_cost" | "response_ms" | "generation_ms"
  | "content_retries" | "content_retry_rate" | "first_pass_rate" | "network_retries" | "network_retry_rate" | "logical_ms"
  | "fallback_shots" | "fallback_shot_rate" | "fallback_generation_rate"
  | "author_saves" | "author_handles" | "author_deletes" | "author_approvals" | "author_reopens" | "author_rejected" | "author_unknown"
  | "planned_episodes" | "generated_episodes" | "ungenerated_episodes" | "unknown_episodes" | "approved_episodes" | "approval_rate"
  | "needs_human" | "needs_human_rate" | "omitted_episodes"
  | "generation_retry_rate" | "generation_first_pass_rate" | "paragraph_coverage" | "quote_found_ratio" | "inferred_ratio"
  | "episode_chars_in_target" | "core_points_dropped" | "verbatim_line_ratio" | "dialogue_chars_in_target"
  | "duration_in_target" | "shots_in_target" | "padded_shot_ratio"
  | "accuracy" | "completeness" | "basis_honesty" | "selection" | "hook_concrete" | "hook_boundary" | "synopsis_facts"
  | "faithful" | "playable" | "narration" | "one_beat" | "drawable";

export interface DashboardMetric {
  key: DashboardMetricKey;
  label: string;
  state: DashboardMetricState;
  /** 服务端计算的展示值。百分比已乘 100；任何指标的分母为 0 时，value 都为 null。 */
  value: number | null;
  numerator: number | null;
  denominator: number | null;
  unit: DashboardUnit;
  source: DashboardSource;
  knownCount: number | null;
  /** null 表示无法核实未知数量。评测指标中为已排除的样本数。 */
  unknownCount: number | null;
  note: string;
}

export interface DashboardCoverage {
  projectCount: number | null;
  availableProjects: number | null;
  unavailableProjects: number | null;
  invalidRecords: number | null;
  gapEvents: number | null;
  simulatedResponses: number | null;
  unknownSourceResponses: number | null;
  datedResponses: number | null;
  earliestVisibleAt: string | null;
  latestVisibleAt: string | null;
  completeHistory: boolean;
  note: string;
}

export interface DashboardGroup {
  dimension: "node" | "model" | "origin";
  name: string;
  metrics: DashboardMetric[];
}

export interface DashboardDay {
  /** 北京时间自然日。 */
  date: string;
  /** 记录范围内、当天无缺口的作品在空日计 0；其余无法核验的作品计入此数。 */
  unknownProjectCount: number;
  responses: DashboardMetric;
  estimatedCost: DashboardMetric;
}

export interface DashboardProjectIssue {
  projectId: string;
  reason: DashboardReason;
  message: string;
}

export interface DashboardExample {
  projectId: string;
  state: DashboardMetricState;
  reason: DashboardReason | null;
  message: string | null;
  current: DashboardMetric[];
}

export interface DashboardResponse {
  scope: DashboardScope;
  range: DashboardRange;
  projectId: string | null;
  isExample: boolean;
  capturedAt: string;
  /** 最早可见的生产记录时间，历史实际启用时间可以更早。 */
  recordingSince: string | null;
  state: DashboardMetricState;
  reason: DashboardReason | null;
  message: string | null;
  coverage: DashboardCoverage;
  /** 全部时间保留这些响应，按日期筛选时单列并将受影响指标标为 partial。 */
  dateUnknownCount: number | null;
  dateUnknownCost: DashboardMetric;
  /** 全时间历史累计，日期未知的旧记录仍在适用历史指标内。 */
  historical: DashboardMetric[];
  /** 依请求范围计算的响应、用量、费用及耗时。 */
  selectedResponses: DashboardMetric[];
  recorded: DashboardMetric[];
  legacy: DashboardMetric[];
  current: DashboardMetric[];
  groups: DashboardGroup[];
  trend: DashboardDay[];
  /** busy 表示作品正在生成或保存，请稍后刷新；超限的作品使用 too_large。 */
  unavailableProjects: DashboardProjectIssue[];
  partialProjects: DashboardProjectIssue[];
  /** 全部汇总时单列示例，示例不进入真实作品的统计。 */
  example: DashboardExample | null;
}

export type DashboardEvaluationVariant = "frozen" | "rubric_v2" | "rubric_v2_repeat" | "n3_v4" | "n3_v5" | "pipeline" | "baseline";
export type DashboardJudgeNode = "judge" | "judge_cross";
export type DashboardCalibrationKind = "label_agreement" | "judge_repeat";

export interface DashboardEvaluationIdentity {
  datasetName: string | null;
  datasetVersion: string | null;
  datasetFingerprint: string | null;
  node: "n1" | "n2" | "n3" | "n4" | "n5" | null;
  rubricVersion: number | null;
  rubricFingerprint: string | null;
  experiment: string | null;
  configVersion: string | null;
  repeat: number | null;
  judgeModel: string | null;
  dataDate: string | null;
  annotationSource: "author" | "ai_assisted" | null;
}

export type DashboardUnknownField = keyof DashboardEvaluationIdentity | "sampleCount";

export interface DashboardEvaluationGroup {
  identity: DashboardEvaluationIdentity;
  variant: DashboardEvaluationVariant | null;
  judgeNode: DashboardJudgeNode | null;
  calibrationKind: DashboardCalibrationKind | null;
  sampleCount: number | null;
  rubricVersionLabel: string;
  unknownReasons: Partial<Record<DashboardUnknownField, string>>;
  limitations: string[];
  sourceSha256s: string[];
  program: DashboardMetric[];
  /** 全部样本被排除时保留 partial、0/0、空值和“有效样本为 0”的说明。 */
  judge: DashboardMetric[];
  exact: DashboardMetric[];
  withinOne: DashboardMetric[];
}

export interface DashboardEvaluationSource {
  sha256: string;
  sizeBytes: number;
}

export interface EvaluationDashboard {
  state: "ok" | "unavailable";
  reason: DashboardReason | null;
  message: string | null;
  schemaVersion: 1 | null;
  sources: DashboardEvaluationSource[];
  groups: DashboardEvaluationGroup[];
}
