import { useEffect, useState } from "react";
import type { ProjectOverview, ProjectSummary, Review1Change, Review1Snapshot,
  Review1Target, SourceSnapshot } from "../../shared/contracts";
import Review1Bible from "../components/Review1Bible";
import Review1Chapters from "../components/Review1Chapters";
import Review1Issues from "../components/Review1Issues";
import Review1Plan from "../components/Review1Plan";
import type { Review1Locate } from "../components/review1-utils";
import { issueText } from "../format";
import { m1 } from "../m1";
import { hasM2Method, m2 } from "../m2";
import "../review1.css";

type Tab = "chapters" | "assets" | "plan";
const descriptions: Record<Tab, string> = {
  chapters: "逐章检查梗概与情节点，并回到原文定位。",
  assets: "检查人物与场景设定，模型推断不等于原文事实。",
  plan: "检查每集范围、情节点归属与取舍，预计时长由后端提供。",
};
const targetTabs: Record<Review1Target["section"], Tab> = {
  chapters: "chapters", characters: "assets", locations: "assets", episodes: "plan", dropped: "plan",
};

export default function Review1Page({ project, onBack, onApproved }: {
  project: ProjectSummary; onBack(): void; onApproved(overview: ProjectOverview): void;
}) {
  const [tab, setTab] = useState<Tab>("assets");
  const [data, setData] = useState<{ review: Review1Snapshot; source: SourceSnapshot } | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [extraIssues, setExtraIssues] = useState<Review1Snapshot["issues"]>([]);
  const [dirtyKey, setDirtyKey] = useState<string | null>(null);
  const [busy, setBusy] = useState<"save" | "approve" | null>(null);
  const [locate, setLocate] = useState<Review1Locate>(null);
  useEffect(() => {
    let active = true;
    void Promise.all([m1.getReview1Snapshot(project.projectId), m1.getProjectSource(project.projectId)]).then(([review, source]) => {
      if (!active) return;
      if (review.ok && source.ok) setData({ review: review.data, source: source.data });
      else setError(issueText(!review.ok ? review.issues : !source.ok ? source.issues : []));
    });
    return () => { active = false; };
  }, [project.projectId]);
  if (error) return <div className="page-loading"><div><p className="form-error" role="alert">{error}</p>
    <button className="btn" type="button" onClick={onBack}>返回作品总览</button></div></div>;
  if (!data) return <div className="page-loading"><span className="status running">正在读取审核点快照</span></div>;
  const { review, source } = data;
  const disabled = review.readOnly || !hasM2Method("editReview1");
  const readOnlyReason = review.readOnly ? "示例作品只读，不会保存任何修改，也不能确认。"
    : !hasM2Method("editReview1") ? "审核点 1 的修改与确认尚未接入当前应用，页面保持只读。" : "";
  const issues = extraIssues.length ? extraIssues : review.issues;
  function guard(): boolean {
    if (!dirtyKey) return true;
    setNotice("当前卡片有未保存修改，请先保存或放弃修改。");
    return false;
  }
  async function save(change: Review1Change, editorId: string): Promise<boolean> {
    if (busy || disabled) return false;
    setBusy("save"); setNotice(""); setExtraIssues([]);
    try {
      const result = await m2.editReview1(project.projectId, change);
      if (result.ok) {
        setData({ review: result.data, source }); setDirtyKey(current => current === editorId ? null : current);
        setNotice("已保存。后端返回的问题会保留在右侧面板。");
        return true;
      }
      setExtraIssues(result.issues); setNotice("保存未成功，当前输入已保留，请按后端提示处理。");
      return false;
    } catch {
      setNotice("保存请求未完成，当前输入已保留，请稍后重试。");
      return false;
    } finally { setBusy(null); }
  }
  function locateIssue(target: Review1Target) {
    if (!guard()) return;
    setNotice(""); setTab(targetTabs[target.section]);
    setLocate(current => ({ target, nonce: (current?.nonce ?? 0) + 1 }));
  }
  async function approve() {
    if (!guard() || busy || review.readOnly || !hasM2Method("approveReview1")) return;
    setBusy("approve"); setNotice(""); setExtraIssues([]);
    try {
      const result = await m2.approveReview1(project.projectId);
      if (result.ok) onApproved(result.data);
      else { setExtraIssues(result.issues); setNotice("后端暂未通过确认，请点击问题定位到对应字段。"); }
    } catch { setNotice("确认请求未完成，请稍后重试；不要重复运行后续节点。"); }
    finally { setBusy(null); }
  }
  const tabs: { id: Tab; label: string; count: number }[] = [
    { id: "chapters", label: "章节理解", count: review.chapters.length },
    { id: "assets", label: "角色与场景", count: review.characters.length + review.locations.length },
    { id: "plan", label: "分集计划", count: review.episodes.length },
  ];
  const common = { disabled, busy: busy !== null, locate, onDirty: setDirtyKey, onSave: save };
  return <div className="review-page">
    <div className="review-bar"><div className="tabs" role="tablist" aria-label="审核点内容">
      {tabs.map(item => <button className="tab" type="button" role="tab" key={item.id} aria-selected={tab === item.id}
        onClick={() => { if (guard()) setTab(item.id); }}>{item.label}<span className="count">{item.count}</span></button>)}</div>
      <div className="spacer" /><p>{descriptions[tab]}</p></div>
    {notice && <p className="review-notice" role="status">{notice}</p>}
    <div className="review-grid"><div className="review-main" role="tabpanel">
      {tab === "chapters" && <Review1Chapters chapters={review.chapters} source={source}
        characters={review.characters.map(item => item.card.name)} locations={review.locations.map(item => item.card.name)}
        guard={guard} {...common} />}
      {tab === "assets" && <Review1Bible characters={review.characters} locations={review.locations} guard={guard} {...common} />}
      {tab === "plan" && <Review1Plan episodes={review.episodes} dropped={review.dropped} chapters={review.chapters}
        activeEditor={dirtyKey} {...common} />}
    </div><Review1Issues issues={issues} warnings={review.warnings} readOnlyReason={readOnlyReason}
      approveAvailable={hasM2Method("approveReview1") && !review.readOnly} busy={busy !== null} dirty={Boolean(dirtyKey)}
      onLocate={locateIssue} onApprove={() => void approve()} /></div>
  </div>;
}
