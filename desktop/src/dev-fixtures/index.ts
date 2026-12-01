import type { AdaptationParameters, ApiResult, CostQuote, ImportPreview, JobEvent, JobSnapshot, JobStreamMessage,
  M1API, ProjectSummary, QuoteRequest } from "../../shared/contracts";
import { fixtureDefaults, fixtureFilePreview, fixtureOverview, fixtureProjects, fixtureQuote } from "./data";
import { fixtureSource } from "./review1";
import { readFixtureProject, readFixtureReview1 } from "./review1-store";
import { fixtureScript } from "./storyboard";
import { applyStoryboardOverview, fixtureHumanChanges, readFixtureEpisode } from "./storyboard-store";

const projects = structuredClone(fixtureProjects);
const jobs = new Map<string, JobSnapshot>();
const quotes = new Map<string, CostQuote>();
const activeJobs = new Map<string, string>();
const listeners = new Map<string, Set<(message: JobStreamMessage) => void>>();
const timers = new Map<string, ReturnType<typeof setTimeout>>();
const previews = new Map<string, ImportPreview>([[fixtureFilePreview.previewId, fixtureFilePreview]]);
const parametersByProject = new Map<string, AdaptationParameters>();

function ok<T>(data: T): ApiResult<T> { return { ok: true, data: structuredClone(data) }; }
function fail<T>(message: string, where = "projectId"): ApiResult<T> {
  return { ok: false, issues: [{ code: "fixture_problem", where, message }] };
}
function findProject(projectId: string): ProjectSummary | undefined {
  return projects.find(project => project.projectId === projectId);
}
function publish(job: JobSnapshot, type: JobEvent["type"]): void {
  job.lastSeq += 1;
  const event: JobEvent = { jobId: job.jobId, seq: job.lastSeq, type, snapshot: structuredClone(job) };
  listeners.get(job.jobId)?.forEach(listener => listener({ kind: "event", event }));
}
function scheduleFinish(job: JobSnapshot): void {
  if (timers.has(job.jobId)) return;
  const timer = setTimeout(() => {
    timers.delete(job.jobId);
    if (job.state !== "running" && job.state !== "stop_requested") return;
    const stopped = job.state === "stop_requested";
    job.state = stopped ? "cancelled" : "finished";
    job.currentKey = null;
    const stopAt = job.action === "rerun" ? "review2" : "review1";
    job.stoppedAt = stopped ? "cancelled" : stopAt;
    job.message = stopped ? "已在当前产物完成后停止；已落盘内容与费用记录均保留。" : "本次运行已完成，等待你检查审核点。";
    const project = findProject(job.projectId);
    if (project) {
      if (project.episodeCount === null) project.episodeCount = 3;
      project.stage = stopped ? project.stage : stopAt;
      project.stageLabel = stopped ? "已在产物边界停止" : stopAt === "review2" ? "等待逐集确认分镜" : "等待审核点 1";
      project.spentYuan = (project.spentYuan ?? 0) + job.spentYuan;
      project.updatedAt = new Date().toISOString();
    }
    activeJobs.delete(job.projectId);
    publish(job, stopped ? "cancelled" : "finished");
  }, 1400);
  timers.set(job.jobId, timer);
}

const existingJob: JobSnapshot = { jobId: "job-workshop", projectId: "workshop", action: "run", state: "running",
  currentKey: "n4/E01", lastSeq: 1, ran: ["n1/C01", "n1/C02", "n2", "n3"], skipped: [], spentYuan: 0.46,
  stoppedAt: null, message: "正在生成第 1 集剧本；停止请求会在当前产物完成后生效。", issues: [] };
jobs.set(existingJob.jobId, existingJob);
activeJobs.set("workshop", existingJob.jobId);

