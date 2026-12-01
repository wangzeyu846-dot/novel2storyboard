import type { ExportRequest, ExportSelection } from "../shared/contracts.js";
import { array, bool, exactObject, invalid, nullable, oneOf, type Decoder } from "./dto-schema.js";

export const nonempty: Decoder = value => typeof value === "string" && value.trim() && !value.includes("\0") ? value : invalid();
export const exportEpisodeId: Decoder = value => typeof value === "string" && value.length <= 100 && /^E[0-9]{2,}$/.test(value) ? value : invalid();
export const exportFormat = oneOf("xlsx", "pdf", "json");
const ids: Decoder = value => {
  const decoded = array(exportEpisodeId)(value) as string[];
  return decoded.length === new Set(decoded).size ? decoded : invalid();
};
const selectionShape = { format: exportFormat, episodeIds: nullable(ids), includeUnconfirmed: bool };
export function bounded(value: unknown, limit: number): void {
  try { if (Buffer.byteLength(JSON.stringify(value)) <= limit) return; } catch { /* 环或超深对象直接拒绝。 */ }
  invalid();
}
export function exportSelection(value: unknown): ExportSelection {
  bounded(value, 1024 * 1024);
  return exactObject(selectionShape)(value) as ExportSelection;
}
export function exportRequest(value: unknown): ExportRequest {
  bounded(value, 1024 * 1024);
  return exactObject({ ...selectionShape, revision: nonempty })(value) as ExportRequest;
}
