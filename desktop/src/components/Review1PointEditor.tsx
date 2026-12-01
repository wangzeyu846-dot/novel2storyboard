import { useState } from "react";
import type { Importance, PointCard } from "../../shared/read-models";
import { AreaField, EditorActions, SelectField } from "./Review1Fields";
import { importanceLabels, type Review1Save } from "./review1-utils";

const importanceOptions = Object.entries(importanceLabels).map(([value, label]) => ({ value, label }));

export default function Review1PointEditor({ chapter, point, characters, locations, disabled, busy,
  onDirty, onSave, onDone }: {
  chapter: number; point: PointCard | null; characters: string[]; locations: string[];
  disabled: boolean; busy: boolean; onDirty(editorId: string | null): void; onSave: Review1Save; onDone(): void;
}) {
  const editorId = `point:${chapter}:${point?.plotPointId ?? "new"}`;
  const [summary, setSummary] = useState(point?.summary ?? "");
  const [start, setStart] = useState(point?.paragraphs[0] ?? 1);
  const [end, setEnd] = useState(point?.paragraphs[1] ?? 1);
  const [importance, setImportance] = useState<Importance>(point?.importance ?? "core");
  const [selectedCharacters, setSelectedCharacters] = useState(point?.characters ?? []);
  const [location, setLocation] = useState(point?.location ?? "");
  const [dirty, setDirty] = useState(!point);
  const [confirmDelete, setConfirmDelete] = useState(false);
  function change(action: () => void) { action(); setDirty(true); onDirty(editorId); }
  function discard() {
    setSummary(point?.summary ?? ""); setStart(point?.paragraphs[0] ?? 1); setEnd(point?.paragraphs[1] ?? 1);
    setImportance(point?.importance ?? "core"); setSelectedCharacters(point?.characters ?? []); setLocation(point?.location ?? "");
    setDirty(false); setConfirmDelete(false); onDirty(null); if (!point) onDone();
  }
  async function save() {
    const saved = await onSave({ kind: "upsertPlotPoint", chapter, plotPointId: point?.plotPointId ?? null,
      values: { summary, paragraphs: [start, end], importance, characters: selectedCharacters, location: location || null } }, editorId);
    if (saved) { setDirty(false); onDirty(null); onDone(); }
  }
  async function remove() {
    if (!point) return;
    if (!confirmDelete) { setConfirmDelete(true); return; }
    const saved = await onSave({ kind: "deletePlotPoint", chapter, plotPointId: point.plotPointId }, editorId);
    if (saved) { onDirty(null); onDone(); }
  }
  return <section className="point-editor panel" data-review-section="chapters" data-chapter={chapter}
    data-plot-point-id={point?.plotPointId} aria-label={point ? "编辑情节点" : "新增情节点"}>
    <div className="panel-head"><h3>{point ? "编辑情节点" : "新增情节点"}</h3><div className="spacer" />
      {point && <button className="btn btn-quiet btn-small" type="button" disabled={disabled || busy || dirty} onClick={() => void remove()}>
        {confirmDelete ? "再次点击确认删除" : "删除情节点"}</button>}</div>
    <div className="review-form-grid point-form">
      <div className="form-span-2"><AreaField label="情节点摘要" field="summary" value={summary} disabled={disabled}
        onChange={value => change(() => setSummary(value))} /></div>
      <label className="review-form-field"><span>原文起始段</span><input className="input" type="number" data-review-field="paragraphs"
        value={start} disabled={disabled} onChange={event => change(() => setStart(Number(event.target.value)))} /></label>
      <label className="review-form-field"><span>原文结束段</span><input className="input" type="number" data-review-field="paragraphs"
        value={end} disabled={disabled} onChange={event => change(() => setEnd(Number(event.target.value)))} /></label>
      <SelectField label="重要度" field="importance" value={importance} disabled={disabled} options={importanceOptions}
        onChange={value => change(() => setImportance(value as Importance))} />
      <SelectField label="地点" field="location" value={location} disabled={disabled}
        options={[{ value: "", label: "无地点" }, ...locations.map(name => ({ value: name, label: name }))]}
        onChange={value => change(() => setLocation(value))} />
      <fieldset className="review-checkboxes form-span-2" data-review-field="characters" tabIndex={-1} disabled={disabled}>
        <legend>相关人物</legend>{characters.map(name => <label key={name}><input type="checkbox" checked={selectedCharacters.includes(name)}
          onChange={() => change(() => setSelectedCharacters(current => current.includes(name)
            ? current.filter(item => item !== name) : [...current, name]))} />{name}</label>)}
      </fieldset>
      <div className="form-span-2"><EditorActions dirty={dirty} disabled={disabled} busy={busy}
        saveLabel={point ? "保存情节点" : "新增并保存"} onSave={() => void save()} onDiscard={discard} /></div>
    </div>
  </section>;
}
