import type { Beat, CameraAngle, CameraMovement, ShotSize } from "./read-models.js";

/** 目标镜头的完整可编辑值；受保护字段由服务端从最新分镜保留。 */
export interface ShotEditValues {
  summary: string;
  shotSize: ShotSize;
  cameraAngle: CameraAngle;
  cameraMovement: CameraMovement;
  beat: Beat;
  keyframe: string;
  action: string;
  durationSec: number;
  /** 既有角色保留服饰；新增角色沿旧行为先用“自然”“画面内”，不新建设定卡。 */
  characters: { characterId: string; expression: string; posePosition: string }[];
  /** 只按原顺序修改文字，少传保留其余、多传不新增；不改说话人、类型、情绪。 */
  dialogues: string[];
}

/** 下标须为非负安全整数，由 Python/桥接检查；只读字段可定位，但不开放编辑。 */
export type Review2Field =
  | "summary" | "shotSize" | "cameraAngle" | "cameraMovement" | "beat"
  | "keyframe" | "action" | "durationSec" | "characters" | "dialogues" | "lineIds" | "sourceRef"
  | `characters[${number}].${"characterId" | "outfitId" | "expression" | "posePosition"}`
  | `dialogues[${number}].${"type" | "speakerId" | "text" | "emotion"}`
  | `lineIds[${number}]` | "sourceRef.chapter" | "sourceRef.paragraphs";

/** 仅当前候选中的唯一镜头可带 shotId；集/场/重复编号问题退本集，不反解消息。 */
export type Review2Target =
  | { section: "episode"; episodeId: string; shotId?: never; field?: never }
  | { section: "shot"; episodeId: string; shotId: string; field?: Review2Field }
  | { section: "shot"; episodeId: string; shotId?: never; field?: never };
