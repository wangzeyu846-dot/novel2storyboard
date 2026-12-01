import type { AdaptationParameters, Issue } from "./contracts.js";

export type ExportFormat = "xlsx" | "pdf" | "json";
export interface ExportSelection {
  format: ExportFormat;
  /** null 请求服务端选择当前允许的全部集；[] 明确表示未选集，不能导出。 */
  episodeIds: string[] | null;
  /** 页面初次为 false；打开后也不替作者确认内容。 */
  includeUnconfirmed: boolean;
}
export interface ExportEpisodeOption {
  episodeId: string; label: string; title: string;
  /** Python 统计当前实际镜头与 duration_sec 之和，不由页面计算；不可读时三项同为 null。 */
  shotCount: number | null; totalDurationSeconds: number | null; summaryLabel: string | null;
  selected: boolean; selectable: boolean;
  /** 不可选时必有中文原因；可选时为 null。 */
  unavailableReason: string | null;
  reviewState: "confirmed" | "unconfirmed" | "unavailable";
  statusLabel: string; needsHuman: boolean; warnings: string[];
}
export interface ExportPreview {
  revision: string; projectName: string; isExample: boolean;
  /** 预览返回已展开列表，不再为 null；业务范围由 Python 核对。 */
  selection: ExportSelection;
  episodes: ExportEpisodeOption[];
  selectedEpisodeCount: number; selectedShotCount: number;
  suggestedFileName: string; canExport: boolean;
  warnings: string[]; blockedIssues: Issue[];
}
export interface ExportRequest extends ExportSelection { revision: string }
/** 主进程保存成功后组装，不是 Python 的 prepare 响应，也不是后台任务。 */
export type ExportResult = { status: "cancelled" } | {
  status: "saved"; fileName: string; format: ExportFormat;
  /** 主进程内存签发；仅本次应用会话且发起窗口存续时有效，重复定位不消耗 ID。 */
  exportId: string;
  /** 仅显示：桌面、下载、~/Documents 或“文件夹「父目录名」”；不能用来打开文件。 */
  saveLocationLabel: string;
  episodeCount: number; warnings: string[];
};
/** 仅表示系统定位请求已发出，不保证访达实际呈现。 */
export interface RevealExportResult { status: "requested" }

/** 以下仅供 Python→主进程使用，页面 API 不返回这些文件内容。 */
export interface ExportShot {
  label: string; durationSeconds: number;
  shotSize: string; cameraAngle: string; cameraMove: string; beat: string;
  image: string; action: string; characters: string[]; dialogue: string[];
  sourceParagraphs: string[]; traceNotice: string | null;
  statusLabel: string; markers: string[];
}
export interface ExportScene {
  label: string; locationName: string | null; timeOfDayLabel: string | null;
  /** 无来源的场信息不显示；当前数据没有内外景字段，不能推断。 */
  shots: ExportShot[];
}
export interface ExportEpisode {
  label: string; title: string; confirmed: boolean;
  shotCount: number; totalDurationSeconds: number; summaryLabel: string;
  statusLabel: string; warnings: string[]; scenes: ExportScene[];
}
export interface ExportDocument {
  projectName: string; exportedAt: string; isExample: boolean;
  /** Python 从同次 Captured.parameters 取当前项目画幅；不是历史生成值或 PDF 纸张方向。 */
  aspectRatio: AdaptationParameters["aspectRatio"];
  hasUnconfirmed: boolean; warnings: string[]; episodes: ExportEpisode[];
}
export type PreparedExport = {
  kind: "xlsx" | "json"; contentBase64: string; byteLength: number; sha256: string;
  fileName: string; episodeCount: number; warnings: string[];
} | {
  kind: "pdf"; document: ExportDocument;
  fileName: string; episodeCount: number; warnings: string[];
};
