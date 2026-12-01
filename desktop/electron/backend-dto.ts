import { exportPreview, preparedExport } from "./export-dto.js";
import { evaluationReport } from "./report-dto.js";
import { parseDashboardIssues, parseDashboardResponse, parseEvaluationDashboard } from "./dashboard-dto.js";
import type { Issue, JobStreamMessage } from "../shared/contracts.js";
import { availableEpisodeSnapshot, episodeSnapshot, reviewSnapshot, scriptSnapshot, sourceSnapshot } from "./backend-read-dto.js";
import { array, bool, count, identifier, invalid, issues, nullable, number, object, oneOf, pair, positive, positiveCount, record, safeMessage, strings, text, type Decoder } from "./dto-schema.js";

const parameters = object({
  durationSec: pair(positive), shots: pair(positiveCount), aspectRatio: oneOf("9:16", "16:9"), styleNote: text, maxCostPerRun: positive,
});
const preview = object({
  previewId: identifier, displayName: nullable(text), chapterCount: count, paragraphCount: count, charCount: count,
  chapters: array(object({ chapter: count, title: text, paragraphCount: count, charCount: count })),
});
const summary = object({
  projectId: identifier, name: text, isExample: bool, readOnly: bool, chapterCount: count, episodeCount: nullable(count),
  stage: oneOf("new", "running", "review1", "review2", "done", "failed"), stageLabel: text,
  spentYuan: nullable(number), costSource: oneOf("recorded", "unavailable"), updatedAt: text,
});
const unitStates = ["pending", "running", "done", "awaiting_review", "approved", "failed"];
const overview = object({
  project: summary, parameters,
  steps: array(object({
    id: oneOf("n1", "n2", "n3", "review1", "n4", "n5", "review2"), label: text,
    status: oneOf(...unitStates, "mixed"), unitKeys: strings, warningCount: count, degradedCount: count, staleCount: count,
  })),
  units: array(object({
    key: text, label: text, status: oneOf(...unitStates), statusLabel: text,
    staleReason: nullable(text), degraded: bool, warnings: strings, failure: nullable(text),
  })),
  activeJobId: nullable(identifier), canRun: bool, canEditParameters: bool, blockedIssues: issues,
});
const run = object({ action: oneOf("run") });
const artifactKey: Decoder = value => typeof value === "string" && /^(?:n1\/ch[0-9]+|n2\/bible_draft|n3\/plan_draft|n[45]\/E[0-9]+)$/.test(value) ? value : invalid();
const rerun = object({ action: oneOf("rerun"), key: artifactKey });
const request: Decoder = value => record(value).action === "run" ? run(value) : rerun(value);
const quote = object({
  quoteId: identifier, projectId: identifier, request, scope: oneOf("review1", "review2", "unit", "none"), calls: count, maxCalls: count,
  expectedCostYuan: number, maxCostYuan: number, runLimitYuan: positive,
  lines: array(object({
    node: oneOf("n1", "n2", "n3", "n4", "n5"), label: text, model: text, calls: count, maxCalls: count,
    expectedCostYuan: number, maxCostYuan: number,
  })),
  detail: text, humanChanges: strings, canStart: bool, blockedIssues: issues,
});
const stoppedAt: Decoder = value => typeof value === "string" && ["cost", "review1", "review2", "done", "cancelled"].includes(value) ? value : artifactKey(value);
const job = object({
  jobId: identifier, projectId: identifier, action: oneOf("run", "rerun"),
  state: oneOf("starting", "running", "stop_requested", "cancelled", "finished", "failed", "interrupted"),
  currentKey: nullable(artifactKey), lastSeq: count, ran: array(artifactKey), skipped: array(artifactKey), spentYuan: number,
  stoppedAt: nullable(stoppedAt), message: safeMessage, issues,
});
const decoders: Record<string, Decoder> = {
  getExportPreview: exportPreview, prepareExport: preparedExport, getEvaluationReport: evaluationReport,
  getDashboard: parseDashboardResponse, getEvaluationDashboard: parseEvaluationDashboard,
  getProjectDefaults: parameters, listProjects: array(summary),
  selectNovelFile: nullable(preview), previewNovelFile: preview, previewNovelText: preview,
  createProject: summary, getProjectParameters: parameters, updateProjectParameters: parameters,
  removeProjectFromShelf: object({ removed: bool, message: oneOf("文件仍保留在应用数据目录。") }),
  getProjectOverview: overview, getProjectSource: sourceSnapshot, getReview1Snapshot: reviewSnapshot,
  getEpisodeSnapshot: episodeSnapshot, getScriptSnapshot: scriptSnapshot, openExampleProject: overview,
  editReview1: reviewSnapshot, approveReview1: overview,
  editEpisodeShot: availableEpisodeSnapshot, markShotHandled: availableEpisodeSnapshot,
  deleteEpisodeShot: availableEpisodeSnapshot, approveEpisode: availableEpisodeSnapshot,
  estimateProject: quote, startProjectJob: job, getJob: job, stopJob: job,
  keepArtifact: object({ warnings: strings }),
};

export function parseBackendData(operation: string, raw: unknown): unknown {
  if (!Object.hasOwn(decoders, operation)) return invalid();
  return decoders[operation](raw);
}

export function parseBackendIssues(raw: unknown, operation?: string): Issue[] {
  if (operation === "getDashboard" || operation === "getEvaluationDashboard") return parseDashboardIssues(raw);
  const parsed = issues(record(raw).issues) as Issue[];
  if (!parsed.length) return invalid();
  return parsed;
}

const eventMessage = object({ kind: oneOf("event"), event: object({
  jobId: identifier, seq: positiveCount, type: oneOf("start", "done", "stop_requested", "finished", "failed", "cancelled"), snapshot: job,
}) });
const snapshotMessage = object({ kind: oneOf("snapshot"), snapshot: job });

export function parseJobStream(raw: unknown, jobId: string): JobStreamMessage {
  const input = record(raw);
  if (input.kind === "error") return { kind: "error", issues: parseBackendIssues(input) };
  const decoded = (input.kind === "event" ? eventMessage(input) : snapshotMessage(input)) as JobStreamMessage;
  if (decoded.kind === "event") {
    const event = decoded.event;
    if (event.jobId !== jobId || event.snapshot.jobId !== jobId || event.seq !== event.snapshot.lastSeq) return invalid();
  } else if (decoded.kind === "snapshot" && decoded.snapshot.jobId !== jobId) return invalid();
  return decoded;
}
