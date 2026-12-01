import { useCallback, useEffect, useRef, useState } from "react";
import type { ExportFormat, ExportPreview, ExportResult, ExportSelection, Issue, ProjectSummary } from "../../shared/contracts";
import { m4 } from "../m4";
import Icon from "./Icon";

const initialSelection: ExportSelection = { format: "xlsx", episodeIds: null, includeUnconfirmed: false };
const formats: { value: ExportFormat; label: string; description: string; mark: string }[] = [
  { value: "xlsx", label: "Excel 分镜表", description: "逐镜一行，方便筛选与修改", mark: "表" },
  { value: "pdf", label: "PDF 分镜脚本", description: "按集和场阅读，纯文字排版", mark: "页" },
  { value: "json", label: "JSON 原样", description: "保留后端原始分镜数据", mark: "原" },
];

function ProblemList({ issues, className = "" }: { issues: Issue[]; className?: string }) {
  if (!issues.length) return null;
  return <ul className={`export-problems ${className}`} aria-label="后端返回的原因">
    {issues.map((issue, index) => <li key={`${index}-${issue.message}`}>{issue.message}</li>)}</ul>;
}

function FormatOptions({ value, disabled, onChange }: { value: ExportFormat; disabled: boolean; onChange(format: ExportFormat): void }) {
  return <div className="export-format-grid">{formats.map(format => <label className="export-format" key={format.value}>
    <input type="radio" name="export-format" value={format.value} checked={value === format.value} disabled={disabled}
      onChange={() => onChange(format.value)} />
    <span className="export-format-mark" aria-hidden="true">{format.mark}</span>
    <span><strong>{format.label}</strong><small>{format.description}</small></span></label>)}</div>;
}

