import type { ShotCard } from "../../shared/read-models";
import Icon from "./Icon";
import { beatLabels, dialogueLabels, movementLabels, shotLabel, shotSizeLabels } from "./storyboard-utils";

export default function StoryboardShotCard({ card, selected, onSelect }: {
  card: ShotCard;
  selected: boolean;
  onSelect(): void;
}) {
  const { shot } = card;
  const firstDialogue = shot.dialogues[0];
  return <button className={`story-shot${selected ? " selected" : ""}${card.needsHuman ? " needs-human" : ""}`}
    type="button" aria-pressed={selected} onClick={onSelect} data-shot-order={shot.order}>
    <span className="shot-visual" aria-hidden="true"><Icon name="film" /><span>关键帧占位</span>
      <b className="shot-order num">{shotLabel(card)}</b></span>
    <span className="shot-copy">
      <span className="shot-meta"><span>{shotSizeLabels[shot.shotSize]} · {movementLabels[shot.cameraMovement]}</span><b className="num">{shot.durationSec} 秒</b></span>
      <span className="shot-title">{shot.summary}</span>
      {firstDialogue && <span className="shot-dialogue">{dialogueLabels[firstDialogue.type]}：{firstDialogue.text}</span>}
      <span className="shot-sub"><span>{beatLabels[shot.beat]}</span><span>{shot.characters.length ? `${shot.characters.length} 位出镜角色` : "无角色"}</span></span>
      <span className="shot-flags">{card.needsHuman && <span className="badge human">需人工处理</span>}
        {card.edited && <span className="badge human">你改过</span>}</span>
    </span>
  </button>;
}
