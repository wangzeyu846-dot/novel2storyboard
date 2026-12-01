import type { Issue, ProjectOverview } from "../../shared/contracts";
import StoryboardIssues from "./StoryboardIssues";
import StoryboardShotCard from "./StoryboardShotCard";
import type { StoryboardEntry } from "./StoryboardEpisodes";
import { episodeStatus } from "./storyboard-edit";
import { matchesFilter, shotLabel, type ShotFilter } from "./storyboard-utils";

const filters: { id: ShotFilter; label: string }[] = [
  { id: "all", label: "全部" }, { id: "issues", label: "有提示" },
  { id: "human", label: "需人工处理" }, { id: "edited", label: "你改过" },
];

export default function StoryboardWorkspace({ current, episodeIndex, overview, selectedShotId, filter, issues,
  busy, canApprove, canRegenerate, onBack, onSelectShot, onFilter, onLocate, onApprove, onRegenerate }: {
  current?: StoryboardEntry; episodeIndex: number; overview: ProjectOverview | null; selectedShotId: string;
  filter: ShotFilter; issues: Issue[]; busy: boolean; canApprove: boolean; canRegenerate: boolean;
  onBack(): void; onSelectShot(shotId: string): void; onFilter(filter: ShotFilter): void;
  onLocate(issue: Issue): void; onApprove(): void; onRegenerate(): void;
}) {
  const episode = current?.episode.available ? current.episode : null;
  if (!episode) return <section className="shot-studio"><div className="episode-unavailable"><span className="status idle">尚未生成</span>
    <h2>{current?.episode.available === false ? current.episode.message : "请选择一集"}</h2>
    <p>未生成是正常流程状态，不使用空镜头卡代替。</p><button className="btn" type="button" onClick={onBack}>返回作品总览</button></div></section>;
  const shown = episode.shots.filter(card => matchesFilter(card, filter));
  const status = episodeStatus(overview, episode.episodeId);
  return <section className="shot-studio">
    <div className="episode-summary"><div className="summary-top"><div>
      <span className="quiet">第 {episodeIndex + 1} 集 · {episode.readOnly ? "只读" : status}</span>
      <h2 tabIndex={-1} data-episode-summary>{episode.title}</h2></div>
      <span className={`badge${status === "已确认" ? " success" : ""}`}>{status}</span><div className="spacer" />
      <button className="btn btn-small" type="button" disabled={!canApprove || episode.readOnly || busy}
        title={!canApprove ? "确认方法尚未接入或当前作品只读" : undefined} onClick={onApprove}>确认本集</button></div>
      <div className="summary-stats"><strong className="num">{episode.shotCount} 个镜头</strong><strong className="num">{episode.totalSec} 秒</strong>
        <span>台词 {episode.dialogueChars} 字</span><span>{episode.readOnly ? "示例作品只读" : "保存与确认由后端校验"}</span></div>
      <div className="shot-tools"><div className="tabs" role="tablist" aria-label="镜头筛选">
        {filters.map(item => <button className="tab" type="button" role="tab" key={item.id} aria-selected={filter === item.id}
          onClick={() => onFilter(item.id)}>{item.label}<span className="count">{item.id === "all" ? episode.shots.length
            : episode.shots.filter(card => matchesFilter(card, item.id)).length}</span></button>)}</div><div className="spacer" />
        <button className="text-button" type="button" disabled={!canRegenerate || episode.readOnly || busy}
          title={!canRegenerate ? "重新生成报价或任务接口尚未接入，或当前作品只读" : undefined} onClick={onRegenerate}>重新生成</button></div>
    </div>
    {(episode.warnings.length > 0 || episode.legacyWarnings.length > 0) && <div className="episode-warnings">
      {[...episode.warnings, ...episode.legacyWarnings].map(warning => <p key={warning}>{warning}</p>)}</div>}
    <StoryboardIssues issues={issues} onLocate={onLocate} />
    <div className="story-filmstrip" aria-label="镜头胶片带">
      {shown.length ? shown.map(card => <StoryboardShotCard key={card.shot.shotId} card={card}
        selected={card.shot.shotId === selectedShotId} onSelect={() => onSelectShot(card.shot.shotId)} />)
        : <p className="empty-filter">当前筛选下没有镜头。</p>}
    </div>
    <div className="story-timeline"><div className="timeline-head"><strong>本集时间线</strong><span>格宽按镜头时长分配</span><div className="spacer" />
      <span className="num">共 {episode.totalSec} 秒</span></div>
      <div className="timeline-track with-scenes" aria-label="镜头时间线">
        {episode.shots.map((card, index) => {
          const sceneStart = index === 0 || card.sceneNo !== episode.shots[index - 1].sceneNo;
          return <button type="button" key={card.shot.shotId}
            className={`${card.shot.shotId === selectedShotId ? "selected " : ""}${card.needsHuman ? "issue " : ""}${sceneStart ? "scene-start" : ""}`}
            style={{ flexGrow: card.shot.durationSec }} aria-label={`${shotLabel(card)}，${card.shot.durationSec} 秒`}
            onClick={() => onSelectShot(card.shot.shotId)}><span>{shotLabel(card)}</span></button>;
        })}</div>
      {episode.deleted.length > 0 && <p className="quiet">相对原始输出已删除 {episode.deleted.length} 个镜头。</p>}
    </div>
  </section>;
}
