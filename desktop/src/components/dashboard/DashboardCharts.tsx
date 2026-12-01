import type { DashboardDay, DashboardGroup, DashboardMetric } from "../../../shared/contracts";
import MetricCard, { StateBadge } from "./MetricCard";
import { formatDashboardCount, metricValue } from "./dashboard-format";

function BarGroups({ title, groups, metricKey }: {
  title: string;
  groups: DashboardGroup[];
  metricKey: "responses" | "estimated_cost";
}) {
  const rows = groups.flatMap(group => group.metrics.filter(metric => metric.key === metricKey)
    .map(metric => ({ name: group.name, metric })));
  const values = rows.map(row => row.metric.value).filter((value): value is number => value !== null);
  const maximum = values.length ? Math.max(...values) : 0;
  return <section className="dashboard-chart-panel" aria-label={title}>
    <h3>{title}</h3>
    <p className="dashboard-chart-caption">仅比较同一量纲；条形长度只辅助阅读，精确值以文字为准。</p>
    {rows.length === 0 ? <div className="dashboard-chart-empty">暂无可展示的分组记录</div> : <ul className="dashboard-bars">
      {rows.map(({ name, metric }, index) => <li key={`${name}-${index}`}>
        <div className="dashboard-bar-label"><span title={name}>{name}</span><StateBadge state={metric.state} /></div>
        <div className="dashboard-bar-row"><div className="dashboard-bar-track" aria-hidden="true">
          {metric.value !== null && maximum > 0 && <span style={{ width: `${Math.max(2, metric.value / maximum * 100)}%` }} />}
        </div><strong className="num">{metricValue(metric)}</strong></div>
        <p>{metric.note}</p>
      </li>)}
    </ul>}
  </section>;
}

function TrendPanel({ title, days, kind }: { title: string; days: DashboardDay[]; kind: "responses" | "estimatedCost" }) {
  const metrics = days.map(day => day[kind]);
  const values = metrics.map(metric => metric.value).filter((value): value is number => value !== null);
  const drawable = days.length > 1 && values.length > 1;
  const maximum = values.length ? Math.max(...values) : 0;
  const minimum = values.length ? Math.min(...values) : 0;
  const points = drawable ? days.map((day, index) => {
    const value = day[kind].value;
    if (value === null) return null;
    const x = 28 + index * (564 / (days.length - 1));
    const y = maximum === minimum ? 75 : 125 - (value - minimum) / (maximum - minimum) * 100;
    return { x, y };
  }) : [];
  let continuesSegment = false;
  const path = points.map(point => {
    if (!point) { continuesSegment = false; return ""; }
    const command = continuesSegment ? "L" : "M";
    continuesSegment = true;
    return `${command} ${point.x} ${point.y}`;
  }).join(" ");
  return <section className="dashboard-chart-panel dashboard-trend-panel" aria-label={title}>
    <h3>{title}</h3>
    <p className="dashboard-chart-caption">北京时间自然日；图形与逐日文字使用同一份服务端结果。</p>
    {!drawable ? <div className="dashboard-chart-empty dashboard-empty-trend">暂无足够的已知数据绘制趋势，不补零线</div> :
      <svg className="dashboard-trend" viewBox="0 0 620 150" role="img" aria-label={`${title}折线图`}>
        <line x1="28" x2="592" y1="125" y2="125" className="dashboard-grid" />
        <line x1="28" x2="592" y1="75" y2="75" className="dashboard-grid" />
        <line x1="28" x2="592" y1="25" y2="25" className="dashboard-grid" />
        <path d={path} className="dashboard-trend-line" />
        {points.map((point, index) => point && <circle key={days[index].date} cx={point.x} cy={point.y} r="4" />)}
      </svg>}
    {days.length > 0 && <ul className="dashboard-days">
      {days.map(day => { const metric = day[kind]; return <li className="dashboard-day" key={day.date}>
        <time>{day.date}</time><strong className="num">{metricValue(metric)}</strong>
        <span>未知作品数 {formatDashboardCount(day.unknownProjectCount)}</span><StateBadge state={metric.state} />
      </li>; })}
    </ul>}
  </section>;
}

export default function DashboardCharts({ groups, trend }: { groups: DashboardGroup[]; trend: DashboardDay[] }) {
  return <>
    <div className="dashboard-chart-grid">
      <BarGroups title="模型响应 · 按步骤" groups={groups.filter(group => group.dimension === "node")} metricKey="responses" />
      <BarGroups title="估算费用 · 按模型" groups={groups.filter(group => group.dimension === "model")} metricKey="estimated_cost" />
    </div>
    <div className="dashboard-chart-grid">
      <TrendPanel title="近七日 · 模型响应" days={trend} kind="responses" />
      <TrendPanel title="近七日 · 估算费用" days={trend} kind="estimatedCost" />
    </div>
  </>;
}

export function DateUnknown({ count, cost }: { count: number | null; cost: DashboardMetric }) {
  return <aside className="dashboard-date-unknown" aria-label="日期未知记录">
    <div><strong>日期未知</strong><span>保留在适用历史指标与分组中，不归入任何一天。</span></div>
    <p><span>{count === null ? "数量未知" : `${formatDashboardCount(count)} 次响应`}</span>
      <span>{cost.value === null ? "费用未知" : `估算费用 ${metricValue(cost)}`}</span></p>
    <StateBadge state={cost.state} /><small>{cost.note}</small>
  </aside>;
}

export function ExampleMetrics({ metrics }: { metrics: DashboardMetric[] }) {
  return <div className="dashboard-inline-metrics">{metrics.map(metric => <MetricCard key={metric.key} metric={metric} compact />)}</div>;
}
