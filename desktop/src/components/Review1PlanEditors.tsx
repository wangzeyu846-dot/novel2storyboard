import { useState } from "react";
import type { EpisodeCardView } from "../../shared/read-models";
import { AreaField, EditorActions, SelectField, TextField } from "./Review1Fields";
import { decisionLabels, pointLabel, type DecisionPoint, type Review1Save } from "./review1-utils";

interface Props {
  disabled: boolean; busy: boolean; activeEditor: string | null;
  onDirty(editorId: string | null): void; onSave: Review1Save;
}

export function EpisodeEditor({ episode, points, disabled, busy, activeEditor, onDirty, onSave }: Props & {
  episode: EpisodeCardView; points: DecisionPoint[];
}) {
  const editorId = `episode:${episode.episodeId}`;
  const [draft, setDraft] = useState({ title: episode.title, synopsis: episode.synopsis, hook: episode.hook,
    plotPointIds: episode.plotPointIds });
  const [dirty, setDirty] = useState(false);
  function update(values: Partial<typeof draft>) { setDraft(current => ({ ...current, ...values })); setDirty(true); onDirty(editorId); }
  function discard() { setDraft({ title: episode.title, synopsis: episode.synopsis, hook: episode.hook,
    plotPointIds: episode.plotPointIds }); setDirty(false); onDirty(null); }
  async function save() {
    const saved = await onSave({ kind: "updateEpisode", episodeId: episode.episodeId, values: draft }, editorId);
    if (saved) { setDirty(false); onDirty(null); }
  }
  return <div className="episode-editor"><div className="review-form-grid">
    <TextField label="分集标题" field="title" value={draft.title} disabled={disabled || Boolean(activeEditor && activeEditor !== editorId)} onChange={title => update({ title })} />
    <AreaField label="分集梗概" field="synopsis" value={draft.synopsis} disabled={disabled || Boolean(activeEditor && activeEditor !== editorId)} onChange={synopsis => update({ synopsis })} />
    <div className="form-span-2"><AreaField label="结尾钩子" field="hook" value={draft.hook} disabled={disabled || Boolean(activeEditor && activeEditor !== editorId)}
      onChange={hook => update({ hook })} /></div>
    <fieldset className="review-checkboxes form-span-2" data-review-field="plotPointIds" tabIndex={-1} disabled={disabled || Boolean(activeEditor && activeEditor !== editorId)}>
      <legend>包含情节点</legend>{points.map(point => <label key={point.plotPointId}>
        <input type="checkbox" checked={draft.plotPointIds.includes(point.plotPointId)} onChange={() => {
          const next = draft.plotPointIds.includes(point.plotPointId)
            ? draft.plotPointIds.filter(id => id !== point.plotPointId) : [...draft.plotPointIds, point.plotPointId];
          // 恢复前面的情节点时不能按勾选先后追加，提交顺序沿用章节理解中的原文顺序。
          update({ plotPointIds: points.filter(item => next.includes(item.plotPointId)).map(item => item.plotPointId) });
        }} />{pointLabel(point)}</label>)}
    </fieldset>
    <div className="form-span-2"><EditorActions dirty={dirty} disabled={disabled || Boolean(activeEditor && activeEditor !== editorId)} busy={busy}
      saveLabel="保存分集" onSave={() => void save()} onDiscard={discard} /></div>
  </div></div>;
}

export function DecisionEditor({ point, points, disabled, busy, activeEditor, onDirty, onSave }: Props & {
  point: DecisionPoint; points: DecisionPoint[];
}) {
  const editorId = `decision:${point.plotPointId}`;
  const initialDecision = point.status === "keep" || point.status === "merge" || point.status === "drop" ? point.status : "";
  const [decision, setDecision] = useState(initialDecision);
  const [mergedInto, setMergedInto] = useState(point.mergedInto ?? "");
  const [reason, setReason] = useState(point.reason ?? "");
  const [reasonTouched, setReasonTouched] = useState(false);
  const [dirty, setDirty] = useState(false);
  function change(action: () => void) { action(); setDirty(true); onDirty(editorId); }
  function discard() { setDecision(initialDecision); setMergedInto(point.mergedInto ?? ""); setReason(point.reason ?? "");
    setReasonTouched(false); setDirty(false); onDirty(null); }
  async function save() {
    const saved = await onSave({ kind: "updateDecision", plotPointId: point.plotPointId,
      decision: decision as "keep" | "merge" | "drop", mergedInto: mergedInto || null,
      ...(reasonTouched ? { reason: reason || null } : {}) }, editorId);
    if (saved) { setDirty(false); onDirty(null); }
  }
  const statusLabel = point.status ? decisionLabels[point.status] : "旧快照未提供";
  return <div className="decision-editor"><strong>{pointLabel(point)}</strong><div className="review-form-grid">
    <SelectField label={`取舍（当前：${statusLabel}）`} field="decision" value={decision} disabled={disabled || Boolean(activeEditor && activeEditor !== editorId)}
      options={[{ value: "", label: statusLabel }, { value: "keep", label: "保留" },
        { value: "merge", label: "合并" }, { value: "drop", label: "删除" }]}
      onChange={value => change(() => setDecision(value as typeof decision))} />
    <SelectField label="并入情节点" field="mergedInto" value={mergedInto} disabled={disabled || Boolean(activeEditor && activeEditor !== editorId)}
      options={[{ value: "", label: "不指定并入目标" }, ...points.filter(item => item.plotPointId !== point.plotPointId)
        .map(item => ({ value: item.plotPointId, label: pointLabel(item) }))]}
      onChange={value => change(() => setMergedInto(value))} />
    <div className="form-span-2"><AreaField label="取舍理由" field="reason" value={reason} disabled={disabled || Boolean(activeEditor && activeEditor !== editorId)}
      onChange={value => change(() => { setReason(value); setReasonTouched(true); })} /></div>
    <div className="form-span-2"><EditorActions dirty={dirty} disabled={disabled || Boolean(activeEditor && activeEditor !== editorId)} busy={busy}
      saveLabel="保存取舍" onSave={() => void save()} onDiscard={discard} /></div>
  </div></div>;
}
