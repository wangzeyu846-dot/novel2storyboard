import type {
  DashboardCoverage, DashboardDay, DashboardEvaluationGroup, DashboardEvaluationIdentity,
  DashboardEvaluationSource, DashboardExample, DashboardGroup, DashboardIssue, DashboardMetric,
  DashboardProjectIssue, DashboardResponse, EvaluationDashboard,
} from "../shared/contracts.js";
import {
  array, bool, count, exactObject, invalid, issueWhere, nullable, number, oneOf, positiveCount,
  record, safeMessage, type Decoder,
} from "./dto-schema.js";

function plainRecord(value: unknown): Record<string, unknown> {
  const input = record(value);
  const prototype = Object.getPrototypeOf(input);
  return prototype === null || prototype === Object.prototype ? input : invalid();
}

function requiredObject<T>(shape: Record<keyof T, Decoder>): Decoder {
  const decode = exactObject(shape);
  const fields = Object.keys(shape);
  return value => {
    const input = plainRecord(value);
    if (fields.some(key => !Object.hasOwn(input, key))) return invalid();
    return decode(input);
  };
}

const pattern = (expression: RegExp): Decoder => value =>
  typeof value === "string" && expression.test(value) ? value : invalid();
const exampleId = "example-webnovel";
const uuid = pattern(/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/);
const projectId: Decoder = value => value === exampleId ? value : uuid(value);
const sha256 = pattern(/^[0-9a-f]{64}$/);
const credentialPrefix = /^(?:sk[-_]|ghp_|github_pat_|akia|xox|aiza|eyj)/i;
const safeLabel = (expression: RegExp): Decoder => value =>
  typeof value === "string" && expression.test(value) && !credentialPrefix.test(value) ? value : invalid();
const evaluationLabel = safeLabel(/^[\p{Script=Han}A-Za-z0-9][\p{Script=Han}A-Za-z0-9_.-]{0,63}$/u);
const modelName = safeLabel(/^[a-z0-9.-]{1,64}$/);
const date: Decoder = value => {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000")) return invalid();
  const instant = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(instant.getTime()) && instant.toISOString().slice(0, 10) === value ? value : invalid();
};
const timestamp: Decoder = value => {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)) return invalid();
  date(value.slice(0, 10));
  return value;
};

const metricKey = oneOf(
  "responses", "input_tokens", "output_tokens", "estimated_cost", "response_ms", "generation_ms",
  "content_retries", "content_retry_rate", "first_pass_rate", "network_retries", "network_retry_rate", "logical_ms",
  "fallback_shots", "fallback_shot_rate", "fallback_generation_rate",
  "author_saves", "author_handles", "author_deletes", "author_approvals", "author_reopens", "author_rejected", "author_unknown",
  "planned_episodes", "generated_episodes", "ungenerated_episodes", "unknown_episodes", "approved_episodes", "approval_rate",
  "needs_human", "needs_human_rate", "omitted_episodes",
  "generation_retry_rate", "generation_first_pass_rate", "paragraph_coverage", "quote_found_ratio", "inferred_ratio",
  "episode_chars_in_target", "core_points_dropped", "verbatim_line_ratio", "dialogue_chars_in_target",
  "duration_in_target", "shots_in_target", "padded_shot_ratio",
  "accuracy", "completeness", "basis_honesty", "selection", "hook_concrete", "hook_boundary", "synopsis_facts",
  "faithful", "playable", "narration", "one_beat", "drawable",
);
const metricState = oneOf("ok", "empty", "unrecorded", "unknown", "partial", "unavailable");
const unit = oneOf("count", "token", "yuan", "ms", "percent", "score", "shot", "episode");
const source = oneOf("recorded", "legacyCall", "legacySummary", "history", "current", "example", "evaluation");
const reason = oneOf("busy", "not_found", "unreadable", "unsafe", "changed", "too_large", "recovery_required", "invalid_index", "evaluation_unavailable");
const scope = oneOf("project", "all");
const range = oneOf("all", "last7Days");
const nullableCount = nullable(count);
const nullableNumber = nullable(number);
const nullableTimestamp = nullable(timestamp);

