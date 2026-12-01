import { useEffect } from "react";
import type { ChapterCard, DroppedPoint, EpisodeCardView } from "../../shared/read-models";
import { DecisionEditor, EpisodeEditor } from "./Review1PlanEditors";
import { decisionPoints, focusReviewTarget, type Review1Locate, type Review1Save } from "./review1-utils";

export default function Review1Plan({ episodes, dropped, chapters, disabled, busy, activeEditor, locate, onDirty, onSave }: {
  episodes: EpisodeCardView[]; dropped: DroppedPoint[]; chapters: ChapterCard[];
  disabled: boolean; busy: boolean; activeEditor: string | null; locate: Review1Locate;
  onDirty(editorId: string | null): void; onSave: Review1Save;
}) {
  const points = decisionPoints(chapters, dropped);
  const target = locate?.target;
  useEffect(() => {
    if (target?.section !== "episodes" && target?.section !== "dropped") return;
    const frame = requestAnimationFrame(() => focusReviewTarget(target));
    return () => cancelAnimationFrame(frame);
  }, [locate?.nonce]);
  return <div className="plan-review">
    <section aria-label="分集计划" data-review-list="episodes"><div className="plan-list">
      {episodes.map((episode, index) => <article className="plan-row panel" key={episode.episodeId}
        data-review-section="episodes" data-episode-id={episode.episodeId}>
        <div className="plan-number"><span>第 {index + 1} 集</span><strong>{episode.estimatedSec}<small> 秒</small></strong></div>
        <div key={`${episode.episodeId}:${JSON.stringify(episode)}`}>
          <EpisodeEditor episode={episode} points={points} disabled={disabled} busy={busy} activeEditor={activeEditor} onDirty={onDirty} onSave={onSave} />
        </div>
      </article>)}
    </div></section>
    <section className="dropped-section" aria-label="情节点取舍" data-review-list="dropped"><h2>情节点取舍</h2>
      <p className="read-only-note">逐条保留、合并或删除；恢复后仍可再次调整。是否满足审核要求由后端判断。</p>
      {!points.length && <p className="quiet">没有可设置取舍的情节点。</p>}
      {points.map(point => <article className="dropped-row panel" key={point.plotPointId}
        data-review-section="dropped" data-plot-point-id={point.plotPointId}>
        <div key={`${point.plotPointId}:${JSON.stringify(point)}`}>
          <DecisionEditor point={point} points={points} disabled={disabled} busy={busy} activeEditor={activeEditor} onDirty={onDirty} onSave={onSave} />
        </div>
      </article>)}
    </section>
  </div>;
}