function previewText(text: string): ApiResult<ImportPreview> {
  if (!text.trim()) return fail("请先粘贴小说正文。", "text");
  const headings = [...text.matchAll(/^第[^\n]{0,24}章[^\n]*$/gm)];
  const chapters = headings.length ? headings.map((match, index) => ({
    chapter: index + 1, title: match[0], paragraphCount: Math.max(1, text.slice(match.index).split(/\n\s*\n/).length),
    charCount: text.slice(match.index, headings[index + 1]?.index ?? text.length).length,
  })) : [{ chapter: 1, title: "第 1 章", paragraphCount: text.split(/\n\s*\n/).filter(Boolean).length, charCount: text.length }];
  const preview: ImportPreview = { previewId: `preview-${crypto.randomUUID()}`, displayName: null,
    chapterCount: chapters.length, paragraphCount: chapters.reduce((sum, chapter) => sum + chapter.paragraphCount, 0),
    charCount: text.length, chapters };
  previews.set(preview.previewId, preview);
  return ok(preview);
}

function quoteFor(project: ProjectSummary, request: QuoteRequest): CostQuote {
  const quote = fixtureQuote(project);
  quote.request = structuredClone(request);
  if (request.action === "rerun") {
    const episodeId = request.key.split("/")[1] ?? "";
    const episodeNumber = Number(episodeId.slice(1));
    quote.scope = "unit";
    quote.lines = [{ node: "n5", label: `第 ${episodeNumber} 集分镜`, model: "DeepSeek 快速模型",
      calls: 1, maxCalls: 3, expectedCostYuan: 0.08, maxCostYuan: 0.24 }];
    quote.calls = 1; quote.maxCalls = 3; quote.expectedCostYuan = 0.08; quote.maxCostYuan = 0.24;
    quote.detail = `只重新生成第 ${episodeNumber} 集分镜。\n确认报价后才开始调用模型。`;
    quote.humanChanges = fixtureHumanChanges(project.projectId, episodeId);
  }
  return quote;
}

