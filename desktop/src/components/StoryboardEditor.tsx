import type { ScriptSnapshot, ShotEditValues } from "../../shared/contracts";
import type { ShotCard } from "../../shared/read-models";
import type { ShotDraft } from "./storyboard-edit";
import { StoryboardScript, StoryboardTrace } from "./StoryboardTrace";
import { beatLabels, cameraAngleLabels, characterName, dialogueLabels, dialogueSpeakerName,
  movementLabels, placeholderLabel, shotLabel, shotSizeLabels, shotStatusLabels } from "./storyboard-utils";

function options<T extends string>(labels: Record<T, string>): { value: T; label: string }[] {
  return Object.entries(labels).map(([value, label]) => ({ value: value as T, label: label as string }));
}

function EnumField<T extends string>({ label, value, values, disabled, onChange }: {
  label: string; value: T; values: Record<T, string>; disabled: boolean; onChange(value: T): void;
}) {
  return <div className="field"><label htmlFor={`shot-${label}`}>{label}</label>
    <select className="select" id={`shot-${label}`} data-review2-field={label === "景别" ? "shotSize"
      : label === "机位" ? "cameraAngle" : label === "运镜" ? "cameraMovement" : "beat"}
      value={value} disabled={disabled} onChange={event => onChange(event.target.value as T)}>
      {options(values).map(item => <option value={item.value} key={item.value}>{item.label}</option>)}</select></div>;
}

function MessageList({ title, values, human = false }: { title: string; values: string[]; human?: boolean }) {
  if (!values.length) return null;
  return <div className={`shot-messages${human ? " human" : ""}`}><strong>{title}</strong>
    <ul>{values.map(value => <li key={value}>{value}</li>)}</ul></div>;
}

