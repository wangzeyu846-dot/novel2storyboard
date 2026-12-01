import type { ApiResult, Issue, M2API, ProjectSummary, Review1Change, Review1Snapshot } from "../../shared/contracts";
import type { CharacterCard, LocationCard } from "../../shared/read-models";
import { fixtureOverview } from "./data";
import { fixtureReview1, fixtureSource } from "./review1";

const projects = new Map<string, ProjectSummary>();
const snapshots = new Map<string, Review1Snapshot>();
const usedPointIds = new Map<string, Set<string>>();

function clone<T>(value: T): T { return structuredClone(value); }
function ok<T>(data: T): ApiResult<T> { return { ok: true, data: clone(data) }; }
function fail<T>(issues: Issue[]): ApiResult<T> { return { ok: false, issues: clone(issues) }; }
function readOnly<T>(): ApiResult<T> {
  return fail([{ code: "read_only_example", where: "projectId", message: "示例作品只读，不能修改或确认。", target: null }]);
}
function missing<T>(): ApiResult<T> {
  return fail([{ code: "review1_target_missing", where: "projectId", message: "目标已不存在，请刷新后重试。", target: null }]);
}

export function readFixtureReview1(project: ProjectSummary): Review1Snapshot {
  if (!projects.has(project.projectId)) projects.set(project.projectId, clone(project));
  let snapshot = snapshots.get(project.projectId);
  if (!snapshot) {
    snapshot = fixtureReview1(project);
    snapshots.set(project.projectId, snapshot);
    usedPointIds.set(project.projectId, new Set([
      ...snapshot.chapters.flatMap(chapter => chapter.points.map(point => point.plotPointId)),
      ...snapshot.dropped.map(point => point.plotPointId),
    ]));
  }
  return clone(snapshot);
}

export function readFixtureProject(project: ProjectSummary): ProjectSummary {
  return clone(projects.get(project.projectId) ?? project);
}

function publish(projectId: string, snapshot: Review1Snapshot): ApiResult<Review1Snapshot> {
  snapshots.set(projectId, clone(snapshot));
  return ok(snapshot);
}

function characterIssues(card: CharacterCard): Issue[] {
  const issues: Issue[] = [];
  for (const [field, text, sentence, label] of [
    ["appearance", card.appearance, "眼睛颜色很深", "外貌"],
    ["defaultOutfit", card.defaultOutfit, "酒红色羊毛围巾", "默认服饰"],
  ] as const) {
    if (text.includes("【待人工补充】")) issues.push({ code: "placeholder", where: `characters.${card.characterId}.${field}`,
      message: `${card.name}的${label}仍有待补充内容，请修改后再确认。`, target: { section: "characters", characterId: card.characterId, field } });
    else if (text.includes(sentence)) issues.push({ code: "unsupported", where: `characters.${card.characterId}.${field}`,
      message: `${card.name}的${label}中，“${sentence}”没有原文出处。`, target: { section: "characters", characterId: card.characterId, field } });
  }
  return issues;
}

function locationIssues(card: LocationCard): Issue[] {
  return card.description.includes("【待人工补充】") ? [{ code: "placeholder", where: `locations.${card.locationId}.description`,
    message: `${card.name}的环境描述仍有待补充内容，请修改后再确认。`,
    target: { section: "locations" as const, locationId: card.locationId, field: "description" as const } }] : [];
}

function applyCharacter(snapshot: Review1Snapshot, change: Extract<Review1Change, { kind: "updateCharacter" }>): void {
  const view = snapshot.characters.find(item => "characterId" in item.card && item.card.characterId === change.characterId);
  if (!view || !("characterId" in view.card)) throw new Error("missing");
  Object.assign(view.card, change.values);
  const issues = characterIssues(view.card);
  snapshot.issues = [...snapshot.issues.filter(issue => issue.target?.section !== "characters"
    || issue.target.characterId !== change.characterId), ...issues];
  view.unsupported = {
    appearance: issues.some(issue => issue.code === "unsupported" && issue.target?.section === "characters"
      && issue.target.field === "appearance") ? ["眼睛颜色很深"] : [],
    defaultOutfit: issues.some(issue => issue.code === "unsupported" && issue.target?.section === "characters"
      && issue.target.field === "defaultOutfit") ? ["酒红色羊毛围巾"] : [],
  };
}

function applyLocation(snapshot: Review1Snapshot, change: Extract<Review1Change, { kind: "updateLocation" }>): void {
  const view = snapshot.locations.find(item => "locationId" in item.card && item.card.locationId === change.locationId);
  if (!view || !("locationId" in view.card)) throw new Error("missing");
  Object.assign(view.card, change.values);
  snapshot.issues = [...snapshot.issues.filter(issue => issue.target?.section !== "locations"
    || issue.target.locationId !== change.locationId), ...locationIssues(view.card)];
}

