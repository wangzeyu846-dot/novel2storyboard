import type { AdaptationParameters, CostQuote, ImportPreview, PipelineStep,
  ProjectOverview, ProjectSummary, UnitSnapshot } from "../../shared/contracts";

export const fixtureDefaults: AdaptationParameters = {
  durationSec: [60, 90], shots: [15, 25], aspectRatio: "9:16",
  styleNote: "冷海港城，写实线稿，低饱和蓝灰，保留潮湿空气与海雾的层次。", maxCostPerRun: 10,
};

export const fixtureProjects: ProjectSummary[] = [
  { projectId: "harbor", name: "雾港来信", isExample: false, readOnly: false, chapterCount: 24,
    episodeCount: 12, stage: "review1", stageLabel: "等待审核点 1", spentYuan: 3.26,
    costSource: "recorded", updatedAt: "2026-11-22T08:42:00.000Z" },
  { projectId: "tide", name: "第七次潮汐", isExample: false, readOnly: false, chapterCount: 18,
    episodeCount: 10, stage: "review2", stageLabel: "第 7 集需人工处理", spentYuan: 8.72,
    costSource: "recorded", updatedAt: "2026-11-22T06:08:00.000Z" },
  { projectId: "workshop", name: "星野修理铺", isExample: false, readOnly: false, chapterCount: 16,
    episodeCount: 8, stage: "running", stageLabel: "正在理解章节", spentYuan: 1.18,
    costSource: "recorded", updatedAt: "2026-11-21T13:36:00.000Z" },
  { projectId: "daylight", name: "白昼寄存处", isExample: false, readOnly: false, chapterCount: 12,
    episodeCount: 28, stage: "done", stageLabel: "全部分镜已确认", spentYuan: 5.48,
    costSource: "recorded", updatedAt: "2026-11-20T02:10:00.000Z" },
  { projectId: "example", name: "雨停之后", isExample: true, readOnly: true, chapterCount: 6,
    episodeCount: 3, stage: "review2", stageLabel: "示例 · 等待审核点 2", spentYuan: null,
    costSource: "unavailable", updatedAt: "2026-11-18T04:00:00.000Z" },
];

function unit(key: string, label: string, status: UnitSnapshot["status"]): UnitSnapshot {
  const labels = { pending: "未开始", running: "进行中", done: "已完成", awaiting_review: "等待确认",
    approved: "已确认", failed: "需处理" };
  return { key, label, status, statusLabel: labels[status], staleReason: null,
    degraded: false, warnings: [], failure: null };
}

function makeSteps(units: UnitSnapshot[]): PipelineStep[] {
  const definitions: [PipelineStep["id"], string, string[]][] = [
    ["n1", "章节理解", units.filter(item => item.key.startsWith("n1/")).map(item => item.key)],
    ["n2", "设定库", ["n2"]], ["n3", "分集计划", ["n3"]], ["review1", "改编方案", ["review1"]],
    ["n4", "剧本", units.filter(item => item.key.startsWith("n4/")).map(item => item.key)],
    ["n5", "分镜", units.filter(item => item.key.startsWith("n5/")).map(item => item.key)],
    ["review2", "逐集分镜", units.filter(item => item.key.startsWith("review2/")).map(item => item.key)],
  ];
  return definitions.map(([id, label, unitKeys]) => {
    const selected = units.filter(item => unitKeys.includes(item.key));
    const statuses = new Set(selected.map(item => item.status));
    const status = selected.length === 0 ? "pending" : statuses.size === 1 ? selected[0].status : "mixed";
    return { id, label, status, unitKeys, warningCount: selected.reduce((sum, item) => sum + item.warnings.length, 0),
      degradedCount: selected.filter(item => item.degraded).length,
      staleCount: selected.filter(item => item.staleReason).length };
  });
}

