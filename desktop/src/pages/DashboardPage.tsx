import { useEffect, useState } from "react";
import type { DashboardRange, DashboardResponse, EvaluationDashboard, ProjectSummary } from "../../shared/contracts";
import { dashboard } from "../dashboard";
import { m1 } from "../m1";
import MetricCard, { StateBadge } from "../components/dashboard/MetricCard";
import DashboardCharts, { DateUnknown, ExampleMetrics } from "../components/dashboard/DashboardCharts";
import EvaluationDashboardView from "../components/dashboard/EvaluationDashboard";
import { formatBeijingTime, formatDashboardCount } from "../components/dashboard/dashboard-format";

type Remote<T> = { state: "loading" } | { state: "ready"; data: T } | { state: "failed"; messages: string[] };
const loading: Remote<never> = { state: "loading" };

function nullable(value: number | null): string {
  return formatDashboardCount(value);
}

function MetricSection({ title, description, metrics }: { title: string; description: string; metrics: DashboardResponse["current"] }) {
  if (!metrics.length) return null;
  return <section className="dashboard-metric-section"><div className="dashboard-subheading"><h3>{title}</h3><p>{description}</p></div>
    <div className="dashboard-metric-grid">{metrics.map(metric => <MetricCard key={`${metric.key}-${metric.label}`} metric={metric} />)}</div>
  </section>;
}

function Coverage({ data }: { data: DashboardResponse }) {
  const coverage = data.coverage;
  const entries: [string, string][] = [
    ["范围内作品", nullable(coverage.projectCount)], ["可读作品", nullable(coverage.availableProjects)],
    ["不可用作品", nullable(coverage.unavailableProjects)], ["损坏记录", nullable(coverage.invalidRecords)],
    ["记录缺口", nullable(coverage.gapEvents)], ["模拟响应", nullable(coverage.simulatedResponses)],
    ["未知来源响应", nullable(coverage.unknownSourceResponses)], ["可分桶响应", nullable(coverage.datedResponses)],
  ];
  return <section className="dashboard-coverage" aria-label="记录覆盖说明">
    <div><span className="dashboard-section-index">记录覆盖</span><h2>先确认这些数字能说明什么。</h2>
      <p>{coverage.note}</p></div>
    <dl>{entries.map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="num">{value}</dd></div>)}</dl>
    <div className="dashboard-coverage-times">
      <p><span>记录起始</span><time>{formatBeijingTime(data.recordingSince)}</time></p>
      <p><span>最早可见</span><time>{formatBeijingTime(coverage.earliestVisibleAt)}</time></p>
      <p><span>最近可见</span><time>{formatBeijingTime(coverage.latestVisibleAt)}</time></p>
      <p><span>本次读取</span><time>{formatBeijingTime(data.capturedAt)}</time></p>
      <p><span>历史完整性</span><strong>{coverage.completeHistory ? "完整" : "不完整"}</strong></p>
    </div>
  </section>;
}

function ProjectIssues({ data, projects }: { data: DashboardResponse; projects: ProjectSummary[] }) {
  const groups = [["不可用作品", data.unavailableProjects], ["部分可读作品", data.partialProjects]] as const;
  if (!groups.some(([, issues]) => issues.length)) return null;
  return <div className="dashboard-issue-groups">{groups.map(([title, issues]) => issues.length > 0 &&
    <section key={title} aria-label={title}><h3>{title}</h3><ul>{issues.map(issue => {
      const busy = issue.reason === "busy";
      return <li key={`${issue.projectId}-${issue.reason}`} data-reason={issue.reason}>
        <strong>{projects.find(project => project.projectId === issue.projectId)?.name ?? issue.projectId}</strong>
        <code>{issue.projectId}</code><p>{issue.message}</p>
        {busy && <p className="dashboard-busy">作品正在生成或保存，请稍后刷新</p>}
      </li>;
    })}</ul></section>)}</div>;
}

function Works({ data, projects, scope }: { data: DashboardResponse; projects: ProjectSummary[]; scope: "project" | "all" }) {
  return <div className="dashboard-works-result">
    <div className="dashboard-result-state"><StateBadge state={data.state} />
      <span>{data.isExample ? "当前为只读内置示例" : scope === "all" ? "真实作品汇总，不含内置示例" : "单部作品记录"}</span>
      {data.message && <p>{data.message}</p>}</div>
    <Coverage data={data} />
    <ProjectIssues data={data} projects={projects} />
    <MetricSection title="生成调用与成本" description="响应、token、估算费用和响应耗时均来自所选范围；估算费用不是供应商实扣。" metrics={data.selectedResponses} />
    <MetricSection title="修复、网络与作者操作" description="只展示后端明确记录的次数、比例和耗时，不补算逐次重试或失败费用。" metrics={data.recorded} />
    <MetricSection title="旧调用与旧摘要" description="历史来源单独保留，不与新记录的完整字段口径混称。" metrics={data.legacy} />
    <MetricSection title="当前快照" description="当前人工处理、审核进度和剧集数量只来自当前可读正式产物。" metrics={data.current} />
    <MetricSection title="全时间历史累计" description="日期未知的旧记录仍可进入适用的历史累计。" metrics={data.historical} />
    <DashboardCharts groups={data.groups} trend={data.trend} />
    <DateUnknown count={data.dateUnknownCount} cost={data.dateUnknownCost} />
    {scope === "all" && data.example && <section className="dashboard-example" aria-label="内置示例">
      <div className="dashboard-subheading"><h3>内置示例 · 单独列示</h3><StateBadge state={data.example.state} /></div>
      <p>{data.example.message ?? "示例不进入上方真实作品的统计。"}</p>
      <ExampleMetrics metrics={data.example.current} />
    </section>}
  </div>;
}

