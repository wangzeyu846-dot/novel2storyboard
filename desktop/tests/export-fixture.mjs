import { createHash } from "node:crypto";
export const projectId = "12345678-1234-1234-1234-123456789abc";
export const selection = { format: "xlsx", episodeIds: ["E01"], includeUnconfirmed: false };
export const request = { ...selection, revision: "revision-one" };
export function preview() { return {
  revision: "revision-one", projectName: "雨夜", isExample: false, selection: structuredClone(selection),
  episodes: [{ episodeId: "E01", label: "第 1 集", title: "雨夜", shotCount: 1, totalDurationSeconds: 3,
    summaryLabel: "1 镜 · 3 秒", selected: true, selectable: true, unavailableReason: null,
    reviewState: "confirmed", statusLabel: "已确认", needsHuman: false, warnings: [] }],
  selectedEpisodeCount: 1, selectedShotCount: 1, suggestedFileName: "雨夜.xlsx", canExport: true, warnings: [], blockedIssues: [],
}; }
export function document() { return {
  projectName: "雨夜", exportedAt: "2026-11-27", isExample: false, aspectRatio: "16:9", hasUnconfirmed: true,
  warnings: ["含未确认内容"], episodes: [{ label: "第 1 集", title: "雨夜", confirmed: false,
    shotCount: 1, totalDurationSeconds: 3, summaryLabel: "1 镜 · 3 秒", statusLabel: "未确认", warnings: [],
    scenes: [{ label: "第 1 场", locationName: "旧车站", timeOfDayLabel: "夜晚", shots: [{ label: "镜 01",
      durationSeconds: 3, shotSize: "近景", cameraAngle: "平视", cameraMove: "固定", beat: "揭示",
      image: "雨滴落在窗上。", action: "她打开信封。", characters: ["小林：站在窗边"], dialogue: ["小林：终于到了。"],
      sourceParagraphs: ["第 1 章 · 第 2 段：旧信。"], traceNotice: null, statusLabel: "未确认", markers: ["需人工处理（保底）"],
    }] }],
  }],
}; }
export function binary(kind = "xlsx", bytes = Buffer.from("实际文件")) { return { kind, contentBase64: bytes.toString("base64"),
  byteLength: bytes.length, sha256: createHash("sha256").update(bytes).digest("hex"), fileName: kind === "xlsx" ? "雨夜.xlsx" : "雨夜.zip", episodeCount: 1, warnings: [] }; }
export function report() { return { title: "评测报告", sourceName: "report.md", sourceSha256: "a".repeat(64), metadataLabel: null,
  blocks: [{ kind: "paragraph", content: [{ kind: "text", text: "<script>普通文本</script>" }] }], notices: ["历史报告"] }; }
