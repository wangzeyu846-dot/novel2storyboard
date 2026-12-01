export const projectId = "550e8400-e29b-41d4-a716-446655440000";
export const changes = [
  { kind: "upsertPlotPoint", chapter: 1, plotPointId: null, values: {
    summary: "作者补充", paragraphs: [1, 2], importance: "core", characters: ["林生"], location: null,
  } },
  { kind: "deletePlotPoint", chapter: 1, plotPointId: "P01-02" },
  { kind: "updateCharacter", characterId: "C01", values: {
    name: "林生", aliases: [], role: "protagonist", appearance: "【待人工补充】",
    appearanceBasis: "inferred", defaultOutfit: "灰衣", outfitBasis: "from_text", personality: null,
  } },
  { kind: "updateLocation", locationId: "L01", values: {
    name: "车站", aliases: ["旧站"], description: "雨中的站台", descriptionBasis: "from_text",
  } },
  { kind: "updateEpisode", episodeId: "E01", values: {
    title: "归来", synopsis: "林生回到车站", hook: "门后传来声音", plotPointIds: ["P01-01"],
  } },
  { kind: "updateDecision", plotPointId: "P01-01", decision: "keep", mergedInto: null },
];
export const fieldIssue = { code: "placeholder", where: "n2/bible_draft.characters[0].appearance",
  message: "角色外貌仍有待补充内容。", target: { section: "characters", characterId: "C01", field: "appearance" } };
export function reviewSnapshot() {
  return {
    readOnly: false,
    chapters: [{ chapter: 1, title: "第一章", summary: "归来", points: [{
      plotPointId: "P01-01", summary: "林生抵达车站", paragraphs: [1, 1], paragraphText: "站台无人。",
      importance: "core", characters: ["林生"], location: "车站", decisionStatus: "keep",
    }] }],
    characters: [{ card: { characterId: "C01", ...changes[2].values }, unsupported: { appearance: ["待补充"] }, excerpts: ["身穿灰衣"] }],
    locations: [{ card: { locationId: "L01", ...changes[3].values }, unsupported: {}, excerpts: ["旧站"] }],
    episodes: [{ episodeId: "E01", ...changes[4].values, estimatedSec: 60 }],
    dropped: [{ plotPointId: "P01-02", summary: "闲聊", decision: "drop", mergedInto: null, reason: "不影响主线" }],
    issues: [structuredClone(fieldIssue)], warnings: ["预计时长偏短。"],
  };
}
export function overview() {
  return {
    project: { projectId, name: "测试作品", isExample: false, readOnly: false, chapterCount: 1,
      episodeCount: 1, stage: "review2", stageLabel: "等待分镜", spentYuan: 0, costSource: "recorded", updatedAt: "2026-11-24" },
    parameters: { durationSec: [60, 90], shots: [15, 25], aspectRatio: "9:16", styleNote: "", maxCostPerRun: 10 },
    steps: [{ id: "review1", label: "审核点 1", status: "approved", unitKeys: [], warningCount: 0, degradedCount: 0, staleCount: 0 }],
    units: [], activeJobId: null, canRun: true, canEditParameters: true, blockedIssues: [],
  };
}
