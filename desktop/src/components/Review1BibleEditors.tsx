import { useState } from "react";
import type { Basis, CharacterCard, CharacterRole, LocationCard } from "../../shared/read-models";
import { AreaField, EditorActions, parseNames, SelectField, TextField } from "./Review1Fields";
import { basisLabels, roleLabels, type Review1Save } from "./review1-utils";

interface Props {
  disabled: boolean;
  busy: boolean;
  onDirty(editorId: string | null): void;
  onSave: Review1Save;
}

const roleOptions = Object.entries(roleLabels).map(([value, label]) => ({ value, label }));
const basisOptions = Object.entries(basisLabels).map(([value, label]) => ({ value, label }));

export function CharacterEditor({ card, disabled, busy, onDirty, onSave }: Props & { card: CharacterCard }) {
  const editorId = `character:${card.characterId}`;
  const [draft, setDraft] = useState({ ...card });
  const [aliases, setAliases] = useState(card.aliases.join("、"));
  const [dirty, setDirty] = useState(false);
  function update(values: Partial<CharacterCard>) { setDraft(current => ({ ...current, ...values })); setDirty(true); onDirty(editorId); }
  function discard() { setDraft({ ...card }); setAliases(card.aliases.join("、")); setDirty(false); onDirty(null); }
  async function save() {
    const saved = await onSave({ kind: "updateCharacter", characterId: card.characterId,
      values: { name: draft.name, aliases: parseNames(aliases), role: draft.role,
        appearance: draft.appearance, appearanceBasis: draft.appearanceBasis,
        defaultOutfit: draft.defaultOutfit, outfitBasis: draft.outfitBasis,
        personality: draft.personality || null } }, editorId);
    if (saved) { setDirty(false); onDirty(null); }
  }
  return <div className="review-form-grid">
    <TextField label="姓名" field="name" value={draft.name} disabled={disabled} onChange={name => update({ name })} />
    <TextField label="别名（用顿号分隔）" field="aliases" value={aliases} disabled={disabled}
      onChange={value => { setAliases(value); setDirty(true); onDirty(editorId); }} />
    <SelectField label="角色类型" field="role" value={draft.role} disabled={disabled} options={roleOptions}
      onChange={role => update({ role: role as CharacterRole })} />
    <SelectField label="外貌依据" field="appearanceBasis" value={draft.appearanceBasis} disabled={disabled} options={basisOptions}
      onChange={appearanceBasis => update({ appearanceBasis: appearanceBasis as Basis })} />
    <div className="form-span-2"><AreaField label="外貌" field="appearance" value={draft.appearance} disabled={disabled}
      onChange={appearance => update({ appearance })} /></div>
    <SelectField label="默认服饰依据" field="outfitBasis" value={draft.outfitBasis} disabled={disabled} options={basisOptions}
      onChange={outfitBasis => update({ outfitBasis: outfitBasis as Basis })} />
    <div className="form-span-2"><AreaField label="默认服饰" field="defaultOutfit" value={draft.defaultOutfit} disabled={disabled}
      onChange={defaultOutfit => update({ defaultOutfit })} /></div>
    <div className="form-span-2"><AreaField label="性格" field="personality" value={draft.personality ?? ""} disabled={disabled}
      onChange={personality => update({ personality })} /></div>
    <div className="form-span-2"><EditorActions dirty={dirty} disabled={disabled} busy={busy} onSave={() => void save()} onDiscard={discard} /></div>
  </div>;
}

export function LocationEditor({ card, disabled, busy, onDirty, onSave }: Props & { card: LocationCard }) {
  const editorId = `location:${card.locationId}`;
  const [draft, setDraft] = useState({ ...card });
  const [aliases, setAliases] = useState(card.aliases.join("、"));
  const [dirty, setDirty] = useState(false);
  function update(values: Partial<LocationCard>) { setDraft(current => ({ ...current, ...values })); setDirty(true); onDirty(editorId); }
  function discard() { setDraft({ ...card }); setAliases(card.aliases.join("、")); setDirty(false); onDirty(null); }
  async function save() {
    const saved = await onSave({ kind: "updateLocation", locationId: card.locationId,
      values: { name: draft.name, aliases: parseNames(aliases), description: draft.description,
        descriptionBasis: draft.descriptionBasis } }, editorId);
    if (saved) { setDirty(false); onDirty(null); }
  }
  return <div className="review-form-grid">
    <TextField label="场景名称" field="name" value={draft.name} disabled={disabled} onChange={name => update({ name })} />
    <TextField label="别名（用顿号分隔）" field="aliases" value={aliases} disabled={disabled}
      onChange={value => { setAliases(value); setDirty(true); onDirty(editorId); }} />
    <SelectField label="描述依据" field="descriptionBasis" value={draft.descriptionBasis} disabled={disabled} options={basisOptions}
      onChange={descriptionBasis => update({ descriptionBasis: descriptionBasis as Basis })} />
    <div className="form-span-2"><AreaField label="环境描述" field="description" value={draft.description} disabled={disabled}
      onChange={description => update({ description })} /></div>
    <div className="form-span-2"><EditorActions dirty={dirty} disabled={disabled} busy={busy} onSave={() => void save()} onDiscard={discard} /></div>
  </div>;
}