function paragraphText(project: ProjectSummary, chapterNumber: number, paragraphs: [number, number]): string {
  const chapter = fixtureSource(project).chapters.find(item => item.chapter === chapterNumber);
  return chapter?.paragraphs.filter(item => item.index >= paragraphs[0] && item.index <= paragraphs[1])
    .map(item => `第 ${item.index} 段　${item.text}`).join("\n") ?? "";
}

function applyPoint(snapshot: Review1Snapshot, project: ProjectSummary,
  change: Extract<Review1Change, { kind: "upsertPlotPoint" }>, used: Set<string>): void {
  const chapter = snapshot.chapters.find(item => item.chapter === change.chapter);
  if (!chapter) throw new Error("missing");
  const values = { ...clone(change.values), paragraphText: paragraphText(project, change.chapter, change.values.paragraphs) };
  if (change.plotPointId) {
    const point = chapter.points.find(item => item.plotPointId === change.plotPointId);
    if (!point) throw new Error("missing");
    Object.assign(point, values);
    return;
  }
  let sequence = 1;
  const prefix = `P${String(change.chapter).padStart(2, "0")}-`;
  while (used.has(`${prefix}${String(sequence).padStart(2, "0")}`)) sequence += 1;
  const plotPointId = `${prefix}${String(sequence).padStart(2, "0")}`;
  used.add(plotPointId);
  chapter.points.push({ plotPointId, ...values, decisionStatus: "missing" });
  chapter.points.sort((left, right) => left.paragraphs[0] - right.paragraphs[0]);
}

function applyDecision(snapshot: Review1Snapshot, change: Extract<Review1Change, { kind: "updateDecision" }>): void {
  const point = snapshot.chapters.flatMap(chapter => chapter.points).find(item => item.plotPointId === change.plotPointId);
  const previous = snapshot.dropped.find(item => item.plotPointId === change.plotPointId);
  if (!point && !previous) throw new Error("missing");
  const summary = point?.summary ?? previous?.summary ?? "未命名情节点";
  const reason = "reason" in change ? change.reason ?? null : previous?.reason ?? null;
  snapshot.dropped = snapshot.dropped.filter(item => item.plotPointId !== change.plotPointId);
  if (point) point.decisionStatus = change.decision;
  if (change.decision !== "keep") snapshot.dropped.push({ plotPointId: change.plotPointId, summary,
    decision: change.decision, mergedInto: change.mergedInto, reason });
}

function applyChange(snapshot: Review1Snapshot, project: ProjectSummary, change: Review1Change, used: Set<string>): void {
  if (change.kind === "updateCharacter") return applyCharacter(snapshot, change);
  if (change.kind === "updateLocation") return applyLocation(snapshot, change);
  if (change.kind === "upsertPlotPoint") return applyPoint(snapshot, project, change, used);
  if (change.kind === "deletePlotPoint") {
    const chapter = snapshot.chapters.find(item => item.chapter === change.chapter);
    if (!chapter?.points.some(point => point.plotPointId === change.plotPointId)) throw new Error("missing");
    chapter.points = chapter.points.filter(point => point.plotPointId !== change.plotPointId);
    snapshot.episodes.forEach(episode => { episode.plotPointIds = episode.plotPointIds.filter(id => id !== change.plotPointId); });
    snapshot.dropped = snapshot.dropped.filter(point => point.plotPointId !== change.plotPointId);
    return;
  }
  if (change.kind === "updateEpisode") {
    const episode = snapshot.episodes.find(item => item.episodeId === change.episodeId);
    if (!episode) throw new Error("missing");
    Object.assign(episode, change.values);
    return;
  }
  applyDecision(snapshot, change);
}

export const fixtureM2: M2API = {
  editReview1: async (projectId, change) => {
    const project = projects.get(projectId);
    const snapshot = snapshots.get(projectId);
    if (!project || !snapshot) return missing();
    if (snapshot.readOnly) return readOnly();
    if (change.kind === "updateCharacter" && change.values.appearance.includes("【模拟保存失败】")) {
      return fail([{ code: "fixture_write_failed", where: "review1", message: "模拟写入失败，草稿应保持不变。", target: null }]);
    }
    try {
      const next = clone(snapshot);
      applyChange(next, project, change, usedPointIds.get(projectId) ?? new Set());
      return publish(projectId, next);
    } catch {
      return missing();
    }
  },
  approveReview1: async projectId => {
    const project = projects.get(projectId);
    const snapshot = snapshots.get(projectId);
    if (!project || !snapshot) return missing();
    if (snapshot.readOnly) return readOnly();
    if (snapshot.issues.length) return fail(snapshot.issues);
    const approvedProject = { ...project, stage: "review2" as const, stageLabel: "审核点 1 已确认" };
    projects.set(projectId, approvedProject);
    const overview = fixtureOverview(approvedProject);
    const unit = overview.units.find(item => item.key === "review1");
    if (unit) { unit.status = "approved"; unit.statusLabel = "已确认"; }
    const step = overview.steps.find(item => item.id === "review1");
    if (step) step.status = "approved";
    overview.project.stageLabel = "审核点 1 已确认";
    return ok(overview);
  },
};