export default function DashboardPage() {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [scope, setScope] = useState<"project" | "all">("project");
  const [projectId, setProjectId] = useState<string | null>(null);
  const [range, setRange] = useState<DashboardRange>("all");
  const [refresh, setRefresh] = useState(0);
  const [works, setWorks] = useState<Remote<DashboardResponse>>(loading);
  const [evaluation, setEvaluation] = useState<Remote<EvaluationDashboard>>(loading);

  useEffect(() => {
    let active = true;
    void m1.listProjects().then(result => {
      if (!active) return;
      if (result.ok) {
        setProjects(result.data);
        setProjectId(current => current ?? result.data[0]?.projectId ?? null);
        if (!result.data.length) setScope("all");
      } else {
        setWorks({ state: "failed", messages: result.issues.map(issue => issue.message) });
      }
    }).catch(() => { if (active) setWorks({ state: "failed", messages: ["暂时无法读取作品清单，请稍后刷新。"] }); });
    return () => { active = false; };
  }, [refresh]);

  useEffect(() => {
    if (scope === "project" && projectId === null) return;
    let active = true;
    setWorks(loading);
    const request = scope === "project" ? { scope, range, projectId: projectId as string } : { scope, range };
    void dashboard.getDashboard(request).then(result => {
      if (!active) return;
      setWorks(result.ok ? { state: "ready", data: result.data } :
        { state: "failed", messages: result.issues.map(issue => issue.message) });
    }).catch(() => { if (active) setWorks({ state: "failed", messages: ["暂时无法读取作品数据，请稍后刷新。"] }); });
    return () => { active = false; };
  }, [scope, projectId, range, refresh]);

  useEffect(() => {
    let active = true;
    setEvaluation(loading);
    void dashboard.getEvaluationDashboard().then(result => {
      if (!active) return;
      setEvaluation(result.ok ? { state: "ready", data: result.data } :
        { state: "failed", messages: result.issues.map(issue => issue.message) });
    }).catch(() => { if (active) setEvaluation({ state: "failed", messages: ["暂时无法读取评测数据，请稍后刷新。"] }); });
    return () => { active = false; };
  }, [refresh]);

  return <div className="dashboard-page">
    <div className="dashboard-controls" aria-label="看板范围">
      <div className="dashboard-control-group"><span>作品范围</span><div className="dashboard-segments">
        <button type="button" aria-pressed={scope === "project"} onClick={() => setScope("project")}>单部作品</button>
        <button type="button" aria-pressed={scope === "all"} onClick={() => setScope("all")}>全部作品</button>
      </div></div>
      {scope === "project" && <label className="dashboard-project-select"><span>选择作品</span>
        <select className="input" aria-label="选择作品" value={projectId ?? ""} onChange={event => setProjectId(event.target.value)}>
          {!projectId && <option value="">暂无作品</option>}
          {projects.map(project => <option key={project.projectId} value={project.projectId}>{project.name}{project.isExample ? "（内置示例）" : ""}</option>)}
        </select></label>}
      <div className="dashboard-control-group"><span>统计范围</span><div className="dashboard-segments">
        <button type="button" aria-pressed={range === "all"} onClick={() => setRange("all")}>全部时间</button>
        <button type="button" aria-pressed={range === "last7Days"} onClick={() => setRange("last7Days")}>近 7 天</button>
      </div></div>
      <p>日趋势固定为北京时间近七天；上方范围只改变主卡统计。</p>
      <button className="btn btn-small dashboard-refresh" type="button" onClick={() => setRefresh(value => value + 1)}>刷新数据</button>
    </div>

    <section className="dashboard-works" aria-label="作品数据">
      <div className="dashboard-section-heading"><div><span className="dashboard-section-index">作品区</span><h2>作品数据</h2></div></div>
      {works.state === "loading" && <div className="dashboard-loading" role="status">正在读取作品数据…</div>}
      {works.state === "failed" && <div className="dashboard-unavailable" role="alert"><h2>作品数据暂不可用</h2>
        <span>暂不可用</span>{works.messages.map(message => <p key={message}>{message}</p>)}</div>}
      {works.state === "ready" && <Works data={works.data} projects={projects} scope={scope} />}
    </section>

    {evaluation.state === "loading" && <section className="dashboard-evaluation" aria-label="评测数据"><h2>评测数据</h2>
      <div className="dashboard-loading" role="status">正在读取评测数据…</div></section>}
    {evaluation.state === "failed" && <section className="dashboard-evaluation" aria-label="评测数据"><h2>评测数据</h2>
      <p className="dashboard-evaluation-notice">独立保存的实验结果，<strong>不是当前作品的质量评分</strong>。</p>
      <div className="dashboard-unavailable" role="alert"><h3>评测数据暂不可用</h3><span>暂不可用</span>
        {evaluation.messages.map(message => <p key={message}>{message}</p>)}</div></section>}
    {evaluation.state === "ready" && <EvaluationDashboardView data={evaluation.data} />}
  </div>;
}
