import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { EvaluationReport, Issue } from "../../shared/contracts";
import Icon from "../components/Icon";
import { ReportBlocks, ReportInlines } from "../components/ReportContent";
import { issueText } from "../format";
import { m4 } from "../m4";

export default function EvaluationReportPage({ onMetadata }: { onMetadata(label: string | null): void }) {
  const [report, setReport] = useState<EvaluationReport | null>(null);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const request = useRef(0);
  const unavailable = !loading && issues.some(issue => issue.code === "m4_unavailable");

  useEffect(() => {
    const current = ++request.current;
    let active = true;
    setLoading(true); setIssues([]); setReport(null); onMetadata(null);
    void m4.getEvaluationReport().then(result => {
      if (!active || current !== request.current) return;
      if (result.ok) { setReport(result.data); onMetadata(result.data.metadataLabel); }
      else setIssues(result.issues);
      setLoading(false);
    }).catch(() => {
      if (!active || current !== request.current) return;
      setIssues([{ code: "report_request_failed", where: "getEvaluationReport", message: "评测报告读取未完成，请重试。" }]);
      setLoading(false);
    });
    return () => { active = false; };
  }, [attempt, onMetadata]);
  useEffect(() => () => onMetadata(null), [onMetadata]);

  const headings = useMemo(() => report?.blocks.flatMap((block, index) =>
    block.kind === "heading" ? [{ index, level: block.level, content: block.content }] : []) ?? [], [report]);
  const scrollTo = useCallback((id: string) => {
    document.getElementById(id)?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, []);

  if (loading) return <div className="page-loading"><span className="status running">正在读取评测报告</span></div>;
  if (issues.length) return <div className="report-state page-pad"><Icon name="file" />
    <h2>{unavailable ? "评测报告暂不可用" : "评测报告读取失败"}</h2>
    <p role={unavailable ? "status" : "alert"}>{issueText(issues)}</p>
    {!unavailable && <button className="btn" type="button" onClick={() => setAttempt(value => value + 1)}>重新读取</button>}</div>;
  if (!report) return null;

  return <div className="report-layout">
    <aside className="report-toc" aria-label="报告章节">
      <h2>本报告目录</h2>
      <nav>{headings.map(heading => <button type="button" className={`report-toc-item level-${heading.level}`} key={heading.index}
        onClick={() => scrollTo(`report-heading-${heading.index}`)}><ReportInlines content={heading.content} /></button>)}</nav>
      <p className="report-toc-note">只读历史报告，不属于某一部作品。引用文件未随应用收录。</p>
    </aside>
    <div className="report-scroll">
      <article className="report-article">
        <span className="report-kicker">随应用附带的历史评测报告</span>
        <h2 className="report-title">{report.title}</h2>
        {report.notices.length > 0 && <div className="report-notices" aria-label="报告说明">
          {report.notices.map((notice, index) => <p key={`${index}-${notice}`}>{notice}</p>)}</div>}
        <div className="report-body">{report.blocks.map((block, index) => <div id={block.kind === "heading" ? `report-heading-${index}` : undefined}
          className={block.kind === "heading" ? "report-anchor" : undefined} key={`${block.kind}-${index}`}>
          <ReportBlocks blocks={[block]} /></div>)}</div>
      </article>
    </div>
  </div>;
}
