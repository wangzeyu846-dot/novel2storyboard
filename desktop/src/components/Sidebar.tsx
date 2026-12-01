import type { BackendStatus, ProjectSummary } from "../../shared/contracts";
import { hasM2Method } from "../m2";
import { hasM3Method } from "../m3";
import Icon from "./Icon";

export type Page = "shelf" | "new" | "overview" | "review1" | "storyboard" | "dashboard" | "report" | "settings";

export default function Sidebar({ page, project, onNavigate, reviewAvailable, reviewReadOnly, reviewReason,
  storyboardAvailable, storyboardReason, status }: {
  page: Page;
  project?: ProjectSummary;
  onNavigate: (page: Page) => void;
  reviewAvailable: boolean;
  reviewReadOnly: boolean;
  reviewReason: string;
  storyboardAvailable: boolean;
  storyboardReason: string;
  status: BackendStatus;
}) {
  const projectPage = page === "overview" || page === "review1" || page === "storyboard";
  const reviewLabel = !reviewReadOnly && hasM2Method("editReview1") ? "可编辑" : "只读";
  const storyboardLabel = !project?.readOnly && hasM3Method("editEpisodeShot") ? "可编辑" : "只读";
  return <aside className="sidebar">
    <div className="titlebar-space" aria-hidden="true" />
    <div className="brand"><span className="brand-mark" aria-hidden="true" />
      <span><strong>镜书</strong><small>小说改编工作台</small></span></div>
    <nav className="side-group" aria-label="主导航">
      <button className="side-item" type="button" aria-current={page === "shelf" ? "page" : undefined}
        onClick={() => onNavigate("shelf")}><Icon name="shelf" />书架</button>
      <button className="side-item" type="button" aria-current={page === "dashboard" ? "page" : undefined}
        onClick={() => onNavigate("dashboard")}><Icon name="chart" />数据看板</button>
      <button className="side-item" type="button" aria-current={page === "report" ? "page" : undefined}
        onClick={() => onNavigate("report")}><Icon name="file" />评测报告</button>
    </nav>
    {page === "new" && <><div className="side-label">新建作品</div>
      <nav className="side-group"><span className="side-item" aria-current="page"><Icon name="file" />切章与参数</span></nav></>}
    {projectPage && project && <><div className="side-label">当前作品</div>
      <div className="side-project"><strong>{project.name}</strong><small>{project.chapterCount} 章{project.episodeCount === null ? "" : ` · 计划 ${project.episodeCount} 集`}</small></div>
      <nav className="side-group" aria-label="作品导航">
        <button className="side-item" type="button" aria-current={page === "overview" ? "page" : undefined}
          onClick={() => onNavigate("overview")}><Icon name="file" />总览与运行</button>
        <button className="side-item side-item-with-status" type="button" disabled={!reviewAvailable} title={reviewReason}
          aria-current={page === "review1" ? "page" : undefined} onClick={() => onNavigate("review1")}>
          <Icon name="check" /><span className="side-item-copy"><span className="side-item-label">审核点 1</span>
            <span className="later">{reviewAvailable ? reviewLabel : "快照不可用"}</span></span></button>
        <button className="side-item side-item-with-status" type="button" disabled={!storyboardAvailable} title={storyboardReason}
          aria-current={page === "storyboard" ? "page" : undefined} onClick={() => onNavigate("storyboard")}>
          <Icon name="film" /><span className="side-item-copy"><span className="side-item-label">分镜工作台</span>
            <span className="later">{storyboardAvailable ? storyboardLabel : "分镜不可用"}</span></span></button>
      </nav></>}
    <div className="side-bottom">
      {page === "new" ? <button className="side-item" type="button" onClick={() => onNavigate("shelf")}>
        <Icon name="back" />取消并返回书架</button> : <button className="side-item" type="button"
        aria-current={page === "settings" ? "page" : undefined} onClick={() => onNavigate("settings")}><Icon name="gear" />设置</button>}
      <div className="service" data-state={status.state}
        role={status.state === "failed" || status.state === "stopped" ? "alert" : "status"}>
        <span className="service-dot" aria-hidden="true" /><span>{status.message}</span></div>
    </div>
  </aside>;
}
