import type { EpisodeSnapshot, ProjectOverview, ScriptSnapshot } from "../../shared/contracts";
import { episodeStatus } from "./storyboard-edit";

export interface StoryboardEntry {
  episodeId: string;
  episode: EpisodeSnapshot;
  script: ScriptSnapshot;
}

export default function StoryboardEpisodes({ entries, selectedId, overview, onSelect }: {
  entries: StoryboardEntry[];
  selectedId: string;
  overview: ProjectOverview | null;
  onSelect(entry: StoryboardEntry): void;
}) {
  const availableCount = entries.filter(entry => entry.episode.available).length;
  return <aside className="episode-rail" aria-label="剧集列表">
    <div className="episode-head"><strong>剧集</strong><small>{entries.length} 集 · {availableCount} 集可查看</small></div>
    <div className="episode-list">
      {entries.map((entry, index) => {
        const episode = entry.episode;
        return <button className="episode-choice" type="button" key={entry.episodeId}
          aria-pressed={selectedId === entry.episodeId} onClick={() => onSelect(entry)}>
          <strong><span className="num">{String(index + 1).padStart(2, "0")}</span>　{episode.available ? episode.title : "尚未生成"}</strong>
          <small>{episode.available ? <><span>{episode.totalSec} 秒 · {episode.shotCount} 镜</span><span>{episodeStatus(overview, entry.episodeId)}</span></>
            : <><span>分镜尚未生成</span><span>未开始</span></>}</small>
        </button>;
      })}
    </div>
    <p className="episode-rail-note">剧集内容来自分镜快照；待审核与已确认状态来自作品总览。</p>
  </aside>;
}
