import { useEffect, useState } from "react";
import type { BibleCardView } from "../../shared/read-models";
import { CharacterEditor, LocationEditor } from "./Review1BibleEditors";
import { focusReviewTarget, roleLabels, type Review1Locate, type Review1Save } from "./review1-utils";

function Unsupported({ view, field }: { view: BibleCardView; field: string }) {
  const sentences = view.unsupported[field] ?? [];
  if (!sentences.length) return null;
  return <div className="unsupported"><strong>找不到出处的句子</strong>{sentences.map(sentence => <mark key={sentence}>{sentence}</mark>)}</div>;
}
function Excerpts({ excerpts }: { excerpts: string[] }) {
  return <details className="excerpts"><summary>查看原文摘录</summary>
    {excerpts.length ? excerpts.map(text => <p key={text}>{text}</p>) : <p>章节理解没有提供这个名字的原文摘录。</p>}</details>;
}
function cardId(view: BibleCardView): string { return "appearance" in view.card ? view.card.characterId : view.card.locationId; }

export default function Review1Bible({ characters, locations, disabled, busy, locate, guard, onDirty, onSave }: {
  characters: BibleCardView[]; locations: BibleCardView[];
  disabled: boolean; busy: boolean; locate: Review1Locate;
  guard(): boolean; onDirty(editorId: string | null): void; onSave: Review1Save;
}) {
  const items = [...characters.map(view => ({ key: `character-${cardId(view)}`, view, kind: "角色卡" })),
    ...locations.map(view => ({ key: `location-${cardId(view)}`, view, kind: "场景卡" }))];
  const [selectedKey, setSelectedKey] = useState(items[0]?.key ?? "");
  const selected = items.find(item => item.key === selectedKey) ?? items[0];
  const target = locate?.target;
  useEffect(() => {
    if (!target || (target.section !== "characters" && target.section !== "locations")) return;
    const id = target.section === "characters" ? target.characterId : target.locationId;
    if (id) setSelectedKey(`${target.section === "characters" ? "character" : "location"}-${id}`);
  }, [locate?.nonce]);
  useEffect(() => {
    if (!target || (target.section !== "characters" && target.section !== "locations")) return;
    const frame = requestAnimationFrame(() => focusReviewTarget(target));
    return () => cancelAnimationFrame(frame);
  }, [selectedKey, locate?.nonce]);
  if (!selected) return <p className="quiet">没有可显示的角色或场景卡。</p>;
  const card = selected.view.card;
  const character = "appearance" in card ? card : null;
  const location = "description" in card ? card : null;
  const section = character ? "characters" : "locations";
  return <div className="bible-review">
    <div className="asset-list" aria-label="角色与场景卡" data-review-list="characters">
      {items.map(item => {
        const unsupported = Object.values(item.view.unsupported).flat().length;
        return <button type="button" key={item.key} className="asset-choice" aria-pressed={item.key === selected.key}
          onClick={() => { if (guard()) setSelectedKey(item.key); }}><strong>{item.view.card.name}</strong>
          <small>{item.kind}{unsupported ? ` · ${unsupported} 句无出处` : " · 已关联原文"}</small></button>;
      })}
    </div>
    <article className="panel asset-detail" data-review-section={section}
      data-character-id={character?.characterId} data-location-id={location?.locationId}>
      <div className="asset-title"><div><h2>{card.name}</h2>
        <p>{selected.kind}{character ? ` · ${roleLabels[character.role]}` : ""}</p></div><span className="badge">{selected.kind}</span></div>
      <div className="editor-body" key={`${selected.key}:${JSON.stringify(card)}`}>
        {character ? <CharacterEditor card={character} disabled={disabled} busy={busy} onDirty={onDirty} onSave={onSave} />
          : location && <LocationEditor card={location} disabled={disabled} busy={busy} onDirty={onDirty} onSave={onSave} />}
      </div>
      <Unsupported view={selected.view} field={character ? "appearance" : "description"} />
      {character && <Unsupported view={selected.view} field="defaultOutfit" />}
      <Excerpts excerpts={selected.view.excerpts} />
    </article>
  </div>;
}
