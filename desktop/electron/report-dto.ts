import { array, bool, exactObject, invalid, nullable, oneOf, positiveCount, record, strings, text, type Decoder } from "./dto-schema.js";
import { bounded, nonempty } from "./export-input.js";

function checkTree(value: unknown): void {
  const stack: [unknown, number][] = [[value, 0]];
  let count = 0;
  while (stack.length) {
    const [item, parent] = stack.pop()!;
    if (Array.isArray(item)) { for (const child of item) stack.push([child, parent]); }
    else if (item && typeof item === "object") {
      const object = record(item);
      const depth = parent + (Object.hasOwn(object, "kind") ? 1 : 0);
      if (depth > 32 || (Object.hasOwn(object, "kind") && ++count > 50000)) invalid();
      for (const child of Object.values(object)) stack.push([child, depth]);
    }
  }
}
const inline: Decoder = value => {
  const kind = record(value).kind;
  if (kind === "text" || kind === "code") return exactObject({ kind: oneOf(kind), text })(value);
  if (kind === "break") return exactObject({ kind: oneOf(kind) })(value);
  return exactObject({ kind: oneOf("strong", "emphasis", "strike"), children: array(inline) })(value);
};
const block: Decoder = value => {
  const kind = record(value).kind;
  const content = array(inline);
  switch (kind) {
    case "heading": return exactObject({ kind: oneOf(kind), level: value => Number.isInteger(value) && Number(value) >= 1 && Number(value) <= 6 ? value : invalid(), content })(value);
    case "paragraph": return exactObject({ kind: oneOf(kind), content })(value);
    case "list": return exactObject({ kind: oneOf(kind), ordered: bool, start: positiveCount, items: array(array(block)) })(value);
    case "quote": return exactObject({ kind: oneOf(kind), children: array(block) })(value);
    case "table": return exactObject({ kind: oneOf(kind), header: array(content), rows: array(array(content)) })(value);
    case "code": return exactObject({ kind: oneOf(kind), text })(value);
    case "rule": return exactObject({ kind: oneOf(kind) })(value);
    default: return invalid();
  }
};
export const evaluationReport: Decoder = value => {
  bounded(value, 24 * 1024 * 1024);
  checkTree(record(value).blocks);
  return exactObject({ title: text, sourceName: oneOf("report.md"),
    sourceSha256: value => typeof value === "string" && /^[0-9a-f]{64}$/.test(value) ? value : invalid(),
    metadataLabel: nullable(nonempty), blocks: array(block), notices: strings })(value);
};
