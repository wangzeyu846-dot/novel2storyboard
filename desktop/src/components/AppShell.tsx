import type { ReactNode } from "react";
import type { BackendStatus, ProjectSummary } from "../../shared/contracts";
import { hasM1Method } from "../m1";
import { hasM2Method } from "../m2";
import { hasM3Method } from "../m3";
import Sidebar, { type Page } from "./Sidebar";
import TopBar from "./TopBar";
import Icon from "./Icon";

export default function AppShell({ page, project, onNavigate, onNew, onRun, onExport, canRun, runLabel, reportMetadata,
  reviewAvailable, reviewReadOnly, reviewReason, storyboardAvailable, storyboardReason, status, children }: {
  page: Page;
  project?: ProjectSummary;
  onNavigate: (page: Page) => void;
  onNew(): void;
  onRun(): void;
  onExport(): void;
  canRun: boolean;
  runLabel: string;
  reportMetadata: string | null;
  reviewAvailable: boolean;
  reviewReadOnly: boolean;
  reviewReason: string;
  storyboardAvailable: boolean;
  storyboardReason: string;
  status: BackendStatus;
  children: ReactNode;
}) {
  const title = page === "new" ? "新建作品" : page === "overview" ? `${project?.name ?? "作品"} ／ 总览与运行`
    : page === "review1" ? `${project?.name ?? "作品"} ／ 审核点 1`
    : page === "storyboard" ? `${project?.name ?? "作品"} ／ 分镜工作台`
    : page === "dashboard" ? "数据看板" : page === "report" ? "评测报告" : page === "shelf" ? "书架" : "设置";
  const canEditReview = !reviewReadOnly && hasM2Method("editReview1");
  const reviewWritable = canEditReview && hasM2Method("approveReview1");
  const reviewStatus = reviewReadOnly ? "只读 · 示例作品不能修改或确认"
    : reviewWritable ? "可编辑 · 保存与确认由后端校验"
    : canEditReview ? "可编辑 · 确认尚未接入" : "只读 · 修改与确认尚未接入";
  const storyboardMethods = (["editEpisodeShot", "markShotHandled", "deleteEpisodeShot", "approveEpisode"] as const).filter(hasM3Method);
  const storyboardStatus = project?.readOnly ? "只读 · 示例作品不能修改或确认"
    : storyboardMethods.length === 4 ? "可编辑 · 保存与确认由后端校验"
    : storyboardMethods.length ? "部分可编辑 · 未接入的写操作保持只读" : "只读 · 分镜写操作尚未接入";
  return <div className="app-shell">
    <Sidebar page={page} project={project} onNavigate={onNavigate} reviewAvailable={reviewAvailable} reviewReadOnly={reviewReadOnly}
      reviewReason={reviewReason} storyboardAvailable={storyboardAvailable} storyboardReason={storyboardReason} status={status} />
    <div className="main-area">
      <TopBar title={title}>
        {page === "shelf" && <><span className="quiet">作品与草稿</span>
          <button className="btn btn-primary btn-small" type="button" disabled={!hasM1Method("createProject")} onClick={onNew}>
            <Icon name="plus" />新建作品</button></>}
        {page === "new" && <span className="quiet">确认报价后才开始调用模型</span>}
        {page === "overview" && <><span className="status running">{runLabel}</span>
          <button className="btn btn-small" type="button" onClick={onExport}><Icon name="file" />导出分镜</button>
          <button className="btn btn-primary btn-small" type="button" disabled={!canRun} onClick={onRun}>往下运行</button></>}
        {page === "review1" && <span className="quiet">{reviewStatus}</span>}
        {page === "storyboard" && <span className="quiet">{storyboardStatus}</span>}
        {page === "report" && reportMetadata !== null && <span className="quiet">{reportMetadata}</span>}
        {page === "settings" && <span className="quiet">设置保存在本机</span>}
      </TopBar>
      <main className="content" key={page}>{children}</main>
    </div>
  </div>;
}
