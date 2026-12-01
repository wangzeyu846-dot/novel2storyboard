import type { Issue, Review1Target } from "../../shared/contracts";

export default function Review1Issues({ issues, warnings, readOnlyReason, approveAvailable, busy, dirty, onLocate, onApprove }: {
  issues: Issue[]; warnings: string[]; readOnlyReason: string; approveAvailable: boolean;
  busy: boolean; dirty: boolean; onLocate(target: Review1Target): void; onApprove(): void;
}) {
  const readOnly = Boolean(readOnlyReason);
  return <aside className="panel review-side" aria-label="审核点问题与确认">
    <div className="panel-head"><h2>问题</h2><div className="spacer" />
      <span className={`badge ${issues.length ? "human" : ""}`}>{issues.length ? `${issues.length} 项待处理` : "无阻塞问题"}</span></div>
    <div className="panel-body review-issue-body">
      <p className="read-only-note">{readOnlyReason || "逐项保存修改；确认结果与问题均由后端返回。"}</p>
      {issues.map((issue, index) => issue.target ? <button className="issue-item issue-link" type="button"
        key={`${issue.where}-${index}`} onClick={() => onLocate(issue.target as Review1Target)}>
        <strong>需要作者核对 · 点击定位</strong><p>{issue.message}</p></button>
        : <article className="issue-item" key={`${issue.where}-${index}`}>
          <strong>需要作者核对</strong><p>{issue.message}</p><small>此问题没有可靠定位，请按提示检查。</small></article>)}
      {!issues.length && <p className="quiet">当前没有需要处理的问题。</p>}
      {warnings.length > 0 && <section className="review-warnings"><h3>提示</h3>
        {warnings.map(warning => <p key={warning}>{warning}</p>)}</section>}
    </div>
    <div className="confirm-box"><p>{readOnly ? readOnlyReason
      : !approveAvailable ? "确认方法尚未接入当前应用；修改可保存，审核确认保持不可用。"
      : dirty ? "请先保存或放弃当前卡片的修改，再确认审核点。"
      : "确认只提交审核结果，不会自动报价或运行后续节点。"}</p>
      <button className="btn btn-primary" type="button" disabled={readOnly || !approveAvailable || busy || dirty} onClick={onApprove}>
        {busy && !readOnly ? "正在提交…" : "确认审核点 1"}</button></div>
  </aside>;
}
