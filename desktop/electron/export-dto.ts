import { createHash } from "node:crypto";
import type { ExportDocument, ExportPreview, PreparedExport } from "../shared/contracts.js";
import { array, bool, count, exactObject, invalid, issues, nullable, number, oneOf, record, strings, text, type Decoder } from "./dto-schema.js";
import { bounded, exportEpisodeId, exportSelection, nonempty } from "./export-input.js";

export const EXPORT_LIMIT = 16 * 1024 * 1024;
export const fileName: Decoder = value => typeof value === "string" && value.trim() && !/[\/\\\0]/.test(value)
  && value !== "." && value !== ".." ? value : invalid();
const sha: Decoder = value => typeof value === "string" && /^[0-9a-f]{64}$/.test(value) ? value : invalid();
const stats = { shotCount: count, totalDurationSeconds: number, summaryLabel: nonempty };
const option = exactObject({ episodeId: exportEpisodeId, label: nonempty, title: text,
  shotCount: nullable(count), totalDurationSeconds: nullable(number), summaryLabel: nullable(nonempty),
  selected: bool, selectable: bool, unavailableReason: nullable(nonempty),
  reviewState: oneOf("confirmed", "unconfirmed", "unavailable"), statusLabel: nonempty, needsHuman: bool, warnings: strings });
const resolved: Decoder = value => {
  const decoded = exportSelection(value);
  return decoded.episodeIds === null ? invalid() : decoded;
};
export const exportPreview: Decoder = value => {
  bounded(value, 24 * 1024 * 1024);
  const result = exactObject({ revision: nonempty, projectName: text, isExample: bool, selection: resolved,
    episodes: array(option), selectedEpisodeCount: count, selectedShotCount: count,
    suggestedFileName: fileName, canExport: bool, warnings: strings, blockedIssues: issues })(value) as ExportPreview;
  for (const item of result.episodes) {
    const absent = [item.shotCount, item.totalDurationSeconds, item.summaryLabel].filter(v => v === null).length;
    if (absent !== 0 && absent !== 3) return invalid();
    if (item.selectable ? item.unavailableReason !== null || item.reviewState === "unavailable" || absent > 0
      : item.unavailableReason === null || item.selected) return invalid();
  }
  return result;
};
const seconds: Decoder = value => (number(value) as number) >= 1 ? value : invalid();
const shot = exactObject({ label: text, durationSeconds: seconds, shotSize: text, cameraAngle: text, cameraMove: text,
  beat: text, image: text, action: text, characters: strings, dialogue: strings, sourceParagraphs: strings,
  traceNotice: nullable(text), statusLabel: text, markers: strings });
const scene = exactObject({ label: text, locationName: nullable(text), timeOfDayLabel: nullable(text), shots: array(shot) });
const episode = exactObject({ label: text, title: text, confirmed: bool, ...stats, statusLabel: text,
  warnings: strings, scenes: array(scene) });
export function exportDocument(value: unknown): ExportDocument {
  bounded(value, EXPORT_LIMIT);
  return exactObject({ projectName: text, exportedAt: text, isExample: bool, hasUnconfirmed: bool,
    aspectRatio: oneOf("9:16", "16:9"), warnings: strings, episodes: array(episode) })(value) as ExportDocument;
}
export const preparedExport: Decoder = value => {
  bounded(value, 24 * 1024 * 1024);
  const base = { fileName, episodeCount: count, warnings: strings };
  if (record(value).kind === "pdf") return exactObject({ ...base, kind: oneOf("pdf"), document: exportDocument })(value);
  const result = exactObject({ ...base, kind: oneOf("xlsx", "json"), contentBase64: nonempty, byteLength: count, sha256: sha })(value) as PreparedExport;
  if (result.kind === "pdf") return invalid();
  if (result.byteLength < 1 || result.byteLength > EXPORT_LIMIT) return invalid();
  const bytes = Buffer.from(result.contentBase64, "base64");
  if (bytes.length !== result.byteLength || bytes.toString("base64") !== result.contentBase64
    || createHash("sha256").update(bytes).digest("hex") !== result.sha256) return invalid();
  return result;
};