export function fixtureOverview(project: ProjectSummary): ProjectOverview {
  const early = ["done", "review1", "review2", "running"].includes(project.stage) ? "done" : "pending";
  const units: UnitSnapshot[] = [unit("n2", "设定库", early), unit("n3", "分集计划", early)];
  for (let chapter = 1; chapter <= project.chapterCount; chapter++) {
    units.push(unit(`n1/C${String(chapter).padStart(2, "0")}`, `第 ${chapter} 章理解`, early));
  }
  const review1 = project.stage === "review1" ? "awaiting_review"
    : ["review2", "running", "done"].includes(project.stage) ? "approved" : "pending";
  units.push(unit("review1", "审核点 1", review1));
  const episodes = project.episodeCount ?? 0;
  for (let episode = 1; episode <= episodes; episode++) {
    const id = `E${String(episode).padStart(2, "0")}`;
    const later = ["review2", "done"].includes(project.stage) ? "done"
      : project.stage === "running" && episode === 1 ? "running" : "pending";
    units.push(unit(`n4/${id}`, `第 ${episode} 集剧本`, later));
    units.push(unit(`n5/${id}`, `第 ${episode} 集分镜`, later === "done" ? "done" : "pending"));
    units.push(unit(`review2/${id}`, `第 ${episode} 集确认`, project.stage === "done" ? "approved"
      : project.stage === "review2" ? "awaiting_review" : "pending"));
  }
  return { project: structuredClone(project), parameters: structuredClone(fixtureDefaults), steps: makeSteps(units), units,
    activeJobId: null, canRun: project.stage === "new" && !project.readOnly,
    canEditParameters: !project.readOnly && project.stage !== "running", blockedIssues: [] };
}

export function fixtureQuote(project: ProjectSummary): CostQuote {
  const first = project.stage === "new";
  const lines = first ? [
    { node: "n1" as const, label: "章节理解", model: "DeepSeek 快速模型", calls: project.chapterCount,
      maxCalls: project.chapterCount * 3, expectedCostYuan: 2.4, maxCostYuan: 6 },
    { node: "n2" as const, label: "设定库合并", model: "DeepSeek 快速模型", calls: 1, maxCalls: 3,
      expectedCostYuan: 0.42, maxCostYuan: 1.05 },
    { node: "n3" as const, label: "分集计划", model: "DeepSeek 快速模型", calls: 1, maxCalls: 3,
      expectedCostYuan: 0.36, maxCostYuan: 0.9 },
  ] : [
    { node: "n4" as const, label: "剧本", model: "DeepSeek 快速模型", calls: project.episodeCount ?? 0,
      maxCalls: (project.episodeCount ?? 0) * 3, expectedCostYuan: 0.86, maxCostYuan: 2.15 },
    { node: "n5" as const, label: "分镜", model: "DeepSeek 快速模型", calls: project.episodeCount ?? 0,
      maxCalls: (project.episodeCount ?? 0) * 3, expectedCostYuan: 0.86, maxCostYuan: 2.15 },
  ];
  return { quoteId: `quote-${project.projectId}-${Date.now()}`, projectId: project.projectId,
    request: { action: "run" }, scope: first ? "review1" : "review2", calls: lines.reduce((sum, line) => sum + line.calls, 0),
    maxCalls: lines.reduce((sum, line) => sum + line.maxCalls, 0), expectedCostYuan: first ? 3.18 : 1.72,
    maxCostYuan: first ? 7.95 : 4.3, runLimitYuan: 10, lines,
    detail: first ? `包含 ${project.chapterCount} 章章节理解、设定库合并和分集计划。\n开始后在审核点 1 暂停。`
      : "包含下一审核点前的剧本与分镜生成。\n逐集生成后在对应审核点暂停。", humanChanges: [], canStart: !project.readOnly, blockedIssues: [] };
}

const fixtureChapters = Array.from({ length: 24 }, (_, index) => {
  const titles = ["停航通告", "没有寄件人的信", "旧灯塔", "修表匠", "逆行的渡船", "海图背面", "回声室"];
  return { chapter: index + 1, title: `第 ${index + 1} 章　${titles[index % titles.length]}`,
    paragraphCount: 48 + index, charCount: 3200 + index * 137 };
});
export const fixtureFilePreview: ImportPreview = {
  previewId: "preview-harbor", displayName: "雾港来信", chapterCount: fixtureChapters.length,
  paragraphCount: fixtureChapters.reduce((sum, chapter) => sum + chapter.paragraphCount, 0),
  charCount: fixtureChapters.reduce((sum, chapter) => sum + chapter.charCount, 0), chapters: fixtureChapters,
};
