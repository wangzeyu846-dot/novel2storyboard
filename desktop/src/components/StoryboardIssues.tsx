import type { Issue } from "../../shared/contracts";
import { review2FieldLabel } from "./storyboard-edit";

export default function StoryboardIssues({ issues, onLocate }: {
  issues: Issue[];
  onLocate(issue: Issue): void;
}) {
  if (!issues.length) return null;
  return <section className="episode-issues" role="region" aria-label="本集问题">
    <div className="issues-head"><div><h3>本集问题</h3><p>以下问题与定位均来自后端返回。</p></div>
      <span className="badge human">{issues.length} 项待处理</span></div>
    <div className="episode-issue-list">{issues.map((issue, index) => {
      const target = issue.target && (issue.target.section === "shot" || issue.target.section === "episode") ? issue.target : null;
      const content = <><span className="issue-mark" aria-hidden="true">!</span><span>
        <strong>{target?.section === "shot" ? `${review2FieldLabel(target.field)} · 镜头问题` : "本集问题"}</strong>
        <small>{issue.message}</small></span></>;
      return target ? <button className="episode-issue" type="button" key={`${issue.code}-${index}`}
        onClick={() => onLocate(issue)}>{content}<span className="issue-link">定位 →</span></button>
        : <div className="episode-issue no-target" key={`${issue.code}-${index}`}>{content}
          <small>此问题没有可靠定位，请按提示检查。</small></div>;
    })}</div>
  </section>;
}
