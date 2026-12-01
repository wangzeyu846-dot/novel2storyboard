import type { EpisodeSnapshot, Review1Snapshot, ScriptSnapshot, SourceSnapshot } from "./read-models.js";
import type { Review1Change, Review1Target } from "./review1-models.js";
import type { Review2Target, ShotEditValues } from "./review2-models.js";
import type { ExportSelection, ExportRequest, ExportPreview, ExportResult, RevealExportResult } from "./export-models.js";
import type { EvaluationReport } from "./report-models.js";
import type { DashboardErrorCode, DashboardRequest, DashboardResponse, EvaluationDashboard } from "./dashboard-models.js";
export type { AvailableEpisode, AvailableScript, EpisodeSnapshot, Review1Snapshot, ScriptSnapshot, ShotCard, SourceSnapshot } from "./read-models.js";
export type { Review1Change, Review1Target, Review1DecisionStatus } from "./review1-models.js";
export type { Review2Target, Review2Field, ShotEditValues } from "./review2-models.js";
export type { ExportFormat, ExportSelection, ExportEpisodeOption, ExportRequest, ExportPreview, ExportResult, RevealExportResult, ExportShot, ExportScene, ExportEpisode, ExportDocument, PreparedExport } from "./export-models.js";
export type { ReportInline, ReportBlock, EvaluationReport } from "./report-models.js";
export type * from "./dashboard-models.js";

/** 所有对外字段使用 camelCase；枚举值和产物键保持流水线既有定义。 */
export type BackendState = "starting" | "connected" | "failed" | "stopped";
export interface BackendStatus { state: BackendState; message: string }
export type SecretProvider = "deepseek" | "qwen";
export interface SecretStatus { configured: boolean; lastFour: string }
export type SecretResult = { ok: true; status: SecretStatus } | { ok: false; message: string };
export type Theme = "system" | "light" | "dark";
export type AppearanceResult = { ok: true; theme: Theme } | { ok: false; message: string };
/** M0 已实现的能力。任务 1 只冻结 M1 合同，preload 在任务 5 接通新方法。 */
export interface M0API {
  getBackendStatus(): Promise<BackendStatus>;
  saveSecret(provider: SecretProvider, value: string): Promise<SecretStatus>;
  removeSecret(provider: SecretProvider): Promise<SecretStatus>;
  getSecretStatus(provider: SecretProvider): Promise<SecretStatus>;
  getAppearance(): Promise<Theme>;
  setAppearance(theme: Theme): Promise<Theme>;
}

export type ApiResult<T> = { ok: true; data: T } | { ok: false; issues: Issue[] };
export interface Issue {
  code: string;
  /** 产物内部位置（字段名也用 camelCase），并非快照 JSON 的直接访问路径。 */
  where: string;
  message: string;
  /** 旧问题可缺省；null 表示没有可靠审核位置，页面不得反解 message 猜编号。 */
  target?: Review1Target | Review2Target | null;
}
export interface AdaptationParameters {
  durationSec: [number, number];
  shots: [number, number];
  aspectRatio: "9:16" | "16:9";
  /** M1 保存此说明，M6 才用于生成。 */
  styleNote: string;
  /** 本次作业的估算费用上限，单位元；最终一次请求可能使实际记录超过上限。 */
  maxCostPerRun: number;
}
export interface ChapterPreview {
  chapter: number; title: string; paragraphCount: number; charCount: number;
}
export interface ImportPreview {
  previewId: string;
  displayName: string | null;
  chapterCount: number;
  paragraphCount: number;
  charCount: number;
  chapters: ChapterPreview[];
}
export interface CreateProjectInput {
  name: string; previewId: string; parameters: AdaptationParameters;
}
export type ProjectStage = "new" | "running" | "review1" | "review2" | "done" | "failed";
export interface ProjectSummary {
  projectId: string;
  name: string;
  isExample: boolean;
  readOnly: boolean;
  chapterCount: number;
  episodeCount: number | null;
  stage: ProjectStage;
  stageLabel: string;
  spentYuan: number | null;
  costSource: "recorded" | "unavailable";
  /** ISO 8601 时间。 */
  updatedAt: string;
}
export interface RemovalResult {
  /** 重复移除为 false；不删除原文或产物。 */
  removed: boolean;
  message: "文件仍保留在应用数据目录。";
}
export type UnitStatus = "pending" | "running" | "done" | "awaiting_review" | "approved" | "failed";
export interface UnitSnapshot {
  key: string; label: string; status: UnitStatus; statusLabel: string;
  staleReason: string | null; degraded: boolean; warnings: string[]; failure: string | null;
}
export interface PipelineStep {
  id: "n1" | "n2" | "n3" | "review1" | "n4" | "n5" | "review2";
  label: string; status: UnitStatus | "mixed"; unitKeys: string[];
  warningCount: number; degradedCount: number; staleCount: number;
}
export interface ProjectOverview {
  project: ProjectSummary;
  parameters: AdaptationParameters;
  steps: PipelineStep[];
  units: UnitSnapshot[];
  activeJobId: string | null;
  canRun: boolean;
  canEditParameters: boolean;
  blockedIssues: Issue[];
}
export type QuoteRequest = { action: "run" } | { action: "rerun"; key: string };
export interface QuoteLine {
  node: "n1" | "n2" | "n3" | "n4" | "n5";
  label: string; model: string; calls: number; maxCalls: number;
  expectedCostYuan: number; maxCostYuan: number;
}
export interface CostQuote {
  quoteId: string;
  projectId: string;
  request: QuoteRequest;
  /** 首次为 review1，只含 N1、N2、N3；金额由核心 estimate_cost 给出。 */
  scope: "review1" | "review2" | "unit" | "none";
  calls: number;
  /** 包含内容修复次数，不包含网络重试。 */
  maxCalls: number;
  expectedCostYuan: number;
  maxCostYuan: number;
  runLimitYuan: number;
  lines: QuoteLine[];
  detail: string;
  /**
   * M3 任务 4 实现：镜头项由服务端显示为“第 N 场 · 镜 NN”，删除项带“（已删除）”。
   * 当前项按当前场数组序号和镜头 order；删除项按 pristine 的原序号和 order。
   * 多集加中文集号前缀；不能可靠定位时给整集提示。页面直接展示，不解析标签猜 ID。
   */
  humanChanges: string[];
  canStart: boolean;
  blockedIssues: Issue[];
}
export interface StartJobInput {
  projectId: string; quoteId: string;
  /** 同一次确认重用此标识；超时不能换新标识重复启动。 */
  requestId: string;
  /** 仅在已明确确认报价中的人工修改覆盖清单时为 true。 */
  force: boolean;
}
export type JobState = "starting" | "running" | "stop_requested" | "cancelled" |
  "finished" | "failed" | "interrupted";
