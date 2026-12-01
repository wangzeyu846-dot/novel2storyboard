import type { ProjectOverview, Review2Target, ShotEditValues } from "../../shared/contracts";
import type { ShotCard } from "../../shared/read-models";

export interface ShotDraft {
  values: ShotEditValues;
  durationText: string;
}

export function makeShotDraft(card: ShotCard): ShotDraft {
  const { shot } = card;
  return {
    durationText: String(shot.durationSec),
    values: {
      summary: shot.summary, shotSize: shot.shotSize, cameraAngle: shot.cameraAngle,
      cameraMovement: shot.cameraMovement, beat: shot.beat, keyframe: shot.keyframe,
      action: shot.action, durationSec: shot.durationSec,
      characters: shot.characters.map(character => ({ characterId: character.characterId,
        expression: character.expression, posePosition: character.posePosition })),
      dialogues: shot.dialogues.map(dialogue => dialogue.text),
    },
  };
}

export function draftSignature(draft: ShotDraft | null): string {
  return draft ? JSON.stringify(draft) : "";
}

export function episodeStatus(overview: ProjectOverview | null, episodeId: string): string {
  const unit = overview?.units.find(item => item.key === `review2/${episodeId}`)
    ?? overview?.units.find(item => item.key === `n5/${episodeId}`);
  if (!unit) return "状态读取中";
  if (unit.status === "approved") return "已确认";
  if (unit.status === "awaiting_review") return "待审核";
  return unit.statusLabel;
}

export function targetEpisode(target: Review2Target): string {
  return target.episodeId;
}

export function isShotTarget(target: Review2Target): target is Extract<Review2Target, { section: "shot" }> {
  return target.section === "shot";
}

export const review2FieldLabels: Record<string, string> = {
  summary: "一句话内容", shotSize: "景别", cameraAngle: "机位", cameraMovement: "运镜",
  beat: "情节节拍", keyframe: "画面描述", action: "动作", durationSec: "时长",
  characters: "出镜角色", dialogues: "台词", lineIds: "剧本行关联", sourceRef: "原文引用",
  expression: "表情", posePosition: "站位与姿态", characterId: "角色", outfitId: "服饰",
  text: "台词文字", type: "台词类型", speakerId: "说话人", emotion: "情绪",
  chapter: "原文章节", paragraphs: "原文段落",
};

export function review2FieldLabel(field?: string): string {
  if (!field) return "镜头";
  const tail = field.split(".").pop()?.replace(/\[\d+\]/g, "") ?? field;
  return review2FieldLabels[tail] ?? "相关内容";
}
