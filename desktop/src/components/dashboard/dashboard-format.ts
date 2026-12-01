import type { DashboardMetric, DashboardUnit } from "../../../shared/contracts";

// 所有看板数字只在这里做文字格式化；原始 metric.value 仍供图形位置使用，不在此回写或参与统计。
const formatters = {
  integer: new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 }),
  percent: new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 1, useGrouping: false }),
  score: new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: false }),
  yuan: new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 4 }),
};

const unitLabels: Record<DashboardUnit, string> = {
  count: "次", token: "token", yuan: "元", ms: "毫秒", percent: "%", score: "分", shot: "镜", episode: "集",
};

export function formatDashboardNumber(value: number, unit: DashboardUnit): string {
  if (unit === "percent") return formatters.percent.format(value);
  if (unit === "score") return formatters.score.format(value);
  if (unit === "yuan") return formatters.yuan.format(value);
  return formatters.integer.format(value);
}

export function formatDashboardCount(value: number | null): string {
  return value === null ? "未知" : formatDashboardNumber(value, "count");
}

export function formatDashboardFraction(value: number | null, unit: DashboardUnit, part: "numerator" | "denominator"): string {
  if (value === null) return "未知";
  // 分母和百分比分子按计数显示，整数评分总分也省略小数位。
  if (part === "denominator" || unit === "percent" || (unit === "score" && Number.isInteger(value))) {
    return formatDashboardCount(value);
  }
  return formatDashboardNumber(value, unit);
}

export function metricValue(metric: Pick<DashboardMetric, "value" | "unit" | "state" | "denominator">, evaluation = false): string {
  const { value, unit, state, denominator } = metric;
  if (state === "unavailable") return "暂不可用";
  if (value === null) {
    if (denominator === 0) return evaluation ? "暂无数据（有效样本为 0）" : "暂无数据";
    if (state === "unknown" || state === "partial") return "未知";
    if (state === "unrecorded") return "未记录";
    return "暂无数据";
  }
  const number = formatDashboardNumber(value, unit);
  if (unit === "yuan") return `¥ ${number}`;
  if (unit === "percent") return `${number}%`;
  return `${number} ${unitLabels[unit]}`;
}

const beijingTime = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

export function formatBeijingTime(value: string | null): string {
  if (value === null || !Number.isFinite(Date.parse(value))) return "未知";
  const parts = beijingTime.formatToParts(new Date(value));
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find(item => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")} ${part("hour")}:${part("minute")}`;
}