const metricShape = requiredObject<DashboardMetric>({
  key: metricKey, label: safeMessage, state: metricState, value: nullableNumber, numerator: nullableNumber,
  denominator: nullableNumber, unit, source, knownCount: nullableCount, unknownCount: nullableCount, note: safeMessage,
});
const metric: Decoder = value => {
  const result = metricShape(value) as DashboardMetric;
  return result.denominator === 0 && result.value !== null ? invalid() : result;
};
const metrics = array(metric);
const metricFor = (key: DashboardMetric["key"]): Decoder => value => {
  const result = metric(value) as DashboardMetric;
  return result.key === key ? result : invalid();
};
const estimatedCost = metricFor("estimated_cost");
const coverage = requiredObject<DashboardCoverage>({
  projectCount: nullableCount, availableProjects: nullableCount, unavailableProjects: nullableCount,
  invalidRecords: nullableCount, gapEvents: nullableCount, simulatedResponses: nullableCount,
  unknownSourceResponses: nullableCount, datedResponses: nullableCount,
  earliestVisibleAt: nullableTimestamp, latestVisibleAt: nullableTimestamp, completeHistory: bool, note: safeMessage,
});
const groupName = {
  node: oneOf("n0", "n1", "n2", "n3", "n4", "n5", "n6", "unknown"),
  origin: oneOf("real", "legacy_unknown", "unknown"),
  model: modelName,
};
const group: Decoder = value => {
  const dimension = plainRecord(value).dimension;
  if (typeof dimension !== "string" || !Object.hasOwn(groupName, dimension)) return invalid();
  return requiredObject<DashboardGroup>({
    dimension: oneOf(dimension), name: groupName[dimension as DashboardGroup["dimension"]], metrics,
  })(value);
};
const day = requiredObject<DashboardDay>({
  date, unknownProjectCount: count, responses: metricFor("responses"), estimatedCost,
});
const projectIssue = requiredObject<DashboardProjectIssue>({ projectId, reason, message: safeMessage });
const possibleProblem = { reason: nullable(reason), message: nullable(safeMessage) };
const example = requiredObject<DashboardExample>({
  projectId: oneOf(exampleId), state: metricState, ...possibleProblem, current: metrics,
});
const dashboard = requiredObject<DashboardResponse>({
  scope, range, projectId: nullable(projectId), isExample: bool, capturedAt: timestamp,
  recordingSince: nullableTimestamp, state: metricState, ...possibleProblem, coverage, dateUnknownCount: nullableCount,
  dateUnknownCost: estimatedCost, historical: metrics, selectedResponses: metrics, recorded: metrics, legacy: metrics,
  current: metrics, groups: array(group), trend: array(day), unavailableProjects: array(projectIssue),
  partialProjects: array(projectIssue), example: nullable(example),
});

export function parseDashboardResponse(value: unknown): DashboardResponse {
  const result = dashboard(value) as DashboardResponse;
  if (result.scope === "all" ? result.projectId !== null || result.isExample
    : result.projectId === null || result.example !== null || result.isExample !== (result.projectId === exampleId)) return invalid();
  return result;
}

const identityShape: Record<keyof DashboardEvaluationIdentity, Decoder> = {
  datasetName: nullable(evaluationLabel), datasetVersion: nullable(evaluationLabel), datasetFingerprint: nullable(sha256),
  node: nullable(oneOf("n1", "n2", "n3", "n4", "n5")), rubricVersion: nullable(positiveCount), rubricFingerprint: nullable(sha256),
  experiment: nullable(evaluationLabel), configVersion: nullable(evaluationLabel), repeat: nullable(positiveCount),
  judgeModel: nullable(evaluationLabel), dataDate: nullable(date), annotationSource: nullable(oneOf("author", "ai_assisted")),
};
const unknownReasons: Decoder = value => {
  const fields = Object.entries(plainRecord(value));
  if (fields.some(([key]) => key !== "sampleCount" && !Object.hasOwn(identityShape, key))) return invalid();
  return Object.fromEntries(fields.map(([key, message]) => [key, safeMessage(message)]));
};
const evaluationGroup = requiredObject<DashboardEvaluationGroup>({
  identity: requiredObject<DashboardEvaluationIdentity>(identityShape),
  variant: nullable(oneOf("frozen", "rubric_v2", "rubric_v2_repeat", "n3_v4", "n3_v5", "pipeline", "baseline")),
  judgeNode: nullable(oneOf("judge", "judge_cross")), calibrationKind: nullable(oneOf("label_agreement", "judge_repeat")),
  sampleCount: nullableCount, rubricVersionLabel: safeMessage, unknownReasons, limitations: array(safeMessage), sourceSha256s: array(sha256),
  program: metrics, judge: metrics, exact: metrics, withinOne: metrics,
});
const evaluationSource = requiredObject<DashboardEvaluationSource>({ sha256, sizeBytes: count });
const evaluation = requiredObject<EvaluationDashboard>({
  state: oneOf("ok", "unavailable"), ...possibleProblem,
  schemaVersion: nullable(value => value === 1 ? value : invalid()),
  sources: array(evaluationSource), groups: array(evaluationGroup),
});

export function parseEvaluationDashboard(value: unknown): EvaluationDashboard {
  const result = evaluation(value) as EvaluationDashboard;
  if (result.state === "unavailable") {
    return result.schemaVersion === null && result.reason !== null && result.message !== null
      && result.sources.length === 0 && result.groups.length === 0 ? result : invalid();
  }
  if (result.schemaVersion !== 1 || result.reason !== null || result.message !== null) return invalid();
  const sources = new Set(result.sources.map(item => item.sha256));
  if (sources.size !== result.sources.length) return invalid();
  for (const item of result.groups) {
    const references = new Set(item.sourceSha256s);
    if (!references.size || references.size !== item.sourceSha256s.length
      || item.sourceSha256s.some(digest => !sources.has(digest))) return invalid();
  }
  return result;
}

const issue = requiredObject<DashboardIssue>({
  code: oneOf("invalid_parameter", "unauthorized", "dashboard_unavailable", "http_error", "storage_error"),
  where: issueWhere, message: safeMessage,
});
const dashboardIssues = requiredObject<{ issues: DashboardIssue[] }>({ issues: array(issue) });

export function parseDashboardIssues(value: unknown): DashboardIssue[] {
  const result = dashboardIssues(value) as { issues: DashboardIssue[] };
  return result.issues.length ? result.issues : invalid();
}
