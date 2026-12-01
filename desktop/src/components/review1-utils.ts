import type { Review1Change, Review1DecisionStatus, Review1Target } from "../../shared/contracts";
import type { Basis, CharacterRole, ChapterCard, DroppedPoint, Importance } from "../../shared/read-models";

export const fieldLabels: Record<string, string> = {
  appearance: "外貌", defaultOutfit: "默认服饰", description: "环境描述", personality: "性格",
  title: "标题", summary: "摘要", synopsis: "梗概", hook: "结尾钩子", paragraphs: "原文段落",
};
export const roleLabels: Record<CharacterRole, string> = {
  protagonist: "主角", supporting: "配角", minor: "次要角色", extra: "路人",
};
export const importanceLabels: Record<Importance, string> = { core: "主线", supporting: "支线或铺垫", color: "氛围或细节" };
export const basisLabels: Record<Basis, string> = { from_text: "原文有描写", inferred: "模型推断" };
export const decisionLabels: Record<Review1DecisionStatus, string> = {
  missing: "未设置取舍", keep: "保留", merge: "合并", drop: "删除", ambiguous: "取舍待澄清",
};

export type Review1Save = (change: Review1Change, editorId: string) => Promise<boolean>;
export type Review1Locate = { target: Review1Target; nonce: number } | null;

export interface DecisionPoint {
  plotPointId: string;
  summary: string;
  chapter?: number;
  status: Review1DecisionStatus | undefined;
  mergedInto: string | null;
  reason: string | null;
}

export function pointSummaries(chapters: ChapterCard[]): Map<string, string> {
  return new Map(chapters.flatMap(chapter => chapter.points.map(point => [point.plotPointId, point.summary])));
}

export function pointLabel(point: DecisionPoint): string {
  return point.chapter === undefined ? point.summary : `第 ${point.chapter} 章 · ${point.summary}`;
}

export function decisionPoints(chapters: ChapterCard[], dropped: DroppedPoint[]): DecisionPoint[] {
  const removed = new Map(dropped.map(point => [point.plotPointId, point]));
  const points: DecisionPoint[] = chapters.flatMap(chapter => chapter.points.map(point => {
    const decision = removed.get(point.plotPointId);
    return { plotPointId: point.plotPointId, summary: point.summary, chapter: chapter.chapter,
      status: point.decisionStatus, mergedInto: decision?.mergedInto ?? null, reason: decision?.reason ?? null };
  }));
  for (const point of dropped) if (!points.some(item => item.plotPointId === point.plotPointId)) {
    points.push({ ...point, status: point.decision });
  }
  return points;
}

export function focusReviewTarget(target: Review1Target): void {
  const section = target.section;
  const id = "characterId" in target ? target.characterId : "locationId" in target ? target.locationId
    : "episodeId" in target ? target.episodeId : "plotPointId" in target ? target.plotPointId : undefined;
  const idAttribute = "characterId" in target ? "character-id" : "locationId" in target ? "location-id"
    : "episodeId" in target ? "episode-id" : "plotPointId" in target ? "plot-point-id" : "chapter";
  const identity = id !== undefined ? `[data-${idAttribute}="${id}"]` : target.section === "chapters" && target.chapter !== undefined
    ? `[data-chapter="${target.chapter}"]` : "";
  const scope = `[data-review-section="${section}"]${identity}`;
  const control = target.field ? document.querySelector<HTMLElement>(`${scope} [data-review-field="${target.field}"]`) : null;
  const destination = control ?? document.querySelector<HTMLElement>(scope)
    ?? document.querySelector<HTMLElement>(`[data-review-list="${section}"]`)
    ?? ((section === "characters" || section === "locations") ? document.querySelector<HTMLElement>(".asset-list") : null);
  destination?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  control?.focus({ preventScroll: true });
}
