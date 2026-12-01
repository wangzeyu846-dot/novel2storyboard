import type { Issue, UnitStatus } from "../shared/contracts";

export function money(value: number | null): string {
  return value === null ? "未收录" : `¥ ${value.toFixed(2)}`;
}

export function issueText(issues: Issue[]): string {
  return issues.map(issue => issue.message).join("；");
}

export function updatedAt(value: string): string {
  const date = new Date(value);
  return new Intl.DateTimeFormat("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
}

export function statusClass(status: UnitStatus | "mixed"): string {
  if (status === "done") return "done";
  if (status === "approved") return "approved";
  if (status === "running") return "running";
  if (status === "awaiting_review") return "review";
  if (status === "failed") return "failed";
  return "idle";
}

export function statusLabel(status: UnitStatus | "mixed"): string {
  const labels = { pending: "未开始", running: "进行中", done: "已完成", awaiting_review: "等待确认",
    approved: "已确认", failed: "需处理", mixed: "部分完成" };
  return labels[status];
}