export default function ExportDialog({ project, onClose, onGoToStoryboard }: {
  project: ProjectSummary; onClose(): void; onGoToStoryboard(): void;
}) {
  const [preview, setPreview] = useState<ExportPreview | null>(null);
  const [selection, setSelection] = useState<ExportSelection>(initialSelection);
  const [view, setView] = useState<"loading" | "options" | "exporting" | "success" | "failure" | "preview-error">("loading");
  const [issues, setIssues] = useState<Issue[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [result, setResult] = useState<Extract<ExportResult, { status: "saved" }> | null>(null);
  const [revealIssues, setRevealIssues] = useState<Issue[]>([]);
  const [revealing, setRevealing] = useState(false);
  const active = useRef(true);
  const previewRequest = useRef(0);
  const dialog = useRef<HTMLElement>(null);

  const readPreview = useCallback(async (next: ExportSelection, afterRefresh: Issue[] = []) => {
    const request = ++previewRequest.current;
    setRefreshing(true); setIssues([]);
    const response = await m4.getExportPreview(project.projectId, next);
    if (!active.current || request !== previewRequest.current) return;
    setRefreshing(false);
    if (response.ok) {
      setPreview(response.data); setSelection(response.data.selection); setIssues(afterRefresh); setView("options");
    } else {
      setIssues(response.issues); setView("preview-error");
    }
  }, [project.projectId]);

  useEffect(() => {
    active.current = true;
    void readPreview(initialSelection);
    return () => { active.current = false; previewRequest.current += 1; };
  }, [readPreview]);
  useEffect(() => {
    dialog.current?.querySelector<HTMLElement>("button:not(:disabled), input:not(:disabled)")?.focus();
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape" && view !== "exporting") onClose(); };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [view, onClose]);

  function changeSelection(change: Partial<ExportSelection>) {
    const next = { ...selection, ...change };
    setSelection(next);
    void readPreview(next);
  }
  function toggleEpisode(episodeId: string, checked: boolean) {
    const current = new Set(selection.episodeIds ?? []);
    if (checked) current.add(episodeId); else current.delete(episodeId);
    changeSelection({ episodeIds: preview?.episodes.filter(episode => current.has(episode.episodeId)).map(episode => episode.episodeId) ?? [...current] });
  }
  async function startExport() {
    if (!preview || refreshing || view === "exporting" || !preview.canExport) return;
    setView("exporting"); setIssues([]); setRevealIssues([]);
    const response = await m4.exportProject(project.projectId, { ...preview.selection, revision: preview.revision });
    if (!active.current) return;
    if (response.ok) {
      if (response.data.status === "cancelled") { onClose(); return; }
      setResult(response.data); setView("success"); return;
    }
    if (response.issues.some(issue => issue.code === "export_changed")) {
      setView("options");
      await readPreview(preview.selection, response.issues);
      return;
    }
    setIssues(response.issues); setView("failure");
  }
  async function reveal() {
    if (!result || revealing) return;
    setRevealing(true); setRevealIssues([]);
    const response = await m4.revealExport(result.exportId);
    if (active.current) {
      if (!response.ok) setRevealIssues(response.issues);
      setRevealing(false);
    }
  }

  const unavailable = issues.some(issue => issue.code === "m4_unavailable");
  const selectedFormat = formats.find(format => format.value === selection.format) ?? formats[0];
  const noConfirmed = preview?.episodes.every(episode => episode.reviewState !== "confirmed") ?? false;
  return <div className="export-modal-layer"><section className={`export-dialog${view === "options" ? " export-options" : ""}`}
    role="dialog" aria-modal="true" aria-labelledby="export-dialog-title" ref={dialog}>
    {view === "loading" && <div className="export-state"><span className="status running">正在读取导出范围</span></div>}
    {view === "preview-error" && <>
      <header className="export-dialog-head"><span className="export-kicker">导出分镜</span>
        <h2 id="export-dialog-title">{unavailable ? "导出暂不可用" : "无法读取导出范围"}</h2></header>
      <div className="export-dialog-body"><ProblemList issues={issues} />
        {!unavailable && <button className="btn" type="button" onClick={() => { setView("loading"); void readPreview(selection); }}>重新读取</button>}</div>
      <footer className="export-dialog-actions"><button className="btn" type="button" onClick={onClose}>关闭</button></footer></>}
    {view === "options" && preview && <>
      <header className="export-dialog-head"><span className="export-kicker">{preview.projectName}{preview.isExample ? " · 只读示例 · 可导出" : ""}</span>
        <h2 id="export-dialog-title">选择格式与集</h2>
        <p>格式和集范围由你确认；统计、状态与可导出性均以后端预览为准。</p></header>
      <div className="export-dialog-body">
        <div className="export-section-label"><h3>文件格式</h3><span>{refreshing ? "正在刷新预览…" : selectedFormat.label}</span></div>
        <FormatOptions value={selection.format} disabled={refreshing} onChange={format => changeSelection({ format })} />
        {noConfirmed && !selection.includeUnconfirmed && preview.selectedEpisodeCount === 0 ? <div className="export-empty"><Icon name="check" />
          <h3>还没有已确认的集</h3><p>先到分镜工作台确认本集，再回来导出；或者打开“包含未确认内容”，选择需要导出的集。</p>
          <button className="btn btn-small" type="button" onClick={onGoToStoryboard}>去确认本集</button></div> : <>
          <section className="export-scope"><div className="export-section-label"><h3>选择集</h3>
            <span>已选 {preview.selectedEpisodeCount} 集 · 共 {preview.selectedShotCount} 镜</span></div>
            <div className="export-episodes">{preview.episodes.map(episode => <label className={`export-episode${episode.selectable ? "" : " is-disabled"}`} key={episode.episodeId}>
              <input type="checkbox" checked={episode.selected} disabled={!episode.selectable || refreshing}
                onChange={event => toggleEpisode(episode.episodeId, event.target.checked)} />
              <span><strong>{episode.label}　{episode.title}</strong>
                {episode.summaryLabel && <small>{episode.summaryLabel}</small>}
                {episode.unavailableReason && <small className="export-unavailable">{episode.unavailableReason}</small>}
                {episode.warnings.map(warning => <small className="export-episode-warning" key={warning}>{warning}</small>)}</span>
              <span className="export-episode-status">{episode.statusLabel}</span></label>)}</div></section>
          </>}
        <div className="export-switch"><input id="export-include-unconfirmed" type="checkbox" checked={selection.includeUnconfirmed} disabled={refreshing}
          onChange={event => changeSelection(event.target.checked
            ? { includeUnconfirmed: true }
            : { includeUnconfirmed: false, episodeIds: null })} />
          <label htmlFor="export-include-unconfirmed"><strong>包含未确认内容</strong>
            <span>开启后才可选择未确认集；导出的文件会在每集标题或审核状态列明确标注“未确认”。</span></label></div>
        {preview.isExample && <div className="export-notice info"><strong>示例可以导出，内容仍然只读</strong>
          <span>导出不会修改示例，也不会启动生成任务或产生模型费用。</span></div>}
        {preview.warnings.length > 0 && <div className="export-notice">{preview.warnings.map(warning => <p key={warning}>{warning}</p>)}</div>}
        <ProblemList issues={[...preview.blockedIssues, ...issues]} />
      </div>
      <footer className="export-dialog-actions"><button className="btn" type="button" disabled={refreshing} onClick={onClose}>取消</button>
        <button className="btn btn-primary" type="button" disabled={refreshing || !preview.canExport} onClick={() => void startExport()}>
          导出 {selectedFormat.label}</button></footer>
      <p className="export-dialog-footnote">保存位置由系统保存流程确定；页面不会自行选择或拼接文件路径。</p></>}
    {view === "exporting" && <>
      <header className="export-dialog-head"><span className="export-kicker">导出分镜</span><h2 id="export-dialog-title">正在导出</h2></header>
      <div className="export-dialog-body export-progress"><div className="export-indeterminate" aria-hidden="true"><span /></div>
        <p role="status">正在导出…</p><small>请保持此窗口打开，完成后会显示保存结果。</small></div>
      <footer className="export-dialog-actions"><button className="btn btn-primary" type="button" disabled>正在导出…</button></footer></>}
    {view === "success" && result && <>
      <header className="export-dialog-head"><div className="export-result-heading"><span className="export-result-symbol"><Icon name="check" /></span>
        <div><span className="export-kicker">导出完成</span><h2 id="export-dialog-title">分镜已导出</h2></div></div></header>
      <div className="export-dialog-body"><div className="export-file-result"><strong>{result.fileName}</strong><dl><dt>保存位置</dt><dd>{result.saveLocationLabel}</dd></dl></div>
        {result.warnings.length > 0 && <div className="export-notice">{result.warnings.map(warning => <p key={warning}>{warning}</p>)}</div>}
        <ProblemList issues={revealIssues} /></div>
      <footer className="export-dialog-actions"><button className="btn" type="button" onClick={onClose}>完成</button>
        <button className="btn btn-primary" type="button" disabled={revealing} onClick={() => void reveal()}>{revealing ? "正在请求访达…" : "在访达中显示"}</button></footer></>}
    {view === "failure" && preview && <>
      <header className="export-dialog-head"><div className="export-result-heading"><span className="export-result-symbol failure"><Icon name="alert" /></span>
        <div><span className="export-kicker">导出未完成</span><h2 id="export-dialog-title">暂时无法导出</h2></div></div></header>
      <div className="export-dialog-body"><p className="export-retained">已保留“{selectedFormat.label}”和本次集范围，可按原选择重试。</p>
        <ProblemList issues={issues} className="export-backend-error" /></div>
      <footer className="export-dialog-actions"><button className="btn" type="button" onClick={onClose}>取消</button>
        <button className="btn btn-primary" type="button" onClick={() => void startExport()}>重试导出</button></footer></>}
  </section></div>;
}