export default function StoryboardEditor({ card, draft, dirty, view, script, characterNames, readOnly,
  canEdit, canMark, canDelete, busy, feedback, onChange, onView, onSave, onDiscard, onMark, onDelete }: {
  card?: ShotCard; draft: ShotDraft | null; dirty: boolean; view: "content" | "trace";
  script: ScriptSnapshot; characterNames: Record<string, string>; readOnly: boolean;
  canEdit: boolean; canMark: boolean; canDelete: boolean; busy: boolean; feedback: string;
  onChange(draft: ShotDraft): void; onView(view: "content" | "trace"): void;
  onSave(): void; onDiscard(): void; onMark(): void; onDelete(): void;
}) {
  if (!card || !draft) return <aside className="shot-inspector"><div className="inspector-empty">选择一个镜头查看完整内容与追溯链。</div></aside>;
  const { shot } = card;
  const disabled = readOnly || !canEdit || busy;
  const unavailable = (available: boolean) => available ? undefined : readOnly ? "示例或当前快照只读" : "这项写操作尚未接入当前应用";
  function update(patch: Partial<ShotEditValues>) {
    if (!draft) return;
    onChange({ ...draft, values: { ...draft.values, ...patch } });
  }
  function updateCharacter(index: number, field: "expression" | "posePosition", value: string) {
    if (!draft) return;
    update({ characters: draft.values.characters.map((character, position) => position === index ? { ...character, [field]: value } : character) });
  }
  const additions = Object.entries(characterNames).filter(([id]) => !draft.values.characters.some(character => character.characterId === id));
  return <aside className="shot-inspector" aria-label="镜头检查器">
    <div className="inspector-head"><div><span className="quiet">{disabled ? "只读检查器" : "镜头属性"}</span>
      <h2 tabIndex={-1} data-shot-inspector-title>{shotLabel(card)}</h2></div>
      <span className={`badge${card.needsHuman || card.edited || dirty ? " human" : ""}`}>{dirty ? "未保存"
        : card.needsHuman ? "需人工处理" : card.edited ? "你改过" : shotStatusLabels[shot.status]}</span></div>
    <div className="tabs inspector-tabs" role="tablist" aria-label="检查器视图">
      <button className="tab" type="button" role="tab" aria-selected={view === "content"} onClick={() => onView("content")}>镜头内容</button>
      <button className="tab" type="button" role="tab" aria-selected={view === "trace"} onClick={() => onView("trace")}>追溯链</button>
      <div className="spacer" /><span className="quiet">手动保存</span></div>
    <div className="inspector-scroll">
      {view === "trace" ? <StoryboardTrace card={card} dirty={dirty} /> : <>
        {dirty && <div className="dirty-notice"><strong>有未保存的修改</strong><span>切换镜头、剧集或执行其他操作前，请先保存或放弃。</span></div>}
        <section className="inspector-section"><div className="form-grid shot-meta-grid">
          <EnumField label="景别" value={draft.values.shotSize} values={shotSizeLabels} disabled={disabled} onChange={shotSize => update({ shotSize })} />
          <EnumField label="机位" value={draft.values.cameraAngle} values={cameraAngleLabels} disabled={disabled} onChange={cameraAngle => update({ cameraAngle })} />
          <EnumField label="运镜" value={draft.values.cameraMovement} values={movementLabels} disabled={disabled} onChange={cameraMovement => update({ cameraMovement })} />
          <EnumField label="情节节拍" value={draft.values.beat} values={beatLabels} disabled={disabled} onChange={beat => update({ beat })} />
          <div className="field"><label htmlFor="shot-duration">时长（秒）</label><input className="input" id="shot-duration" data-review2-field="durationSec"
            type="number" step="0.5" value={draft.durationText} disabled={disabled} onChange={event => onChange({ ...draft,
              durationText: event.target.value, values: { ...draft.values, durationSec: Number(event.target.value) } })} /></div>
          <div className="field full"><label htmlFor="shot-summary">一句话内容</label><textarea className="textarea" id="shot-summary"
            data-review2-field="summary" value={draft.values.summary} disabled={disabled} onChange={event => update({ summary: event.target.value })} /></div>
          <div className="field full"><label htmlFor="shot-keyframe">画面描述</label><textarea className="textarea" id="shot-keyframe"
            data-review2-field="keyframe" value={draft.values.keyframe} disabled={disabled} onChange={event => update({ keyframe: event.target.value })} /></div>
          <div className="field full"><label htmlFor="shot-action">动作</label><textarea className="textarea" id="shot-action"
            data-review2-field="action" value={draft.values.action} disabled={disabled} onChange={event => update({ action: event.target.value })} /></div>
        </div></section>
        <section className="inspector-section" data-review2-field="characters" tabIndex={-1}><h3>出镜角色</h3>
          {draft.values.characters.length === 0 && <p className="quiet">无角色</p>}
          <ul className="shot-characters editing">{draft.values.characters.map((character, index) => {
            const name = characterName(characterNames, character.characterId);
            const isNew = !card.shot.characters.some(saved => saved.characterId === character.characterId);
            return <li key={character.characterId} data-review2-field={`characters[${index}].characterId`} tabIndex={-1}>
              <div className="character-edit-head"><strong>{name}</strong><button className="text-button" type="button" disabled={disabled}
                onClick={() => update({ characters: draft.values.characters.filter((_, position) => position !== index) })}>移出镜头</button></div>
              {isNew && <p className="quiet">保存后可编辑</p>}
              <div className="field"><label htmlFor={`character-expression-${index}`}>{name}的表情</label><input className="input"
                id={`character-expression-${index}`} data-review2-field={`characters[${index}].expression`} value={character.expression}
                disabled={disabled || isNew} title={isNew ? "保存后可编辑" : undefined} onChange={event => updateCharacter(index, "expression", event.target.value)} /></div>
              <div className="field"><label htmlFor={`character-pose-${index}`}>{name}的站位与姿态</label><textarea className="textarea"
                id={`character-pose-${index}`} data-review2-field={`characters[${index}].posePosition`} value={character.posePosition}
                disabled={disabled || isNew} title={isNew ? "保存后可编辑" : undefined} onChange={event => updateCharacter(index, "posePosition", event.target.value)} /></div>
              <span className="sr-only" data-review2-field={`characters[${index}].outfitId`} tabIndex={-1}>服饰由后端保留</span>
            </li>;
          })}</ul>
          {additions.length > 0 && <div className="field add-character"><label htmlFor="add-shot-character">添加出镜角色</label>
            <select className="select" id="add-shot-character" value="" disabled={disabled} onChange={event => {
              const characterId = event.target.value;
              if (characterId) update({ characters: [...draft.values.characters, { characterId, expression: "自然", posePosition: "画面内" }] });
            }}><option value="">选择角色</option>{additions.map(([id, name]) => <option value={id} key={id}>{name}</option>)}</select></div>}
        </section>
        <section className="inspector-section" data-review2-field="dialogues" tabIndex={-1}><h3>台词</h3>
          {shot.dialogues.length === 0 ? <p className="quiet">本镜头无台词</p> : <ul className="shot-dialogues editing">
            {shot.dialogues.map((dialogue, index) => <li key={`${dialogue.type}-${index}`}>
              <strong tabIndex={-1} data-review2-field={`dialogues[${index}].type`}>{[dialogueSpeakerName(characterNames, dialogue.speakerId),
                dialogueLabels[dialogue.type], dialogue.emotion].filter(Boolean).join(" · ")}</strong>
              <span className="sr-only" data-review2-field={`dialogues[${index}].speakerId`} tabIndex={-1}>说话人由后端保留</span>
              <span className="sr-only" data-review2-field={`dialogues[${index}].emotion`} tabIndex={-1}>情绪由后端保留</span>
              <label htmlFor={`dialogue-text-${index}`}>台词 {index + 1} 文字</label><textarea className="textarea" id={`dialogue-text-${index}`}
                data-review2-field={`dialogues[${index}].text`} value={draft.values.dialogues[index] ?? ""} disabled={disabled}
                onChange={event => update({ dialogues: draft.values.dialogues.map((text, position) => position === index ? event.target.value : text) })} />
            </li>)}</ul>}
        </section>
        <section className="inspector-section shot-references"><h3>关联信息</h3>
          <p data-review2-field="lineIds" tabIndex={-1}>剧本行关联由后端维护，页面不显示内部编号。</p>
          <p data-review2-field="sourceRef" tabIndex={-1}>原文引用由后端维护，可在追溯链查看对应原文。</p>
          <span className="sr-only" data-review2-field="sourceRef.chapter" tabIndex={-1}>原文章节</span>
          <span className="sr-only" data-review2-field="sourceRef.paragraphs" tabIndex={-1}>原文段落</span></section>
        <section className="inspector-section"><MessageList title="待补全字段" human values={card.placeholders.map(placeholderLabel)} />
          <MessageList title="镜头提示" values={card.warnings} /><MessageList title="生成时记录的问题" values={card.issues} human /></section>
        <section className="inspector-section"><StoryboardScript script={script} /></section>
      </>}
    </div>
    <footer className="inspector-footer">
      {feedback && <div className="edit-feedback" role="status">{feedback}</div>}
      {card.needsHuman && <div className="fallback-note"><strong>这是降级保底镜头</strong><span>补全后需单独标记为已处理；保存镜头不等于处理完成。</span></div>}
      <div className="inspector-actions"><button className="btn btn-quiet" type="button" disabled={!canDelete || readOnly || busy}
        title={unavailable(canDelete)} onClick={onDelete}>删除镜头</button><div className="spacer" />
        {card.needsHuman && <button className="btn btn-human" type="button" disabled={!canMark || readOnly || busy}
          title={unavailable(canMark)} onClick={onMark}>标记为已处理</button>}
        <button className="btn" type="button" disabled={!dirty || busy} onClick={onDiscard}>放弃修改</button>
        <button className="btn btn-primary" type="button" disabled={disabled || !dirty} title={unavailable(canEdit)} onClick={onSave}>保存镜头</button></div>
    </footer>
  </aside>;
}
