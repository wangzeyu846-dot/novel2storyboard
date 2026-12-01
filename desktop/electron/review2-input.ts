import type { ShotEditValues } from "../shared/contracts.js";
import { shotChoices } from "./backend-read-dto.js";
import { episodeId, text as keyText } from "./bridge-input.js";
import { array, exactObject, invalid, strings, text, type Decoder } from "./dto-schema.js";

const finite: Decoder = value => typeof value === "number" && Number.isFinite(value) ? value : invalid();
// 空文本、摘要长度、时长范围与角色存在性都交 Python，保留服务端的字段定位。
const values = exactObject({
  summary: text, ...shotChoices, keyframe: text, action: text, durationSec: finite,
  characters: array(exactObject({ characterId: text, expression: text, posePosition: text })),
  dialogues: strings,
});

export function review2Values(value: unknown): ShotEditValues {
  return values(value) as ShotEditValues;
}

export function review2EpisodeId(value: unknown): string {
  return episodeId(keyText(value, 100));
}

export function review2ShotId(value: unknown, episode: string): string {
  const shot = keyText(value, 100);
  if (!/^E[0-9]{2,}-S[0-9]{2,}-K[0-9]{2,}$/.test(shot) || !shot.startsWith(`${episode}-S`)) return invalid();
  return shot;
}
