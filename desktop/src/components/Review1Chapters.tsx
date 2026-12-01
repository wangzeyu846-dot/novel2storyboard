import { useEffect, useState } from "react";
import type { SourceSnapshot } from "../../shared/contracts";
import type { ChapterCard } from "../../shared/read-models";
import Review1PointEditor from "./Review1PointEditor";
import { focusReviewTarget, importanceLabels, type Review1Locate, type Review1Save } from "./review1-utils";

export default function Review1Chapters({ chapters, source, characters, locations, disabled, busy, locate, guard, onDirty, onSave }: {
  chapters: ChapterCard[]; source: SourceSnapshot; characters: string[]; locations: string[];
  disabled: boolean; busy: boolean; locate: Review1Locate;
  guard(): boolean; onDirty(editorId: string | null): void; onSave: Review1Save;
}) {
  const [chapterNumber, setChapterNumber] = useState<number | null>(chapters[0]?.chapter ?? null);
  const [pointId, setPointId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const chapter = chapters.find(item => item.chapter === chapterNumber) ?? chapters[0];
  const point = adding ? null : chapter?.points.find(item => item.plotPointId === pointId) ?? chapter?.points[0] ?? null;
  const original = source.chapters.find(item => item.chapter === chapter?.chapter);
  const target = locate?.target;
  useEffect(() => {
    if (target?.section !== "chapters") return;
    const owner = target.plotPointId ? chapters.find(item => item.points.some(pointItem => pointItem.plotPointId === target.plotPointId)) : null;
    if (target.chapter !== undefined || owner) setChapterNumber(target.chapter ?? owner?.chapter ?? null);
    setPointId(target.plotPointId ?? null); setAdding(false);
  }, [locate?.nonce]);
  useEffect(() => {
    if (target?.section !== "chapters") return;
    const frame = requestAnimationFrame(() => focusReviewTarget(target));
    return () => cancelAnimationFrame(frame);
  }, [chapterNumber, pointId, adding, locate?.nonce]);
  if (!chapter) return <p className="quiet">没有可显示的章节理解。</p>;
  function selectChapter(value: number) {
    if (!guard()) return;
    setChapterNumber(value); setPointId(null); setAdding(false);
  }
  function selectPoint(value: string) {
    if (!guard()) return;
    setPointId(value); setAdding(false);
  }
  return <div className="chapter-review">
    <nav className="review-chapter-list" aria-label="章节列表" data-review-list="chapters">
      {chapters.map(item => <button type="button" key={item.chapter} aria-pressed={item.chapter === chapter.chapter}
        onClick={() => selectChapter(item.chapter)}><strong>第 {item.chapter} 章</strong><small>{item.title}</small></button>)}
    </nav>
    <div className="chapter-review-detail">
      <header className="review-section-title" data-review-section="chapters" data-chapter={chapter.chapter}>
        <div><h2>第 {chapter.chapter} 章　{chapter.title}</h2>
          <p data-review-field="summary" data-review-chapter-summary="true" tabIndex={-1}>{chapter.summary}</p></div>
        <button className="btn btn-small" type="button" disabled={disabled || busy} onClick={() => {
          if (!guard()) return; setAdding(true); setPointId(null); onDirty(`point:${chapter.chapter}:new`);
        }}>新增情节点</button></header>
      <div className="chapter-compare">
        <section aria-label="情节点"><h3>情节点</h3><div className="review-point-list">
          {chapter.points.map(item => <button type="button" key={item.plotPointId} className="review-point"
            aria-pressed={!adding && item.plotPointId === point?.plotPointId} onClick={() => selectPoint(item.plotPointId)}>
            <span className="badge">{importanceLabels[item.importance]}</span><strong>{item.summary}</strong>
            <small>原文第 {item.paragraphs[0]}～{item.paragraphs[1]} 段</small>
            <span>人物：{item.characters.join("、") || "无"} · 地点：{item.location ?? "无"}</span>
          </button>)}
        </div></section>
        <section className="source-paragraphs" aria-label="原文对照"><h3>原文对照</h3>
          {original?.paragraphs.map(paragraph => {
            const selected = point && paragraph.index >= point.paragraphs[0] && paragraph.index <= point.paragraphs[1];
            return <p key={paragraph.index} className={selected ? "selected" : ""}><small>第 {paragraph.index} 段</small>{paragraph.text}</p>;
          }) ?? <p>{point?.paragraphText || "找不到这一章的原文。"}</p>}
        </section>
      </div>
      <div key={`${chapter.chapter}:${point?.plotPointId ?? "new"}:${JSON.stringify(point)}`}>
        <Review1PointEditor chapter={chapter.chapter} point={point} characters={characters} locations={locations}
          disabled={disabled} busy={busy} onDirty={onDirty} onSave={onSave}
          onDone={() => { setAdding(false); setPointId(null); }} />
      </div>
    </div>
  </div>;
}
