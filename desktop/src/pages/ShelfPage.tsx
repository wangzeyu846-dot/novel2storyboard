import { useCallback, useEffect, useState } from "react";
import type { ProjectSummary } from "../../shared/contracts";
import Icon from "../components/Icon";
import { issueText, money, statusClass, updatedAt } from "../format";
import { hasM1Method, m1 } from "../m1";
import HomePage from "./HomePage";
import "../shelf.css";

function needsAttention(project: ProjectSummary): boolean {
  return project.stage === "review1" || project.stage === "review2" || project.stage === "failed";
}

export default function ShelfPage({ refreshKey, onOpen, onNew }: {
  refreshKey: number;
  onOpen(project: ProjectSummary): void;
  onNew(): void;
}) {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [unavailable, setUnavailable] = useState(false);
  const [filter, setFilter] = useState<"all" | "attention">("all");
  const [exampleBusy, setExampleBusy] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    const result = await m1.listProjects();
    if (result.ok) setProjects(result.data);
    else {
      const missing = result.issues.length > 0 && result.issues.every(issue => issue.code === "m1_unavailable");
      setUnavailable(missing);
      setError(missing ? "" : issueText(result.issues));
    }
    setLoading(false);
  }, []);
  useEffect(() => { setError(""); setUnavailable(false); void load(); }, [load, refreshKey]);

  async function openExample() {
    setExampleBusy(true); setError("");
    const result = await m1.openExampleProject();
    if (result.ok) onOpen(result.data.project);
    else setError(issueText(result.issues));
    setExampleBusy(false);
  }

  const works = projects.filter(project => !project.isExample);
  const example = projects.find(project => project.isExample);
  const visible = works.filter(project => filter === "all" || needsAttention(project));
  if (loading) return <div className="page-loading"><span className="status running">正在读取书架</span></div>;
  if (!loading && (unavailable || (!error && works.length === 0))) {
    return <HomePage importAvailable={!unavailable && hasM1Method("previewNovelText")}
      exampleName={!unavailable && example && hasM1Method("openExampleProject") ? example.name : null}
      exampleBusy={exampleBusy} exampleError={error}
      onImport={onNew} onOpenExample={() => void openExample()} />;
  }
  const planned = works.reduce((sum, project) => sum + (project.episodeCount ?? 0), 0);
  const attention = works.filter(needsAttention).length;
  return <div className="page-pad shelf-page">
    <section className="shelf-intro">
      <div><h2>从故事出发，<br />把改编落到实处。</h2><p>机器负责推进，作者负责决定改编是否成立。</p></div>
    </section>
    <section className="shelf-stats" aria-label="作品统计">
      <div><strong className="num">{works.length}</strong><span>全部作品</span></div>
      <div><strong className="num">{planned}</strong><span>已规划集数</span></div>
    </section>
    {error && <p className="notice human" role="alert">{error}</p>}
    <div className="shelf-tools">
      <div className="tabs" role="tablist" aria-label="作品筛选">
        <button className="tab" role="tab" aria-selected={filter === "all"} onClick={() => setFilter("all")}>全部<span className="count">{works.length}</span></button>
        <button className="tab" role="tab" aria-selected={filter === "attention"} onClick={() => setFilter("attention")}>等待我处理<span className="count">{attention}</span></button>
      </div>
      <div className="spacer" /><span className="quiet">按最近修改排序</span>
    </div>
    <section className="work-list" aria-label="全部作品">
      {visible.map((project, index) => <article className={`work-row${needsAttention(project) ? " needs-action" : ""}`} key={project.projectId}>
        <span className="work-index num">{String(index + 1).padStart(2, "0")}</span>
        <span className="work-cover" aria-hidden="true"><Icon name="book" /></span>
        <button className="work-name" type="button" onClick={() => onOpen(project)}>
          <strong>{project.name}</strong><small>{project.chapterCount} 章{project.readOnly ? " · 只读" : ""}</small>
        </button>
        <div className="work-stage"><span className={`status ${statusClass(project.stage === "running" ? "running" : project.stage === "done" ? "done" : project.stage === "new" ? "pending" : "awaiting_review")}`}>{project.stageLabel}</span></div>
        <span className="num">{project.episodeCount === null ? "未规划" : `${project.episodeCount} 集`}</span>
        <span className="num">{money(project.spentYuan)}</span>
        <span className="quiet">{updatedAt(project.updatedAt)}</span>
        <button className="work-open" type="button" onClick={() => onOpen(project)}>打开作品</button>
      </article>)}
      {visible.length === 0 && <p className="empty-filter">当前没有等待处理的作品。</p>}
    </section>
    {example && <button className="example-entry" type="button" disabled={exampleBusy} onClick={() => void openExample()}>
      <Icon name="book" /><div><strong>示例作品：{example.name}</strong>
        <p>原创短篇，只读浏览，不需要模型密钥；累计花费{money(example.spentYuan)}。</p></div>
      <div className="spacer" /><span className="work-open">{exampleBusy ? "正在打开…" : "打开示例"}</span>
    </button>}
  </div>;
}
