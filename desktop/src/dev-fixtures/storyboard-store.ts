import type { ApiResult, AvailableEpisode, EpisodeSnapshot, M3API, ProjectOverview,
  ProjectSummary, ShotEditValues } from "../../shared/contracts";
import { fixtureProjects } from "./data";
import { fixtureEpisode } from "./storyboard";

const episodes = new Map<string, AvailableEpisode>();
const approved = new Set<string>();

function ok<T>(data: T): ApiResult<T> { return { ok: true, data: structuredClone(data) }; }
function fail<T>(message: string, target?: { section: "shot"; episodeId: string; shotId: string; field: "keyframe" | "action" }): ApiResult<T> {
  return { ok: false, issues: [{ code: "fixture_review2", where: "episode", message, ...(target ? { target } : {}) }] };
}
function project(projectId: string): ProjectSummary | undefined {
  return fixtureProjects.find(item => item.projectId === projectId);
}
function key(projectId: string, episodeId: string): string { return `${projectId}/${episodeId}`; }

export function readFixtureEpisode(current: ProjectSummary, episodeId: string): EpisodeSnapshot {
  const stored = episodes.get(key(current.projectId, episodeId));
  return structuredClone(stored ?? fixtureEpisode(current, episodeId));
}

function writable(projectId: string, episodeId: string): ApiResult<AvailableEpisode> {
  const current = project(projectId);
  if (!current) return fail("找不到这部作品。");
  if (current.readOnly) return fail("示例作品只读，不会保存任何修改。");
  const snapshot = readFixtureEpisode(current, episodeId);
  if (!snapshot.available) return fail(snapshot.message);
  return ok(snapshot);
}

function refreshStats(snapshot: AvailableEpisode): void {
  snapshot.shotCount = snapshot.shots.length;
  snapshot.totalSec = snapshot.shots.reduce((sum, card) => sum + card.shot.durationSec, 0);
  snapshot.dialogueChars = snapshot.shots.reduce((sum, card) => sum
    + card.shot.dialogues.reduce((count, line) => count + line.text.length, 0), 0);
  const humanCount = snapshot.shots.filter(card => card.needsHuman).length;
  snapshot.warnings = snapshot.warnings.filter(item => !item.startsWith("本集有 "));
  if (humanCount) snapshot.warnings.unshift(`本集有 ${humanCount} 个保底镜头，请补全后再确认。`);
}

function save(projectId: string, snapshot: AvailableEpisode): ApiResult<EpisodeSnapshot> {
  approved.delete(key(projectId, snapshot.episodeId));
  episodes.set(key(projectId, snapshot.episodeId), structuredClone(snapshot));
  return ok(snapshot);
}

export function applyStoryboardOverview(overview: ProjectOverview): void {
  for (const unit of overview.units) {
    const [kind, episodeId] = unit.key.split("/");
    if (!["n5", "review2"].includes(kind) || !approved.has(key(overview.project.projectId, episodeId))) continue;
    unit.status = "approved";
    unit.statusLabel = "已确认";
  }
  for (const step of overview.steps) {
    const selected = overview.units.filter(unit => step.unitKeys.includes(unit.key));
    if (selected.length && selected.every(unit => unit.status === "approved")) step.status = "approved";
  }
}

export function fixtureHumanChanges(projectId: string, episodeId: string): string[] {
  const snapshot = episodes.get(key(projectId, episodeId));
  if (!snapshot) return [];
  const episodeNumber = Number(episodeId.slice(1));
  const edited = snapshot.shots.filter(card => card.edited)
    .map(card => `第 ${episodeNumber} 集 · 第 ${card.sceneNo} 场 · 镜 ${String(card.shot.order).padStart(2, "0")}：你修改过这个镜头`);
  const current = project(projectId);
  const pristine = current ? fixtureEpisode(current, episodeId) : null;
  const deleted = snapshot.deleted.map(shotId => {
    const card = pristine?.available ? pristine.shots.find(item => item.shot.shotId === shotId) : undefined;
    const label = card ? `第 ${card.sceneNo} 场 · 镜 ${String(card.shot.order).padStart(2, "0")}（已删除）` : "无法可靠定位的已删除镜头";
    return `第 ${episodeNumber} 集 · ${label}：这个镜头已被你删除`;
  });
  return [...edited, ...deleted];
}

