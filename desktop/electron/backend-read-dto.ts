import { array, bool, count, identifier, integer, invalid, issues, nullable, number, object, oneOf, optional, pair, positiveCount, record, strings, text, type Decoder } from "./dto-schema.js";

const basis = oneOf("from_text", "inferred");
const dialogueType = oneOf("dialogue", "inner", "narration", "off_screen");
const lineType = oneOf("action", "dialogue", "inner", "narration", "off_screen");
const characterNames: Decoder = value => {
  const names = record(value);
  if (!Object.hasOwn(names, "C00")) return invalid();
  return Object.fromEntries(Object.entries(names).map(([id, name]) => [identifier(id), text(name)]));
};
const character = object({
  characterId: identifier, name: text, aliases: strings,
  role: oneOf("protagonist", "supporting", "minor", "extra"),
  appearance: text, appearanceBasis: basis, defaultOutfit: text, outfitBasis: basis,
  personality: nullable(text),
});
const location = object({
  locationId: identifier, name: text, aliases: strings, description: text, descriptionBasis: basis,
});
const unsupported: Decoder = value => {
  const source = record(value);
  const allowed = new Set(["name", "aliases", "role", "appearance", "appearanceBasis", "defaultOutfit", "outfitBasis", "personality", "description", "descriptionBasis"]);
  if (Object.keys(source).some(key => !allowed.has(key))) return invalid();
  return Object.fromEntries(Object.entries(source).map(([key, lines]) => [key, strings(lines)]));
};
const bibleCard = (card: Decoder) => object({ card, unsupported, excerpts: strings });
const chapter = object({
  chapter: integer, title: text, summary: text,
  points: array(object({
    plotPointId: identifier, summary: text, paragraphs: pair(integer), paragraphText: text,
    importance: oneOf("core", "supporting", "color"), characters: strings, location: nullable(text),
    decisionStatus: optional(oneOf("missing", "keep", "merge", "drop", "ambiguous")),
  })),
});
export const sourceSnapshot = object({
  chapters: array(object({ chapter: count, title: text, paragraphs: array(object({ index: count, text })) })),
});
export const reviewSnapshot = object({
  readOnly: bool, chapters: array(chapter), characters: array(bibleCard(character)), locations: array(bibleCard(location)),
  episodes: array(object({
    episodeId: identifier, title: text, synopsis: text, hook: text, plotPointIds: strings, estimatedSec: number,
  })),
  dropped: array(object({
    plotPointId: identifier, summary: text, decision: oneOf("merge", "drop"), mergedInto: nullable(text), reason: nullable(text),
  })),
  issues, warnings: strings,
});
export const shotChoices = {
  beat: oneOf("setup", "buildup", "conflict", "twist", "emotion", "transition"),
  shotSize: oneOf("extreme_long", "long", "medium", "close", "close_up"),
  cameraAngle: oneOf("eye_level", "high", "low", "over_shoulder", "pov"),
  cameraMovement: oneOf("static", "push_in", "pull_out", "pan", "track", "follow", "crane"),
};
const shot = object({
  shotId: identifier, order: count, sourceRef: object({ chapter: count, paragraphs: pair(count) }),
  lineIds: nullable(strings), summary: text, ...shotChoices,
  characters: array(object({ characterId: identifier, outfitId: nullable(identifier), expression: text, posePosition: text })),
  keyframe: text, action: text,
  dialogues: array(object({ type: dialogueType, speakerId: nullable(identifier), text, emotion: nullable(text) })),
  durationSec: number, status: oneOf("draft", "approved", "needs_human"), issues: strings, editedByHuman: bool,
});
const trace = object({
  lines: array(object({ lineId: identifier, text })), plotPoints: array(object({ plotPointId: identifier, summary: text })),
  paragraphs: array(object({ chapter: count, index: count, text })), approximate: bool,
});
export const availableEpisodeSnapshot = object({
  available: oneOf(true), characterNames, readOnly: bool, episodeId: identifier, title: text, totalSec: number,
  shotCount: count, dialogueChars: count, warnings: strings,
  shots: array(object({ shot, sceneNo: positiveCount, edited: bool, needsHuman: bool, issues: strings, trace, warnings: strings, placeholders: strings })),
  deleted: strings, legacyWarnings: strings,
});
const script = object({
  available: oneOf(true), characterNames,
  script: object({
    formatVersion: oneOf("0.1"), episodeId: identifier, degraded: bool, issues: strings,
    scenes: array(object({
      sceneId: identifier, locationId: identifier, timeOfDay: oneOf("dawn", "day", "dusk", "night"),
      weatherLighting: nullable(text), summary: text,
      lines: array(object({ lineId: identifier, type: lineType, speakerId: nullable(identifier), text, emotion: nullable(text), plotPointId: identifier })),
    })),
  }),
});
const unavailable = object({ available: oneOf(false), message: text });
export const episodeSnapshot: Decoder = value => record(value).available === false ? unavailable(value) : availableEpisodeSnapshot(value);
export const scriptSnapshot: Decoder = value => record(value).available === false ? unavailable(value) : script(value);
