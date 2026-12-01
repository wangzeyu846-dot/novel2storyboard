import type { DashboardEvaluationGroup, EvaluationDashboard as EvaluationData } from "../../../shared/contracts";
import MetricCard from "./MetricCard";
import { formatDashboardCount, formatDashboardNumber, metricValue } from "./dashboard-format";

const annotationLabels = { author: "作者本人", ai_assisted: "AI 助手代标注" } as const;

function identityEntries(group: DashboardEvaluationGroup): [string, string][] {
  const { identity } = group;
  return [
    ["评测集", identity.datasetName ?? "未知"], ["评测集版本", identity.datasetVersion ?? "未知"],
    ["评测集指纹", identity.datasetFingerprint ?? "未知"], ["节点", identity.node ?? "未知"],
    ["评分卡指纹", identity.rubricFingerprint ?? "未知"], ["实验", identity.experiment ?? "未知"],
    ["配置版本", identity.configVersion ?? "未知"], ["重复编号", identity.repeat === null ? "未知" : String(identity.repeat)],
    ["评委模型", identity.judgeModel ?? "未知"], ["数据日期", identity.dataDate ?? "未知"],
    ["标注来源", identity.annotationSource ? annotationLabels[identity.annotationSource] : "未知"],
    ["样本数", formatDashboardCount(group.sampleCount)], ["变体", group.variant ?? "未知"],
    ["评委节点", group.judgeNode ?? "未知"], ["校准类型", group.calibrationKind ?? "未知"],
  ];
}

function EvaluationGroup({ group, index }: { group: DashboardEvaluationGroup; index: number }) {
  const categories = [
    ["程序指标", group.program], ["评委维度均分", group.judge],
    ["人工与评委完全一致率", group.exact], ["人工与评委相差不超过 1 分", group.withinOne],
  ] as const;
  return <details className="evaluation-group">
    <summary className="evaluation-group-heading">
      <span className="evaluation-summary-marker" aria-hidden="true" />
      <span className="dashboard-section-index evaluation-summary-index">实验 {String(index + 1).padStart(2, "0")}</span>
      <span className="evaluation-summary-name">{group.identity.experiment ?? "未命名实验"}</span>
      <span className="evaluation-summary-context">{group.variant ?? "未知变体"} · {group.identity.node ?? "未知节点"}</span>
      <strong className="evaluation-rubric">{group.rubricVersionLabel}</strong>
      <span className="evaluation-sample-count">样本数 {formatDashboardCount(group.sampleCount)}</span>
      <span className="evaluation-summary-judges" aria-label="评委维度均分">{group.judge.map(metric =>
        <span key={`${metric.key}-${metric.label}`}>{metric.label} <strong className="num">{metricValue(metric, true)}</strong></span>)}</span>
    </summary>
    <div className="evaluation-details-body">
      <dl className="evaluation-identity">{identityEntries(group).map(([label, value]) => {
        const key = label === "评测集" ? "datasetName" : label === "评测集版本" ? "datasetVersion" :
          label === "评测集指纹" ? "datasetFingerprint" : label === "评分卡指纹" ? "rubricFingerprint" :
          label === "样本数" ? "sampleCount" : label === "节点" ? "node" : label === "实验" ? "experiment" :
          label === "配置版本" ? "configVersion" : label === "重复编号" ? "repeat" : label === "评委模型" ? "judgeModel" :
          label === "数据日期" ? "dataDate" : label === "标注来源" ? "annotationSource" : null;
        return <div key={label}><dt>{label}</dt><dd>{value}{key && group.unknownReasons[key] ?
          <small>{group.unknownReasons[key]}</small> : null}</dd></div>;
      })}</dl>
      <div className="evaluation-metric-groups">{categories.map(([title, metrics]) => <section key={title} aria-label={title}>
        <h4>{title}</h4>{metrics.length ? <div className="evaluation-metrics">{metrics.map(metric =>
          <MetricCard key={`${metric.key}-${metric.label}`} metric={metric} evaluation compact />)}</div> :
          <p className="dashboard-chart-empty">本组没有该类指标</p>}
      </section>)}</div>
      <div className="evaluation-limitations"><strong>限制与来源</strong>
        <ul>{group.limitations.map(item => <li key={item}>{item}</li>)}</ul>
        <p>不同评测集、评分卡、节点、实验和重复编号不混合。</p>
        {group.sourceSha256s.map(sha => <code key={sha}>来源 SHA-256：{sha}</code>)}
      </div>
    </div>
  </details>;
}

export default function EvaluationDashboard({ data }: { data: EvaluationData }) {
  return <section className="dashboard-evaluation" aria-label="评测数据">
    <div className="dashboard-section-heading"><div><span className="dashboard-section-index">独立实验区</span>
      <h2>评测数据</h2></div><span className="dashboard-schema">结构版本 {data.schemaVersion ?? "未知"}</span></div>
    <p className="dashboard-evaluation-notice">这里展示独立保存的实验结果，<strong>不是当前作品的质量评分</strong>，也不代表作者满意度或艺术质量。</p>
    {data.state === "unavailable" ? <div className="dashboard-unavailable" role="status">
      <h3>评测数据暂不可用</h3><span>暂不可用</span><p>{data.message ?? "评测结果当前不可读，请稍后刷新。"}</p>
    </div> : data.groups.length === 0 ? <div className="dashboard-chart-empty">暂无已保存的评测组</div> :
      data.groups.map((group, index) => <EvaluationGroup key={`${group.identity.experiment}-${index}`} group={group} index={index} />)}
    {data.sources.length > 0 && <details className="evaluation-sources"><summary>查看随附来源</summary>
      <ul>{data.sources.map(source => <li key={source.sha256}><code>{source.sha256}</code>
        <span>{formatDashboardNumber(source.sizeBytes, "count")} 字节</span></li>)}</ul>
    </details>}
  </section>;
}
