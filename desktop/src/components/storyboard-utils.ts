import type { Beat, CameraAngle, CameraMovement, DialogueType, ShotCard, ShotSize, ShotStatus, TimeOfDay } from "../../shared/read-models";

export type ShotFilter = "all" | "issues" | "human" | "edited";

export const shotSizeLabels: Record<ShotSize, string> = {
  extreme_long: "大远景", long: "远景", medium: "中景", close: "近景", close_up: "特写",
};
export const cameraAngleLabels: Record<CameraAngle, string> = {
  eye_level: "平视", high: "俯拍", low: "仰拍", over_shoulder: "过肩", pov: "主观",
};
export const movementLabels: Record<CameraMovement, string> = {
  static: "固定", push_in: "推", pull_out: "拉", pan: "摇", track: "移", follow: "跟", crane: "升降",
};
export const beatLabels: Record<Beat, string> = {
  setup: "铺垫", buildup: "推进", conflict: "冲突", twist: "反转", emotion: "情绪", transition: "过渡",
};
export const dialogueLabels: Record<DialogueType, string> = {
  dialogue: "对白", inner: "内心独白", narration: "旁白", off_screen: "画外音",
};
export const shotStatusLabels: Record<ShotStatus, string> = { draft: "草稿", approved: "已确认", needs_human: "需人工处理" };
export const timeLabels: Record<TimeOfDay, string> = { dawn: "清晨", day: "白天", dusk: "黄昏", night: "夜晚" };
export const placeholderLabels: Record<string, string> = {
  summary: "一句话内容", keyframe: "画面描述", action: "动作", durationSec: "时长",
  characters: "出镜角色", expression: "表情", posePosition: "站位", dialogues: "台词",
};

export function episodeIds(count: number | null): string[] {
  return Array.from({ length: count ?? 0 }, (_, index) => `E${String(index + 1).padStart(2, "0")}`);
}

export function matchesFilter(card: ShotCard, filter: ShotFilter): boolean {
  if (filter === "human") return card.needsHuman;
  if (filter === "edited") return card.edited;
  if (filter === "issues") return Boolean(card.issues.length || card.warnings.length || card.placeholders.length);
  return true;
}

export function placeholderLabel(value: string): string {
  const field = value.split(".").pop()?.replace(/\[\d+\]/g, "") ?? value;
  return placeholderLabels[field] ?? "待补全内容";
}

type CharacterNames = Record<string, string>;

export function shotLabel(card: ShotCard): string {
  const order = String(card.shot.order).padStart(2, "0");
  return `第 ${card.sceneNo} 场 · 镜 ${order}`;
}

export function characterName(names: CharacterNames, characterId: string): string {
  return names[characterId] ?? "未知角色";
}

export function dialogueSpeakerName(names: CharacterNames, speakerId: string | null): string | null {
  if (!speakerId) return null;
  return names[speakerId] ?? "未知角色";
}