export interface JobSnapshot {
  jobId: string; projectId: string; action: "run" | "rerun"; state: JobState;
  currentKey: string | null; lastSeq: number; ran: string[]; skipped: string[];
  spentYuan: number;
  /** 流水线停点，如 review1、review2 或 cancelled；不是时间戳。 */
  stoppedAt: string | null;
  message: string; issues: Issue[];
}
export interface JobEvent {
  jobId: string; seq: number;
  type: "start" | "done" | "stop_requested" | "finished" | "failed" | "cancelled";
  snapshot: JobSnapshot;
}
export type JobStreamMessage = { kind: "event"; event: JobEvent } |
  { kind: "snapshot"; snapshot: JobSnapshot } | { kind: "error"; issues: Issue[] };
export interface KeepResult { warnings: string[] }

/**
 * M1 目标合同：只使用不透明 ID，不接受任意路径、命令或 HTTP 请求。
 * 任务 5、7 已接通全部 21 项固定操作和真实后端；审核写入留 M2/M3。
 * @example
 * const result = await window.jingshu.previewNovelText("第一章 雨夜\n沈砚推开门。");
 * if (result.ok) result.data.chapterCount;
 * @example
 * // 业务失败：{ok:false,issues:[{code:"quote_changed",where:"quoteId",message:"请重新报价。"}]}
 */
export interface M1API {
  getProjectDefaults(): Promise<ApiResult<AdaptationParameters>>;
  listProjects(): Promise<ApiResult<ProjectSummary[]>>;
  /** 选择 UTF-8 .txt；取消选择返回 null，不创建作品。 */
  selectNovelFile(): Promise<ApiResult<ImportPreview | null>>;
  /** 只接受拖入的真实 File；preload 提取路径，页面不能传入字符串路径。 */
  previewNovelFile(file: File): Promise<ApiResult<ImportPreview>>;
  /** UTF-8 编码后不超过 10 MiB，预览有效期 10 分钟；不联网、不创建作品。 */
  previewNovelText(text: string): Promise<ApiResult<ImportPreview>>;
  createProject(input: CreateProjectInput): Promise<ApiResult<ProjectSummary>>;
  getProjectParameters(projectId: string): Promise<ApiResult<AdaptationParameters>>;
  /** 后端验证并保存；使旧报价失效，运行中或示例作品拒绝修改。 */
  updateProjectParameters(projectId: string, parameters: AdaptationParameters): Promise<ApiResult<AdaptationParameters>>;
  /** 从书架移除索引，文件仍保留在应用数据目录；重复调用 removed=false。 */
  removeProjectFromShelf(projectId: string): Promise<ApiResult<RemovalResult>>;
  getProjectOverview(projectId: string): Promise<ApiResult<ProjectOverview>>;
  getProjectSource(projectId: string): Promise<ApiResult<SourceSnapshot>>;
  getReview1Snapshot(projectId: string): Promise<ApiResult<Review1Snapshot>>;
  /** M3 任务 4 实现：warnings 在读取时重算台词提示，保存、确认及刷新后仍显示；不落盘、不作为拒绝条件。 */
  getEpisodeSnapshot(projectId: string, episodeId: string): Promise<ApiResult<EpisodeSnapshot>>;
  getScriptSnapshot(projectId: string, episodeId: string): Promise<ApiResult<ScriptSnapshot>>;
  /** 原创网文示例只读，不需要密钥，不复制成可付费作品。 */
  openExampleProject(): Promise<ApiResult<ProjectOverview>>;
  /** 免费报价，页面不得自行计算费用或更改报价金额。 */
  estimateProject(projectId: string, request: QuoteRequest): Promise<ApiResult<CostQuote>>;
  /** 用户确认报价后启动；动作取自 quoteId 对应的报价。 */
  startProjectJob(input: StartJobInput): Promise<ApiResult<JobSnapshot>>;
  getJob(jobId: string): Promise<ApiResult<JobSnapshot>>;
  /** 从 afterSeq 后续接；取消订阅不会停止任务，也不会触发再次付费。 */
  watchJob(jobId: string, afterSeq: number, listener: (message: JobStreamMessage) => void): () => void;
  /** 请求产物边界停止；stop_requested 不表示已经停止。 */
  stopJob(jobId: string): Promise<ApiResult<JobSnapshot>>;
  /** 免费保留现有产物，仍由核心校验；M1 不增加第一段的保留能力。 */
  keepArtifact(projectId: string, key: string): Promise<ApiResult<KeepResult>>;
}

