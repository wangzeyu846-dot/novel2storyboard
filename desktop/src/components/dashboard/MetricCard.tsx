import type { DashboardMetric, DashboardMetricState } from "../../../shared/contracts";
import { formatDashboardCount, formatDashboardFraction, metricValue } from "./dashboard-format";

export const dashboardStateLabels: Record<DashboardMetricState, string> = {
  ok: "正常", empty: "无样本", unrecorded: "未记录", unknown: "未知", partial: "部分记录", unavailable: "不可用",
};

const stateSymbols: Record<DashboardMetricState, string> = {
  ok: "●", empty: "○", unrecorded: "◌", unknown: "◇", partial: "◨", unavailable: "×",
};

export function StateBadge({ state }: { state: DashboardMetricState }) {
  return <span className={`dashboard-state state-${state}`} data-symbol={stateSymbols[state]}>{dashboardStateLabels[state]}</span>;
}

export default function MetricCard({ metric, evaluation = false, compact = false }: {
  metric: DashboardMetric;
  evaluation?: boolean;
  compact?: boolean;
}) {
  const hasFraction = metric.denominator !== null;
  const hasUnknownRatioDenominator = metric.denominator === null && (metric.unit === "percent" || metric.unit === "score");
  return <article className={`dashboard-metric-card state-${metric.state}${compact ? " compact" : ""}`} data-state={metric.state}>
    <div className="dashboard-metric-heading"><h4>{metric.label}</h4><StateBadge state={metric.state} /></div>
    <p className="dashboard-metric-value num">{metricValue(metric, evaluation)}</p>
    <div className="dashboard-metric-meta">
      {hasFraction && <span>分子 / 分母：{formatDashboardFraction(metric.numerator, metric.unit, "numerator")}
        {" / "}{formatDashboardFraction(metric.denominator, metric.unit, "denominator")}</span>}
      {hasUnknownRatioDenominator && <span>分母：未知</span>}
      {metric.knownCount !== null && <span>{evaluation ? "有效样本" : "已知数量"}：{formatDashboardCount(metric.knownCount)}</span>}
      {evaluation && metric.unknownCount !== null && <span>排除 {formatDashboardCount(metric.unknownCount)} 个样本</span>}
      {!evaluation && metric.unknownCount !== null && <span>未知数量：{formatDashboardCount(metric.unknownCount)}</span>}
      {!evaluation && metric.unknownCount === null && metric.state === "partial" && <span>未知数量：无法核实</span>}
    </div>
    <p className="dashboard-metric-note">{metric.note || "没有补充口径说明。"}</p>
  </article>;
}
