import type { ScriptSnapshot } from "../../shared/contracts";
import type { ShotCard } from "../../shared/read-models";
import { beatLabels, cameraAngleLabels, characterName, dialogueLabels, dialogueSpeakerName,
  movementLabels, placeholderLabel, shotLabel, shotSizeLabels, shotStatusLabels, timeLabels } from "./storyboard-utils";

function MessageList({ title, values, human = false }: { title: string; values: string[]; human?: boolean }) {
  if (!values.length) return null;
  return <div className={`shot-messages${human ? " human" : ""}`}><strong>{title}</strong>
    <ul>{values.map(value => <li key={value}>{value}</li>)}</ul></div>;
}

function TraceView({ card }: { card: ShotCard }) {
  const { trace } = card;
  return <section className="inspector-section"><h3>追溯链</h3>
    {trace.approximate && <p className="trace-note">近似追溯：旧镜头没有剧本行引用，以下按原文段落重叠整理。</p>}
    <div className="trace-flow">
      <div className="trace-node"><h4>当前镜头</h4><p>{card.shot.summary}</p></div>
      {trace.lines.map((line, index) => <div className="trace-node" key={line.lineId}><h4>剧本行 {index + 1}</h4><p>{line.text}</p></div>)}
      {trace.plotPoints.map(point => <div className="trace-node" key={point.plotPointId}><h4>情节点</h4><p>{point.summary}</p></div>)}
      {trace.paragraphs.map(paragraph => <div className="trace-node source" key={`${paragraph.chapter}-${paragraph.index}`}>
        <h4>原文第 {paragraph.chapter} 章 · 第 {paragraph.index} 段</h4><p><mark>{paragraph.text}</mark></p></div>)}
    </div>
  </section>;
}

function ScriptView({ script }: { script: ScriptSnapshot }) {
  const characterNames = script.available ? script.characterNames : {};
  return <details className="script-readonly"><summary>查看本集剧本（只读）</summary>
    {!script.available ? <p>{script.message}</p> : <>
      {script.script.degraded && <p className="script-note">剧本含降级记录，请结合问题说明阅读。</p>}
      {script.script.scenes.map((scene, index) => <section className="script-scene" key={scene.sceneId}>
        <h4>场次 {index + 1} · {timeLabels[scene.timeOfDay]}</h4>
        <p>{scene.summary}</p>{scene.weatherLighting && <small>{scene.weatherLighting}</small>}
        <ul>{scene.lines.map(line => <li key={line.lineId}><b>{line.type === "action" ? "动作"
          : [dialogueSpeakerName(characterNames, line.speakerId), dialogueLabels[line.type]].filter(Boolean).join(" · ")}</b>
          <span>{line.text}</span>{line.emotion && <small>{line.emotion}</small>}</li>)}</ul>
      </section>)}
      <MessageList title="剧本问题" values={script.script.issues} human />
    </>}
  </details>;
}

export default function StoryboardInspector({ card, script, characterNames }: {
  card?: ShotCard;
  script: ScriptSnapshot;
  characterNames: Record<string, string>;
}) {
  if (!card) return <aside className="shot-inspector"><div className="inspector-empty">选择一个镜头查看完整内容与追溯链。</div></aside>;
  const { shot } = card;
  return <aside className="shot-inspector" aria-label="镜头检查器">
    <div className="inspector-head"><div><span className="quiet">只读检查器</span><h2>{shotLabel(card)}</h2></div>
      <span className={`badge${card.needsHuman || card.edited ? " human" : ""}`}>{card.needsHuman ? "需人工处理" : card.edited ? "你改过" : shotStatusLabels[shot.status]}</span></div>
    <div className="inspector-scroll">
      <section className="inspector-section"><dl className="shot-fields">
        <div><dt>景别</dt><dd>{shotSizeLabels[shot.shotSize]}</dd></div><div><dt>机位</dt><dd>{cameraAngleLabels[shot.cameraAngle]}</dd></div>
        <div><dt>运镜</dt><dd>{movementLabels[shot.cameraMovement]}</dd></div><div><dt>时长</dt><dd className="num">{shot.durationSec} 秒</dd></div>
        <div><dt>情节节拍</dt><dd>{beatLabels[shot.beat]}</dd></div><div><dt>状态</dt><dd>{shotStatusLabels[shot.status]}</dd></div>
        <div className="full"><dt>一句话内容</dt><dd className="story-copy">{shot.summary}</dd></div>
        <div className="full"><dt>画面描述</dt><dd className="story-copy">{shot.keyframe}</dd></div>
        <div className="full"><dt>动作</dt><dd className="story-copy">{shot.action}</dd></div>
      </dl></section>
      <section className="inspector-section"><h3>出镜角色</h3>{shot.characters.length === 0 ? <p className="quiet">无角色</p> :
        <ul className="shot-characters">{shot.characters.map(character => <li key={character.characterId}>
          <strong>{characterName(characterNames, character.characterId)}</strong><p>{character.expression} · {character.posePosition}</p></li>)}</ul>}</section>
      <section className="inspector-section"><h3>台词</h3>{shot.dialogues.length === 0 ? <p className="quiet">本镜头无台词</p> :
        <ul className="shot-dialogues">{shot.dialogues.map((dialogue, index) => <li key={`${dialogue.type}-${index}`}>
          <strong>{[dialogueSpeakerName(characterNames, dialogue.speakerId), dialogueLabels[dialogue.type], dialogue.emotion]
            .filter(Boolean).join(" · ")}</strong><p>{dialogue.text}</p></li>)}</ul>}</section>
      <TraceView card={card} />
      <section className="inspector-section"><MessageList title="待补全字段" human
        values={card.placeholders.map(field => placeholderLabel(field))} />
        <MessageList title="镜头提示" values={card.warnings} /><MessageList title="生成时记录的问题" values={card.issues} human /></section>
      <section className="inspector-section"><ScriptView script={script} /></section>
      <section className="inspector-section inspector-actions"><p>编辑、处理与删除均在下一版开放。</p>
        <button className="btn" type="button" disabled>保存镜头 · 下一版开放</button>
        <button className="btn" type="button" disabled>标记为已处理 · 下一版开放</button>
        <button className="btn" type="button" disabled>删除镜头 · 下一版开放</button></section>
    </div>
  </aside>;
}
