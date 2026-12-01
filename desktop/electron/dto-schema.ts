/** 边界校验仅描述合同形状；业务规则与费用计算仍由 Python 决定。 */
export type Decoder = (value: unknown) => unknown;
export const invalid = (): never => { throw new Error("本地服务响应无效，请重试。"); };
export const record = (value: unknown): Record<string, unknown> => {
  if (!value || typeof value !== "object" || Array.isArray(value)) return invalid();
  return value as Record<string, unknown>;
};
export const text: Decoder = value => typeof value === "string" ? value : invalid();
export const bool: Decoder = value => typeof value === "boolean" ? value : invalid();
export const number: Decoder = value => typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : invalid();
export const count: Decoder = value => Number.isSafeInteger(number(value)) ? value : invalid();
export const integer: Decoder = value => typeof value === "number" && Number.isSafeInteger(value) ? value : invalid();
export const positive: Decoder = value => (number(value) as number) > 0 ? value : invalid();
export const positiveCount: Decoder = value => (count(value) as number) > 0 ? value : invalid();
export const nullable = (decode: Decoder): Decoder => value => value === null ? null : decode(value);
export const optional = (decode: Decoder): Decoder => value => value === undefined ? undefined : decode(value);
export const oneOf = (...values: (string | boolean)[]): Decoder => value => values.includes(value as string | boolean) ? value : invalid();
export const array = (decode: Decoder): Decoder => value => Array.isArray(value) ? Array.from(value, decode) : invalid();
export const pair = (decode: Decoder): Decoder => value => Array.isArray(value) && value.length === 2 ? [decode(value[0]), decode(value[1])] : invalid();
export const object = (shape: Record<string, Decoder>): Decoder => value => {
  const input = record(value);
  // 逐个挑选已声明字段，未知字段绝不随业务对象穿过 IPC。
  return Object.fromEntries(Object.entries(shape).flatMap(([name, decode]) => {
    const decoded = decode(input[name]);
    return decoded === undefined && !Object.hasOwn(input, name) ? [] : [[name, decoded]];
  }));
};
export const exactObject = (shape: Record<string, Decoder>): Decoder => value => {
  if (Object.keys(record(value)).some(key => !Object.hasOwn(shape, key))) return invalid();
  return object(shape)(value);
};
export const strings = array(text);
export const identifier: Decoder = value => typeof value === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(value) ? value : invalid();

export const safeMessage: Decoder = value => {
  if (typeof value !== "string" || value.length > 4096 || !/[\u3400-\u9fff]/u.test(value)
    || /(?:https?:\/\/|file:\/\/|Bearer\s|sk-[A-Za-z0-9]|\b(?:token|authorization|api[_ -]?key)\s*[:=]|\/(?:Users|home|tmp|private|var)\/|[A-Z]:\\|[\x00-\x08\x0b\x0c\x0e-\x1f])/i.test(value)) return invalid();
  return value;
};
const issueCode: Decoder = value => typeof value === "string" && /^[a-z][a-z0-9_]{0,100}$/.test(value) ? value : invalid();
export const issueWhere: Decoder = value => typeof value === "string" && /^[A-Za-z0-9_.\[\]/-]{0,256}$/.test(value)
  && !value.startsWith("/") && !value.includes("..") ? value : invalid();
const targetId = (pattern: RegExp): Decoder => value => typeof value === "string"
  && value.length <= 100 && pattern.test(value) ? value : invalid();
const pointId = targetId(/^P[0-9]+-[0-9]+$/);
const review2Field: Decoder = value => {
  if (typeof value !== "string") return invalid();
  if (["summary", "shotSize", "cameraAngle", "cameraMovement", "beat", "keyframe", "action", "durationSec",
    "characters", "dialogues", "lineIds", "sourceRef", "sourceRef.chapter", "sourceRef.paragraphs"].includes(value)) return value;
  const match = /^(?:characters\[([0-9]{1,16})\]\.(?:characterId|outfitId|expression|posePosition)|dialogues\[([0-9]{1,16})\]\.(?:type|speakerId|text|emotion)|lineIds\[([0-9]{1,16})\])$/.exec(value);
  return match && match.slice(1).every(index => index === undefined || Number.isSafeInteger(Number(index))) ? value : invalid();
};
const targetShapes: Record<string, Record<string, Decoder>> = {
  episode: { episodeId: targetId(/^E[0-9]{2,}$/) },
  shot: { episodeId: targetId(/^E[0-9]{2,}$/), shotId: optional(targetId(/^E[0-9]{2,}-S[0-9]{2,}-K[0-9]{2,}$/)),
    field: optional(review2Field) },
  chapters: { chapter: optional(positiveCount), plotPointId: optional(pointId),
    field: optional(oneOf("summary", "paragraphs", "importance", "characters", "location")) },
  characters: { characterId: optional(targetId(/^C[0-9]+$/)),
    field: optional(oneOf("name", "aliases", "role", "appearance", "appearanceBasis", "defaultOutfit", "outfitBasis", "personality")) },
  locations: { locationId: optional(targetId(/^L[0-9]+$/)), field: optional(oneOf("name", "aliases", "description", "descriptionBasis")) },
  episodes: { episodeId: optional(targetId(/^E[0-9]{2,}$/)), field: optional(oneOf("title", "synopsis", "hook", "plotPointIds")) },
  dropped: { plotPointId: optional(pointId), field: optional(oneOf("decision", "mergedInto", "reason")) },
};
const reviewTarget: Decoder = value => {
  const input = record(value);
  if (typeof input.section !== "string" || !Object.hasOwn(targetShapes, input.section)) return invalid();
  const target = record(exactObject({ section: oneOf(input.section), ...targetShapes[input.section] })(input));
  // 没有卡片依据时不能把字段伪装成可聚焦位置；章摘要是唯一不依赖点编号的字段。
  if (input.section === "episode" || input.section === "shot") {
    if (target.field !== undefined && target.shotId === undefined) return invalid();
    if (typeof target.shotId === "string" && !target.shotId.startsWith(`${target.episodeId}-S`)) return invalid();
  } else if (input.section === "chapters") {
    if ((target.plotPointId !== undefined || target.field !== undefined) && target.chapter === undefined) return invalid();
    if (target.field !== undefined && target.field !== "summary" && target.plotPointId === undefined) return invalid();
  } else {
    const key = { characters: "characterId", locations: "locationId", episodes: "episodeId", dropped: "plotPointId" }[input.section];
    if (target.field !== undefined && (key === undefined || target[key] === undefined)) return invalid();
  }
  return target;
};
export const issues = array(object({ code: issueCode, where: issueWhere, message: safeMessage, target: optional(nullable(reviewTarget)) }));
