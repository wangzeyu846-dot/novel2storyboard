/** 纯数据白名单；文本用普通 React 元素显示，不提供 HTML、URL、事件或资料预览能力。 */
export type ReportInline = { kind: "text" | "code"; text: string }
  | { kind: "strong" | "emphasis" | "strike"; children: ReportInline[] }
  | { kind: "break" };
export type ReportBlock =
  | { kind: "heading"; level: 1 | 2 | 3 | 4 | 5 | 6; content: ReportInline[] }
  | { kind: "paragraph"; content: ReportInline[] }
  | { kind: "list"; ordered: boolean; start: number; items: ReportBlock[][] }
  | { kind: "quote"; children: ReportBlock[] }
  | { kind: "table"; header: ReportInline[][]; rows: ReportInline[][][] }
  | { kind: "code"; text: string }
  | { kind: "rule" };
export interface EvaluationReport {
  title: string; sourceName: "report.md"; sourceSha256: string;
  /**
   * Python 从同份固定报告的明确标题/日期/状态组成，例如“第一版 · 2026-11-20 · 已审定”。
   * 任一来源缺失或不可靠时为 null，页面隐藏这一行，严禁自行解析正文或补写演示值。
   * 不用应用版本、文件时间或当前日期代替；原状态行与限制仍完整保留在 blocks。
   * 仅展示历史报告元信息，不是对当前作品质量或审核状态的判断；提取在任务 4 实现。
   */
  metadataLabel: string | null;
  /**
   * 先用完整正文提取 metadataLabel，再移除已提升为 title 的唯一一级标题；日期、状态等行保留。
   * 有 kind 的节点深度不超过 32、总数不超过 50,000；数组不单独计深度。
   */
  blocks: ReportBlock[];
  notices: string[];
}
