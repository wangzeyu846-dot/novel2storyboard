import type { Review1Change } from "../shared/contracts.js";
import { array, exactObject, identifier, integer, invalid, nullable, oneOf, pair, record, strings, text, type Decoder } from "./dto-schema.js";

// 只检查传输形状与定位键；占位、段落顺序、空集合和取舍关系仍由 Python 判断。
const basis = oneOf("from_text", "inferred");
const decoders: Record<string, Decoder> = {
  upsertPlotPoint: exactObject({ kind: oneOf("upsertPlotPoint"), chapter: integer, plotPointId: nullable(identifier),
    values: exactObject({ summary: text, paragraphs: pair(integer), importance: oneOf("core", "supporting", "color"),
      characters: strings, location: nullable(text) }) }),
  deletePlotPoint: exactObject({ kind: oneOf("deletePlotPoint"), chapter: integer, plotPointId: identifier }),
  updateCharacter: exactObject({ kind: oneOf("updateCharacter"), characterId: identifier,
    values: exactObject({ name: text, aliases: strings, role: oneOf("protagonist", "supporting", "minor", "extra"),
      appearance: text, appearanceBasis: basis, defaultOutfit: text, outfitBasis: basis, personality: nullable(text) }) }),
  updateLocation: exactObject({ kind: oneOf("updateLocation"), locationId: identifier,
    values: exactObject({ name: text, aliases: strings, description: text, descriptionBasis: basis }) }),
  updateEpisode: exactObject({ kind: oneOf("updateEpisode"), episodeId: identifier,
    values: exactObject({ title: text, synopsis: text, hook: text, plotPointIds: array(identifier) }) }),
  updateDecision: value => {
    const input = { ...record(value) };
    if (input.reason === undefined) delete input.reason;
    const shape: Record<string, Decoder> = { kind: oneOf("updateDecision"), plotPointId: identifier,
      decision: oneOf("keep", "merge", "drop"), mergedInto: nullable(identifier) };
    // 不把省略转成 null，否则会清掉用户未编辑的旧理由。
    if (Object.hasOwn(input, "reason")) shape.reason = nullable(text);
    return exactObject(shape)(input);
  },
};

export function review1Change(value: unknown): Review1Change {
  const kind = record(value).kind;
  if (typeof kind !== "string" || !Object.hasOwn(decoders, kind)) return invalid();
  return decoders[kind](value) as Review1Change;
}
