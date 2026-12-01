import { useEffect, useMemo, useRef, useState } from "react";
import type { ApiResult, CostQuote, EpisodeSnapshot, Issue, ProjectOverview, ProjectSummary } from "../../shared/contracts";
import type { ShotCard } from "../../shared/read-models";
import StoryboardEpisodes, { type StoryboardEntry } from "../components/StoryboardEpisodes";
import StoryboardEditor from "../components/StoryboardEditor";
import StoryboardWorkspace from "../components/StoryboardWorkspace";
import { DeleteShotDialog, RegenerateDialog } from "../components/StoryboardDialogs";
import { draftSignature, makeShotDraft, type ShotDraft } from "../components/storyboard-edit";
import { matchesFilter, type ShotFilter } from "../components/storyboard-utils";
import { episodeIds } from "../components/storyboard-utils";
import { issueText } from "../format";
import { hasM1Method, m1 } from "../m1";
import { hasM3Method, m3 } from "../m3";
import "../storyboard.css";

const unavailableScript = { available: false, message: "请选择有分镜的剧集。" } as const;
const draftGuardMessage = "当前镜头有未保存修改，请先保存或放弃修改。";

export default function StoryboardPage({ project, onBack, registerNavigationGuard }: {
  project: ProjectSummary; onBack(): void; registerNavigationGuard?(guard: (() => boolean) | null): void;
}) {
  const [entries, setEntries] = useState<StoryboardEntry[] | null>(null);
  const [overview, setOverview] = useState<ProjectOverview | null>(null);
  const [selectedEpisodeId, setSelectedEpisodeId] = useState("");
  const [selectedShotId, setSelectedShotId] = useState("");
  const [filter, setFilter] = useState<ShotFilter>("all");
  const [draft, setDraft] = useState<ShotDraft | null>(null);
  const [cleanSignature, setCleanSignature] = useState("");
  const [view, setView] = useState<"content" | "trace">("content");
  const [issues, setIssues] = useState<Issue[]>([]);
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [deleteCard, setDeleteCard] = useState<ShotCard | null>(null);
  const [quote, setQuote] = useState<CostQuote | null>(null);
  const requestId = useRef<string | null>(null);
  const root = useRef<HTMLDivElement>(null);

  const current = entries?.find(entry => entry.episodeId === selectedEpisodeId);
  const episode = current?.episode.available ? current.episode : null;
  const selectedShot = episode?.shots.find(card => card.shot.shotId === selectedShotId);
  const dirty = Boolean(draft && draftSignature(draft) !== cleanSignature);
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;

  function resetDraft(card?: ShotCard) {
    const next = card ? makeShotDraft(card) : null;
    setSelectedShotId(card?.shot.shotId ?? "");
    setDraft(next); setCleanSignature(draftSignature(next));
  }
  function guardDraft(): boolean {
    if (!dirtyRef.current) return true;
    setFeedback(draftGuardMessage);
    return false;
  }
  const guardRef = useRef(guardDraft);
  guardRef.current = guardDraft;
  useEffect(() => {
    registerNavigationGuard?.(() => guardRef.current());
    return () => registerNavigationGuard?.(null);
  }, [registerNavigationGuard]);

  useEffect(() => {
    let active = true;
    setEntries(null); setOverview(null); setError(""); setFilter("all"); setIssues([]); setFeedback("");
    void Promise.all([
      m1.getProjectOverview(project.projectId),
      ...episodeIds(project.episodeCount).map(async episodeId => {
        const [episodeResult, script] = await Promise.all([
          m1.getEpisodeSnapshot(project.projectId, episodeId), m1.getScriptSnapshot(project.projectId, episodeId),
        ]);
        if (!episodeResult.ok || !script.ok) throw new Error(issueText(!episodeResult.ok ? episodeResult.issues : !script.ok ? script.issues : []));
        return { episodeId, episode: episodeResult.data, script: script.data };
      }),
    ]).then(([overviewResult, ...loaded]) => {
      if (!active) return;
      if (!overviewResult.ok) throw new Error(issueText(overviewResult.issues));
      const entries = loaded as StoryboardEntry[];
      setOverview(overviewResult.data); setEntries(entries);
      const first = entries.find(entry => entry.episode.available) ?? entries[0];
      setSelectedEpisodeId(first?.episodeId ?? "");
      resetDraft(first?.episode.available ? first.episode.shots[0] : undefined);
    }).catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "分镜快照读取失败。"); });
    return () => { active = false; };
  }, [project.projectId, project.episodeCount]);

  const canEdit = Boolean(episode && !episode.readOnly && hasM3Method("editEpisodeShot"));
  const canMark = Boolean(episode && !episode.readOnly && hasM3Method("markShotHandled"));
  const canDelete = Boolean(episode && !episode.readOnly && hasM3Method("deleteEpisodeShot"));
  const canApprove = Boolean(episode && !episode.readOnly && hasM3Method("approveEpisode"));
  const canRegenerate = Boolean(episode && !episode.readOnly && hasM1Method("estimateProject") && hasM1Method("startProjectJob"));
  const episodeIndex = useMemo(() => entries?.findIndex(entry => entry.episodeId === selectedEpisodeId) ?? -1, [entries, selectedEpisodeId]);

  async function reloadOverview() {
    const result = await m1.getProjectOverview(project.projectId);
    if (result.ok) setOverview(result.data);
    else setFeedback(issueText(result.issues));
  }
  function acceptSnapshot(snapshot: EpisodeSnapshot, preferredShotId?: string): boolean {
    if (!snapshot.available) { setFeedback(snapshot.message); return false; }
    setEntries(previous => previous?.map(entry => entry.episodeId === snapshot.episodeId ? { ...entry, episode: snapshot } : entry) ?? null);
    const preferred = snapshot.shots.find(card => card.shot.shotId === preferredShotId);
    const previousIndex = episode?.shots.findIndex(card => card.shot.shotId === selectedShotId) ?? 0;
    resetDraft(preferred ?? snapshot.shots[Math.min(Math.max(previousIndex, 0), Math.max(snapshot.shots.length - 1, 0))]);
    setIssues([]); setView("content"); setFilter("all");
    return true;
  }
  function reject(result: ApiResult<EpisodeSnapshot>, prefix: string) {
    if (result.ok) return;
    setIssues(result.issues); setFeedback(`${prefix}${issueText(result.issues)}`);
  }

  function selectEpisode(entry: StoryboardEntry) {
    if (!guardDraft()) return;
    setSelectedEpisodeId(entry.episodeId); setFilter("all"); setIssues([]); setFeedback(""); setView("content");
    resetDraft(entry.episode.available ? entry.episode.shots[0] : undefined);
  }
  function selectShot(shotId: string) {
    if (!guardDraft() || shotId === selectedShotId) return;
    resetDraft(episode?.shots.find(card => card.shot.shotId === shotId)); setFeedback("");
  }
  function selectFilter(next: ShotFilter) {
    if (!guardDraft()) return;
    setFilter(next); setFeedback("");
    if (episode && selectedShot && !matchesFilter(selectedShot, next)) resetDraft(episode.shots.find(card => matchesFilter(card, next)));
  }
  function selectView(next: "content" | "trace") {
    if (!guardDraft()) return;
    setView(next); setFeedback("");
  }
  function guardedBack() { if (guardDraft()) onBack(); }

  async function saveShot() {
    if (!selectedShot || !draft || !canEdit) return;
    setBusy(true); setFeedback("");
    const result = await m3.editEpisodeShot(project.projectId, selectedEpisodeId, selectedShot.shot.shotId, draft.values);
    if (result.ok && acceptSnapshot(result.data, selectedShot.shot.shotId)) {
      await reloadOverview(); setFeedback("镜头已保存，页面已更新为后端返回的最新快照。");
    } else if (!result.ok) {
      setIssues(result.issues); setFeedback("保存未成功，当前输入已保留，请按后端提示处理。");
    }
    setBusy(false);
  }
  async function markHandled() {
    if (!selectedShot || !canMark || !guardDraft()) return;
    setBusy(true); setFeedback("");
    const result = await m3.markShotHandled(project.projectId, selectedEpisodeId, selectedShot.shot.shotId);
    if (result.ok && acceptSnapshot(result.data, selectedShot.shot.shotId)) {
      await reloadOverview(); setFeedback("已标记为已处理；后续修改仍需单独保存镜头。");
    } else if (!result.ok) reject(result, "处理未成功：");
    setBusy(false);
  }
  async function confirmDelete() {
    if (!deleteCard || !canDelete) return;
    setBusy(true); setFeedback("");
    const result = await m3.deleteEpisodeShot(project.projectId, selectedEpisodeId, deleteCard.shot.shotId);
    if (result.ok && acceptSnapshot(result.data)) {
      setDeleteCard(null); await reloadOverview(); setFeedback("镜头已删除，页面已更新为后端返回的最新快照。");
    } else if (!result.ok) { setDeleteCard(null); reject(result, "删除未成功："); }
    setBusy(false);
  }
  async function approve() {
    if (!canApprove || !guardDraft()) return;
    setBusy(true); setFeedback("");
    const result = await m3.approveEpisode(project.projectId, selectedEpisodeId);
    if (result.ok && acceptSnapshot(result.data, selectedShotId)) {
      await reloadOverview(); setFeedback("本集已确认；未自动报价，也没有运行后续节点。");
    } else if (!result.ok) reject(result, "确认未成功：");
    setBusy(false);
  }
  async function prepareQuote() {
    if (!canRegenerate || !guardDraft()) return;
    setBusy(true); setFeedback("");
    const result = await m1.estimateProject(project.projectId, { action: "rerun", key: `n5/${selectedEpisodeId}` });
    if (result.ok) { setQuote(result.data); requestId.current = crypto.randomUUID(); }
    else setFeedback(issueText(result.issues));
    setBusy(false);
  }
  function closeQuote() { setQuote(null); requestId.current = null; }
  async function startRerun(force: boolean) {
    if (!quote || !requestId.current) return;
    setBusy(true); setFeedback("");
    const result = await m1.startProjectJob({ projectId: project.projectId, quoteId: quote.quoteId, requestId: requestId.current, force });
    if (result.ok) {
      closeQuote(); await reloadOverview(); setFeedback("重新生成任务已开始；可在作品总览查看进度。");
    } else {
      if (result.issues.some(issue => issue.code === "quote_changed")) closeQuote();
      setIssues(result.issues); setFeedback(issueText(result.issues));
    }
    setBusy(false);
  }

  async function locate(issue: Issue) {
    const target = issue.target;
    if (!target || (target.section !== "shot" && target.section !== "episode")) return;
    // 保存失败后的当前字段定位不离开镜头，也不重建草稿；其余跳转继续受未保存保护。
    const locateCurrentField = Boolean(dirtyRef.current && target.section === "shot" && target.field
      && target.episodeId === selectedEpisodeId && target.shotId === selectedShotId);
    if (!locateCurrentField && !guardDraft()) return;
    const entry = entries?.find(item => item.episodeId === target.episodeId);
    if (!entry?.episode.available) { setFeedback("问题目标已失效，请刷新快照后再查看。"); return; }
    let card: ShotCard | undefined;
    if (target.section === "shot" && target.shotId) {
      card = entry.episode.shots.find(item => item.shot.shotId === target.shotId);
      if (!card) { setFeedback("问题所指镜头已删除或引用已失效，请刷新快照后再查看。"); return; }
    }
    if (!locateCurrentField) {
      setSelectedEpisodeId(entry.episodeId); setFilter("all"); setView("content");
      if (card) resetDraft(card);
    }
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const field = target.section === "shot" ? target.field : undefined;
    const locationField = field?.startsWith("lineIds[") ? "lineIds" : field;
    const selector = locationField ? `[data-review2-field="${CSS.escape(locationField)}"]` : card ? "[data-shot-inspector-title]" : "[data-episode-summary]";
    let element = root.current?.querySelector<HTMLElement>(selector);
    if (element?.classList.contains("sr-only")) element = element.closest<HTMLElement>("[data-review2-field]:not(.sr-only), .shot-references") ?? element;
    if (!element) { setFeedback("问题字段当前不可定位，请按后端提示检查。"); return; }
    // 禁止焦点连带滚动页面；只需让字段在自己的属性面板内可见。
    element.focus({ preventScroll: true });
    const scrollArea = element.closest<HTMLElement>(".inspector-scroll");
    if (scrollArea) {
      const fieldRect = element.getBoundingClientRect();
      const areaRect = scrollArea.getBoundingClientRect();
      const above = fieldRect.top - areaRect.top;
      const below = fieldRect.bottom - areaRect.bottom;
      if (above < 0) scrollArea.scrollTop += above - 12;
      else if (below > 0) scrollArea.scrollTop += below + 12;
    }
    setFeedback("");
  }

  if (error) return <div className="page-loading"><div><p className="form-error" role="alert">{error}</p>
    <button className="btn" type="button" onClick={guardedBack}>返回作品总览</button></div></div>;
  if (!entries) return <div className="page-loading"><span className="status running">正在读取剧集与分镜</span></div>;
  if (!entries.length) return <div className="page-loading"><div><p>尚未规划分集，暂无可查看的分镜。</p>
    <button className="btn" type="button" onClick={guardedBack}>返回作品总览</button></div></div>;

  return <div className="storyboard-page" ref={root}>
    <StoryboardEpisodes entries={entries} selectedId={selectedEpisodeId} overview={overview} onSelect={selectEpisode} />
    <StoryboardWorkspace current={current} episodeIndex={episodeIndex} overview={overview} selectedShotId={selectedShotId}
      filter={filter} issues={issues} busy={busy} canApprove={canApprove} canRegenerate={canRegenerate}
      onBack={guardedBack} onSelectShot={selectShot} onFilter={selectFilter} onLocate={issue => void locate(issue)}
      onApprove={() => void approve()} onRegenerate={() => void prepareQuote()} />
    <StoryboardEditor card={selectedShot} draft={draft} dirty={dirty} view={view}
      script={current?.script ?? unavailableScript} characterNames={episode?.characterNames ?? {}}
      readOnly={Boolean(episode?.readOnly)} canEdit={canEdit} canMark={canMark} canDelete={canDelete} busy={busy} feedback={feedback}
      onChange={setDraft} onView={selectView} onSave={() => void saveShot()} onDiscard={() => { resetDraft(selectedShot); setFeedback(""); }}
      onMark={() => void markHandled()} onDelete={() => { if (guardDraft()) setDeleteCard(selectedShot ?? null); }} />
    {deleteCard && <DeleteShotDialog card={deleteCard} busy={busy} onCancel={() => setDeleteCard(null)} onConfirm={() => void confirmDelete()} />}
    {quote && <RegenerateDialog quote={quote} busy={busy} onClose={closeQuote} onStart={force => void startRerun(force)} />}
  </div>;
}