/** M2 合同已冻结；写服务与 preload 待 M2 任务 4、5 接通。 */
export interface M2API {
  /** 保存后仍可能有待处理问题；示例拒写，忙作品返回 project_busy。 */
  editReview1(projectId: string, change: Review1Change): Promise<ApiResult<Review1Snapshot>>;
  /** 现场重查，通过后生成正式快照；免费，不自动运行后续节点。 */
  approveReview1(projectId: string): Promise<ApiResult<ProjectOverview>>;
}

/**
 * M3 目标合同；四方法在任务 5 才暴露，当前环境页面仍保持只读。
 * 成功返回最新完整快照，随后刷新总览；继续运行另取报价，确认本集不调用模型。
 * 服务在作品占用内读取最新分镜，只改目标镜头；示例拒写、忙作品拒绝、失败不落盘。
 * 不提供旧表单版本保护，重新生成后页面须刷新；重复“已处理”维持既有保存行为。
 * 重新生成仅走 estimateProject/startProjectJob，覆盖人工修改需明确确认清单后传 force。
 */
export interface M3API {
  editEpisodeShot(projectId: string, episodeId: string, shotId: string, values: ShotEditValues): Promise<ApiResult<EpisodeSnapshot>>;
  markShotHandled(projectId: string, episodeId: string, shotId: string): Promise<ApiResult<EpisodeSnapshot>>;
  deleteEpisodeShot(projectId: string, episodeId: string, shotId: string): Promise<ApiResult<EpisodeSnapshot>>;
  approveEpisode(projectId: string, episodeId: string): Promise<ApiResult<EpisodeSnapshot>>;
}

/** M4 目标合同：任务 1 只冻结类型，任务 5 才接通；页面须检查方法是否存在。 */
export interface M4API {
  /** 免费只读，不能开始导出时仍返回中文原因和可读集的实际统计。 */
  getExportPreview(projectId: string, selection: ExportSelection): Promise<ApiResult<ExportPreview>>;
  /**
   * 单次调用到完成，无任务编号或进度消息；等待仅不定进度条及“正在导出…”。
   * 取消返回 cancelled；失败重试为新调用，export_changed 先刷新预览。
   * 保存路径只由主进程系统对话框取得，不接受任意路径，示例也可只读导出。
   */
  exportProject(projectId: string, request: ExportRequest): Promise<ApiResult<ExportResult>>;
  /**
   * 仅主进程查本窗口会话内的 exportId，不接受路径或位置显示文字。
   * 未知/跨窗口/会话过期为 export_unavailable，文件移动/删除/替换为 export_file_missing。
   * 失效时提示按保存位置查找或重新导出；不搜索文件、不改已保存文件或原成功结果。
   */
  revealExport(exportId: string): Promise<ApiResult<RevealExportResult>>;
  /** 固定随包历史报告，无需打开作品；引用仅文字，不解析正文提取元信息或预览资料。 */
  getEvaluationReport(): Promise<ApiResult<EvaluationReport>>;
}

export type DashboardIssue = Pick<Issue, "where" | "message"> & { code: DashboardErrorCode };
export type DashboardResult<T> = Extract<ApiResult<T>, { ok: true }> | { ok: false; issues: DashboardIssue[] };

/** 任务 6 冻结只读合同。任务 7 接通运行时方法，页面须先检查方法是否存在。 */
export interface DashboardAPI {
  getDashboard(request: DashboardRequest): Promise<DashboardResult<DashboardResponse>>;
  getEvaluationDashboard(): Promise<DashboardResult<EvaluationDashboard>>;
}

export interface JingshuAPI extends M0API, M1API, M2API, M3API, M4API, Partial<DashboardAPI> {}