export const fixtureM3: M3API = {
  editEpisodeShot: async (projectId, episodeId, shotId, values: ShotEditValues) => {
    const result = writable(projectId, episodeId);
    if (!result.ok) return result;
    const snapshot = result.data;
    const card = snapshot.shots.find(item => item.shot.shotId === shotId);
    if (!card) return fail("目标镜头不存在或已删除，请刷新后重试。");
    const previous = card.shot;
    Object.assign(previous, {
      summary: values.summary, shotSize: values.shotSize, cameraAngle: values.cameraAngle,
      cameraMovement: values.cameraMovement, beat: values.beat, keyframe: values.keyframe,
      action: values.action, durationSec: values.durationSec,
      characters: values.characters.map(character => ({
        characterId: character.characterId,
        outfitId: previous.characters.find(item => item.characterId === character.characterId)?.outfitId ?? null,
        expression: character.expression, posePosition: character.posePosition,
      })),
      dialogues: previous.dialogues.map((line, index) => ({ ...line, text: values.dialogues[index] ?? line.text })),
      editedByHuman: true,
    });
    card.edited = true;
    refreshStats(snapshot);
    return save(projectId, snapshot);
  },
  markShotHandled: async (projectId, episodeId, shotId) => {
    const result = writable(projectId, episodeId);
    if (!result.ok) return result;
    const snapshot = result.data;
    const card = snapshot.shots.find(item => item.shot.shotId === shotId);
    if (!card) return fail("目标镜头不存在或已删除，请刷新后重试。");
    for (const field of ["keyframe", "action"] as const) {
      if (card.shot[field].includes("【待人工补充】")) return fail(
        field === "action" ? "角色动作与站位仍有待补充内容，请补全后再处理。" : "画面描述仍有待补充内容，请补全后再处理。",
        { section: "shot", episodeId, shotId, field });
    }
    card.needsHuman = false; card.issues = []; card.placeholders = [];
    card.shot.status = "draft"; card.shot.issues = [];
    refreshStats(snapshot);
    return save(projectId, snapshot);
  },
  deleteEpisodeShot: async (projectId, episodeId, shotId) => {
    const result = writable(projectId, episodeId);
    if (!result.ok) return result;
    const snapshot = result.data;
    const index = snapshot.shots.findIndex(item => item.shot.shotId === shotId);
    if (index < 0) return fail("目标镜头不存在或已删除，请刷新后重试。");
    snapshot.shots.splice(index, 1);
    if (!snapshot.deleted.includes(shotId)) snapshot.deleted.push(shotId);
    refreshStats(snapshot);
    return save(projectId, snapshot);
  },
  approveEpisode: async (projectId, episodeId) => {
    const result = writable(projectId, episodeId);
    if (!result.ok) return result;
    const snapshot = result.data;
    const card = snapshot.shots.find(item => item.needsHuman);
    if (card) return { ok: false, issues: [
      { code: "episode_summary", where: "episode", message: "本集摘要需要结合最新镜头复核。",
        target: { section: "episode", episodeId } },
      { code: "placeholder", where: "action", message: "角色动作与站位仍有待补充内容，请补全后再处理。",
        target: { section: "shot", episodeId, shotId: card.shot.shotId, field: "action" } },
      { code: "needs_human", where: "shot", message: "补全后还需要单独标记为已处理；保存镜头不会自动完成。",
        target: { section: "shot", episodeId, shotId: card.shot.shotId } },
      { code: "legacy_problem", where: "episode", message: "一条旧问题没有可靠定位，请按提示检查。" },
    ] };
    const warning = "台词与剧本存在差异，请确认这是有意的改编。";
    if (!snapshot.warnings.includes(warning)) snapshot.warnings.push(warning);
    const saved = save(projectId, snapshot);
    approved.add(key(projectId, episodeId));
    return saved;
  },
};
