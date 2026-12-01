import { useCallback, useEffect, useRef, useState } from "react";
import type { BackendStatus, ProjectOverview, ProjectSummary } from "../shared/contracts";
import SettingsPage from "./pages/SettingsPage";
import ShelfPage from "./pages/ShelfPage";
import NewProjectPage from "./pages/NewProjectPage";
import OverviewPage from "./pages/OverviewPage";
import Review1Page from "./pages/Review1Page";
import StoryboardPage from "./pages/StoryboardPage";
import EvaluationReportPage from "./pages/EvaluationReportPage";
import DashboardPage from "./pages/DashboardPage";
import AppShell from "./components/AppShell";
import type { Page } from "./components/Sidebar";
import { episodeIds } from "./components/storyboard-utils";
import { issueText } from "./format";
import { m1 } from "./m1";
import { useAppearance } from "./useAppearance";

type View = { name: "shelf" | "new" | "settings" | "report" | "dashboard" } |
  { name: "overview" | "review1" | "storyboard"; project: ProjectSummary };

export default function App() {
  const [view, setView] = useState<View>({ name: "shelf" });
  const [refreshKey, setRefreshKey] = useState(0);
  const [overviewRefresh, setOverviewRefresh] = useState(0);
  const [quoteRequest, setQuoteRequest] = useState(0);
  const [exportRequest, setExportRequest] = useState(0);
  const [reportMetadata, setReportMetadata] = useState<string | null>(null);
  const [canRun, setCanRun] = useState(false);
  const [runLabel, setRunLabel] = useState("读取中");
  const [reviewAvailable, setReviewAvailable] = useState(false);
  const [reviewReadOnly, setReviewReadOnly] = useState(true);
  const [reviewReason, setReviewReason] = useState("正在检查审核点快照");
  const [storyboardAvailable, setStoryboardAvailable] = useState(false);
  const [storyboardReason, setStoryboardReason] = useState("正在检查分镜快照");
  const navigationGuard = useRef<(() => boolean) | null>(null);
  const registerNavigationGuard = useCallback((guard: (() => boolean) | null) => { navigationGuard.current = guard; }, []);
  const appearance = useAppearance();
  const [backend, setBackend] = useState<BackendStatus>({ state: "starting", message: "正在连接本地服务" });
  useEffect(() => {
    let active = true;
    const update = async () => {
      try {
        if (!window.jingshu) throw new Error("本地服务接口不可用");
        const status = await window.jingshu.getBackendStatus();
        if (active) setBackend(status);
      } catch {
        if (active) setBackend({ state: "failed", message: "本地服务已停止，请重新打开应用" });
      }
    };
    void update();
    const timer = setInterval(() => void update(), 500);
    return () => { active = false; clearInterval(timer); };
  }, []);
  const activeProject = "project" in view ? view.project : undefined;
  useEffect(() => {
    let active = true;
    setStoryboardAvailable(false);
    if (!activeProject?.episodeCount) {
      setStoryboardReason("当前没有已生成的分集分镜");
      return () => { active = false; };
    }
    setStoryboardReason("正在检查分镜快照");
    void Promise.all(episodeIds(activeProject.episodeCount)
      .map(episodeId => m1.getEpisodeSnapshot(activeProject.projectId, episodeId))).then(results => {
      if (!active) return;
      const available = results.some(result => result.ok && result.data.available);
      setStoryboardAvailable(available);
      const failure = results.find(result => !result.ok);
      setStoryboardReason(available ? "分镜工作台快照已就绪"
        : failure && !failure.ok ? issueText(failure.issues) : "当前没有已生成的分集分镜");
    });
    return () => { active = false; };
  }, [activeProject?.projectId, activeProject?.episodeCount]);
  const onOverviewState = useCallback((nextCanRun: boolean, label: string) => {
    setCanRun(nextCanRun); setRunLabel(label);
  }, []);
  const onReviewState = useCallback((available: boolean, reason: string, readOnly: boolean) => {
    setReviewAvailable(available); setReviewReason(reason); setReviewReadOnly(readOnly);
  }, []);
  function navigate(page: Page) {
    if (navigationGuard.current && !navigationGuard.current()) return;
    if (page === "shelf") setRefreshKey(key => key + 1);
    if (page === "overview" && "project" in view) setView({ name: "overview", project: view.project });
    else if (page === "review1" && "project" in view && reviewAvailable) setView({ name: "review1", project: view.project });
    else if (page === "storyboard" && "project" in view && storyboardAvailable) setView({ name: "storyboard", project: view.project });
    else if (page !== "overview" && page !== "review1" && page !== "storyboard") setView({ name: page });
  }
  function openProject(project: ProjectSummary) {
    setCanRun(false); setRunLabel(project.stageLabel); setQuoteRequest(0); setExportRequest(0);
    setReviewAvailable(false); setReviewReadOnly(true); setReviewReason("正在检查审核点快照");
    setStoryboardAvailable(false); setStoryboardReason("正在检查分镜快照");
    setView({ name: "overview", project });
  }
  function approved(overview: ProjectOverview) {
    setQuoteRequest(0); setOverviewRefresh(key => key + 1);
    setView({ name: "overview", project: overview.project });
  }
  const project = "project" in view ? view.project : undefined;
  return <AppShell page={view.name} project={project} onNavigate={navigate} onNew={() => setView({ name: "new" })}
    onRun={() => setQuoteRequest(value => value + 1)} onExport={() => setExportRequest(value => value + 1)}
    canRun={canRun} runLabel={runLabel} reportMetadata={reportMetadata}
    reviewAvailable={reviewAvailable} reviewReadOnly={reviewReadOnly} reviewReason={reviewReason}
    storyboardAvailable={storyboardAvailable} storyboardReason={storyboardReason} status={backend}>
    {view.name === "shelf" && <ShelfPage refreshKey={refreshKey} onOpen={openProject} onNew={() => setView({ name: "new" })} />}
    {view.name === "new" && <NewProjectPage onStarted={openProject} />}
    {view.name === "overview" && <OverviewPage key={`${view.project.projectId}:${overviewRefresh}`} project={view.project}
      quoteRequest={quoteRequest} exportRequest={exportRequest} onBack={() => navigate("shelf")} onRemoved={() => navigate("shelf")}
      onState={onOverviewState} onReviewState={onReviewState} onGoToStoryboard={() => navigate("storyboard")} />}
    {view.name === "review1" && <Review1Page project={view.project} onBack={() => navigate("overview")} onApproved={approved} />}
    {view.name === "storyboard" && <StoryboardPage project={view.project} onBack={() => navigate("overview")}
      registerNavigationGuard={registerNavigationGuard} />}
    {view.name === "dashboard" && <DashboardPage />}
    {view.name === "report" && <EvaluationReportPage onMetadata={setReportMetadata} />}
    {view.name === "settings" && <SettingsPage appearance={appearance} />}
  </AppShell>;
}
