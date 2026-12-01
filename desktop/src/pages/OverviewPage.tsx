import { useCallback, useEffect, useRef, useState } from "react";
import type { CostQuote, JobSnapshot, JobState, ProjectOverview, ProjectSummary } from "../../shared/contracts";
import Icon from "../components/Icon";
import QuoteCard from "../components/QuoteCard";
import ExportDialog from "../components/ExportDialog";
import { issueText, money, statusClass, statusLabel } from "../format";
import { m1 } from "../m1";
import { hasM2Method } from "../m2";
import "../overview.css";

const jobLabels: Record<JobState, string> = { starting: "正在启动", running: "运行中", stop_requested: "已请求停止",
  cancelled: "已在边界停止", finished: "本次运行完成", failed: "运行失败", interrupted: "运行已中断" };
const nodeNumbers = ["01", "02", "03", "审 01", "05", "06", "审 02"];

export default function OverviewPage({ project, quoteRequest, exportRequest, onBack, onRemoved, onState, onReviewState, onGoToStoryboard }: {
  project: ProjectSummary;
  quoteRequest: number;
  exportRequest: number;
  onBack(): void;
  onRemoved(): void;
  onState(canRun: boolean, label: string): void;
  onReviewState(available: boolean, reason: string, readOnly: boolean): void;
  onGoToStoryboard(): void;
}) {
  const [overview, setOverview] = useState<ProjectOverview | null>(null);
  const [job, setJob] = useState<JobSnapshot | null>(null);
  const [quote, setQuote] = useState<CostQuote | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const requestId = useRef<string | null>(null);

  const reload = useCallback(async () => {
    const result = await m1.getProjectOverview(project.projectId);
    if (result.ok) { setOverview(result.data); setError(""); }
    else setError(issueText(result.issues));
  }, [project.projectId]);
  useEffect(() => { void reload(); }, [reload]);
  useEffect(() => {
    let active = true;
    onReviewState(false, "正在检查审核点快照", true);
    void m1.getReview1Snapshot(project.projectId).then(result => {
      if (!active) return;
      const readOnly = result.ok ? result.data.readOnly || !hasM2Method("editReview1") : true;
      onReviewState(result.ok, result.ok ? `审核点 1 ${readOnly ? "只读" : "可编辑"}快照已就绪` : issueText(result.issues), readOnly);
    });
    return () => { active = false; };
  }, [project.projectId, onReviewState]);

  useEffect(() => {
    const jobId = overview?.activeJobId;
    if (!jobId) return;
    let active = true;
    void m1.getJob(jobId).then(result => {
      if (active && result.ok) setJob(result.data);
      else if (active && !result.ok) setError(issueText(result.issues));
    });
    const unsubscribe = m1.watchJob(jobId, 0, message => {
      if (!active) return;
      if (message.kind === "error") { setError(issueText(message.issues)); return; }
      const snapshot = message.kind === "event" ? message.event.snapshot : message.snapshot;
      setJob(snapshot);
      if (["finished", "cancelled", "failed", "interrupted"].includes(snapshot.state)) void reload();
    });
    return () => { active = false; unsubscribe(); };
  }, [overview?.activeJobId, reload]);

  useEffect(() => {
    onState(Boolean(overview?.canRun && !overview.activeJobId), job ? jobLabels[job.state] : overview?.project.stageLabel ?? "读取中");
  }, [overview, job, onState]);

  async function prepareQuote() {
    if (!overview?.canRun || overview.activeJobId) return;
    setBusy(true); setError("");
    const result = await m1.estimateProject(overview.project.projectId, { action: "run" });
    if (result.ok) {
      setQuote(result.data); requestId.current = crypto.randomUUID();
    } else setError(issueText(result.issues));
    setBusy(false);
  }
  useEffect(() => { if (quoteRequest > 0) void prepareQuote(); }, [quoteRequest]);
  useEffect(() => { if (exportRequest > 0) setExportOpen(true); }, [exportRequest]);

  function clearQuote() {
    setQuote(null);
    requestId.current = null;
  }
  async function start(force: boolean) {
    if (!quote || !requestId.current) return;
    setBusy(true); setError("");
    const result = await m1.startProjectJob({ projectId: quote.projectId, quoteId: quote.quoteId,
      requestId: requestId.current, force });
    if (result.ok) { clearQuote(); setJob(result.data); await reload(); }
    else {
      if (result.issues.some(issue => issue.code === "quote_changed")) clearQuote();
      setError(issueText(result.issues));
    }
    setBusy(false);
  }
  async function stop() {
    if (!job) return;
    setBusy(true); setError("");
    const result = await m1.stopJob(job.jobId);
    if (result.ok) setJob(result.data);
    else setError(issueText(result.issues));
    setBusy(false);
  }
  async function remove() {
    setBusy(true); setError("");
    const result = await m1.removeProjectFromShelf(project.projectId);
    if (result.ok) onRemoved();
    else { setError(issueText(result.issues)); setConfirmRemove(false); }
    setBusy(false);
  }

  if (!overview) return <div className="page-loading"><span className="status running">正在读取作品</span>{error && <p className="form-error">{error}</p>}</div>;
  const currentLabel = job?.currentKey ? overview.units.find(item => item.key === job.currentKey)?.label ?? "当前产物" : null;
  const running = job && ["starting", "running", "stop_requested"].includes(job.state);
  return <div className="page-pad overview-page">
    <section className="overview-head"><div><h2>从章节理解，到逐集分镜。</h2>
      <p>{overview.project.chapterCount} 章{overview.project.episodeCount === null ? " · 尚未规划集数" : ` · 计划 ${overview.project.episodeCount} 集`}；累计花费 {money(overview.project.spentYuan)}。</p></div>
      <div className="spacer" /><button className="text-button" type="button" onClick={onBack}>返回书架</button></section>
    {overview.blockedIssues.length > 0 && <p className="notice human" role="alert">{issueText(overview.blockedIssues)}</p>}
    <section className="pipeline" aria-label="七步改编流水线">
      {overview.steps.map((step, index) => <article className={`pipe-node${step.status === "running" ? " active" : ""}${step.id.startsWith("review") ? " gate" : ""}`} key={step.id}>
        <span className="pipe-index num">{nodeNumbers[index]}</span><h3>{step.label}</h3>
        <div className="amount">{step.unitKeys.length} 个产物</div>
        <span className={`status ${statusClass(step.status)}`}>{statusLabel(step.status)}</span>
        <div className="pipe-flags">{step.warningCount > 0 && <span className="badge">{step.warningCount} 条提示</span>}
          {step.degradedCount > 0 && <span className="badge human">{step.degradedCount} 处降级</span>}
          {step.staleCount > 0 && <span className="badge warning">{step.staleCount} 个过期</span>}</div>
      </article>)}
    </section>
    <div className="run-grid"><section className="panel current-run"><div className="panel-head"><h2>当前任务</h2><div className="spacer" />
      <span className="quiet">{job ? `任务 ${job.jobId.slice(0, 18)}` : "尚未开始"}</span></div><div className="panel-body">
        <div className="run-title"><span className={`status ${job ? statusClass(job.state === "stop_requested" ? "running" : job.state === "finished" ? "done" : job.state === "cancelled" ? "pending" : job.state === "failed" || job.state === "interrupted" ? "failed" : "running") : "idle"}`}>{job ? jobLabels[job.state] : "等待运行"}</span>
          <strong>{currentLabel ?? (job ? "本次任务已结束" : "确认报价后开始")}</strong><div className="spacer" />
          {running && <button className="btn btn-quiet btn-small" type="button" disabled={busy || job.state === "stop_requested"} onClick={() => void stop()}>
            <Icon name="stop" />{job.state === "stop_requested" ? "等待当前产物完成" : "在产物边界停止"}</button>}
        </div>
        <p className="run-sub">{job?.message ?? "获取报价不会调用模型；只有确认报价后才开始运行。"}</p>
        {job && <><div className="run-progress-label"><span>本次已落盘 {job.ran.length} 项 · 跳过 {job.skipped.length} 项</span>
          <span className="num">已记录 {money(job.spentYuan)}</span></div>
          <ul className="run-log">{job.ran.slice(-4).reverse().map(key => <li key={key}><span>{overview.units.find(item => item.key === key)?.label ?? "已完成产物"}</span><small>已落盘</small></li>)}</ul></>}
      </div></section>
      <section className="panel quote-panel"><div className="panel-head"><h2>往下运行前确认</h2><div className="spacer" />
        <span className={`status ${quote ? "review" : "idle"}`}>{quote ? "等待你确认" : "免费报价"}</span></div><div className="panel-body">
        {quote ? <QuoteCard quote={quote} busy={busy} startLabel="确认报价并往下运行" onStart={force => void start(force)} /> : <>
          <p className="quote-placeholder">报价包含到达下一审核点前的步骤与内容修复上限，金额由后端返回。</p>
          <button className="btn btn-primary" type="button" disabled={busy || !overview.canRun || Boolean(overview.activeJobId)} onClick={() => void prepareQuote()}>
            {busy ? "正在获取报价…" : "获取运行报价"}</button></>}
      </div></section>
    </div>
    {error && <p className="notice human" role="alert">{error}</p>}
    <section className="project-actions"><div><strong>作品管理</strong><p>从书架移除只删除索引，原文和生成产物仍保留在应用数据目录。</p></div>
      {!overview.project.readOnly && <button className="btn btn-quiet" type="button" disabled={busy || Boolean(overview.activeJobId)} onClick={() => setConfirmRemove(true)}>从书架移除</button>}</section>
    {confirmRemove && <div className="remove-project" role="group" aria-label="从书架移除作品">
      <span>确认从书架移除“{overview.project.name}”？文件仍保留。</span>
      <button className="btn btn-primary btn-small" type="button" disabled={busy} onClick={() => void remove()}>确认从书架移除</button>
      <button className="btn btn-quiet btn-small" type="button" disabled={busy} onClick={() => setConfirmRemove(false)}>取消</button></div>}
    {exportOpen && <ExportDialog project={overview.project} onClose={() => setExportOpen(false)}
      onGoToStoryboard={() => { setExportOpen(false); onGoToStoryboard(); }} />}
  </div>;
}