export const fixtureM1: M1API = {
  getProjectDefaults: async () => ok(fixtureDefaults),
  listProjects: async () => ok(projects),
  selectNovelFile: async () => ok(fixtureFilePreview),
  previewNovelFile: async file => previewText(await file.text()),
  previewNovelText: async text => previewText(text),
  createProject: async input => {
    if (!input.name.trim()) return fail("请填写作品名称。", "name");
    const preview = previews.get(input.previewId);
    if (!preview) return fail("切章预览已失效，请重新导入。", "previewId");
    const project: ProjectSummary = { projectId: `project-${crypto.randomUUID()}`, name: input.name,
      isExample: false, readOnly: false, chapterCount: preview.chapterCount,
      episodeCount: null, stage: "new", stageLabel: "等待首次运行", spentYuan: 0, costSource: "recorded",
      updatedAt: new Date().toISOString() };
    projects.unshift(project);
    parametersByProject.set(project.projectId, structuredClone(input.parameters));
    return ok(project);
  },
  getProjectParameters: async projectId => findProject(projectId)
    ? ok(parametersByProject.get(projectId) ?? fixtureDefaults) : fail("找不到这部作品。"),
  updateProjectParameters: async (projectId, parameters) => {
    const project = findProject(projectId);
    if (!project) return fail("找不到这部作品。");
    if (project.readOnly) return fail("示例作品为只读，不能修改参数。");
    parametersByProject.set(projectId, structuredClone(parameters));
    return ok(parameters);
  },
  removeProjectFromShelf: async projectId => {
    const index = projects.findIndex(project => project.projectId === projectId);
    if (index < 0) return ok({ removed: false, message: "文件仍保留在应用数据目录。" as const });
    if (projects[index].readOnly) return fail("示例作品不能从书架移除。");
    if (activeJobs.has(projectId)) return fail("作品正在运行，请在产物边界停止后再移除。");
    projects.splice(index, 1);
    parametersByProject.delete(projectId);
    return ok({ removed: true, message: "文件仍保留在应用数据目录。" as const });
  },
  getProjectOverview: async projectId => {
    const project = findProject(projectId);
    if (!project) return fail("找不到这部作品，可能已从书架移除。");
    Object.assign(project, readFixtureProject(project));
    const overview = fixtureOverview(project);
    applyStoryboardOverview(overview);
    overview.parameters = structuredClone(parametersByProject.get(projectId) ?? fixtureDefaults);
    const activeJobId = activeJobs.get(projectId) ?? null;
    overview.activeJobId = activeJobId;
    overview.canRun = overview.canRun && !activeJobId;
    return ok(overview);
  },
  getProjectSource: async projectId => {
    const project = findProject(projectId);
    return project ? ok(fixtureSource(project)) : fail("找不到这部作品。");
  },
  getReview1Snapshot: async projectId => {
    const project = findProject(projectId);
    if (!project) return fail("找不到这部作品。");
    return project.stage === "new" ? fail("审核点 1 尚未生成；请先运行到审核点 1。", "review1") : ok(readFixtureReview1(project));
  },
  getEpisodeSnapshot: async (projectId, episodeId) => {
    const project = findProject(projectId);
    return project ? ok(readFixtureEpisode(project, episodeId)) : fail("找不到这部作品。");
  },
  getScriptSnapshot: async (projectId, episodeId) => {
    const project = findProject(projectId);
    return project ? ok(fixtureScript(project, episodeId)) : fail("找不到这部作品。");
  },
  openExampleProject: async () => {
    const project = findProject("example");
    return project ? ok(fixtureOverview(project)) : fail("示例作品不可用。");
  },
  estimateProject: async (projectId, request) => {
    const project = findProject(projectId);
    if (!project) return fail("找不到这部作品。");
    if (project.readOnly) return fail("示例作品只读，不会发起模型调用。");
    const quote = quoteFor(project, request);
    quotes.set(quote.quoteId, structuredClone(quote));
    return ok(quote);
  },
  startProjectJob: async input => {
    const project = findProject(input.projectId);
    if (!project) return fail("找不到这部作品。");
    if (activeJobs.has(input.projectId)) return fail("已有任务正在运行，不能重复开始。");
    const quote = quotes.get(input.quoteId);
    if (quote?.humanChanges.length && !input.force) return fail("重新生成会覆盖人工修改，请先核对覆盖清单。", "force");
    const request = quote?.request ?? { action: "run" } as const;
    const job: JobSnapshot = { jobId: `job-${crypto.randomUUID()}`, projectId: input.projectId, action: request.action,
      state: "running", currentKey: request.action === "rerun" ? request.key : "n1/C01", lastSeq: 0, ran: [], skipped: [], spentYuan: 0.12,
      stoppedAt: null, message: "任务已开始；停止请求会在当前产物完成后生效。", issues: [] };
    jobs.set(job.jobId, job);
    activeJobs.set(input.projectId, job.jobId);
    scheduleFinish(job);
    return ok(job);
  },
  getJob: async jobId => jobs.has(jobId) ? ok(jobs.get(jobId) as JobSnapshot) : fail("找不到这次运行记录。", "jobId"),
  watchJob: (jobId, _afterSeq, listener) => {
    const job = jobs.get(jobId);
    if (!job) { listener({ kind: "error", issues: [{ code: "job_missing", where: "jobId", message: "找不到这次运行记录。" }] }); return () => undefined; }
    listener({ kind: "snapshot", snapshot: structuredClone(job) });
    const group = listeners.get(jobId) ?? new Set<(message: JobStreamMessage) => void>();
    group.add(listener); listeners.set(jobId, group);
    if (job.state === "running" || job.state === "stop_requested") scheduleFinish(job);
    return () => { group.delete(listener); };
  },
  stopJob: async jobId => {
    const job = jobs.get(jobId);
    if (!job) return fail("找不到这次运行记录。", "jobId");
    if (job.state === "running" || job.state === "starting") {
      job.state = "stop_requested";
      job.message = "已请求在当前这一步做完后停止；当前调用仍会完成。";
      publish(job, "stop_requested");
    }
    return ok(job);
  },
  keepArtifact: async () => ok({ warnings: [] }),
};
