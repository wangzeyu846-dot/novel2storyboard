import type { ScriptSnapshot } from "../../shared/contracts";
import type { ShotCard } from "../../shared/read-models";
import { dialogueLabels, dialogueSpeakerName, timeLabels } from "./storyboard-utils";

export function StoryboardTrace({ card, dirty }: { card: ShotCard; dirty: boolean }) {
  const { trace } = card;
  return <section className="inspector-section trace-view"><h3>追溯链</h3>
    {dirty && <p className="trace-note"><strong>追溯链显示上次保存的内容</strong><br />当前草稿不会提前改变追溯；保存后由后端重算。</p>}
    {trace.approximate && <p className="trace-note">近似追溯：旧镜头没有剧本行引用，以下按原文段落重叠整理。</p>}
    <div className="trace-flow">
      <div className="trace-node active"><h4>镜头</h4><p>{card.shot.summary}</p></div>
      {trace.lines.map((line, index) => <div className="trace-node active" key={line.lineId}>
        <h4>剧本行 {index + 1}</h4><p>{line.text}</p></div>)}
      {trace.plotPoints.map(point => <div className="trace-node active" key={point.plotPointId}>
        <h4>情节点</h4><p>{point.summary}</p></div>)}
      {trace.paragraphs.map(paragraph => <div className="trace-node source active" key={`${paragraph.chapter}-${paragraph.index}`}>
        <h4>原文第 {paragraph.chapter} 章 · 第 {paragraph.index} 段</h4><p><mark>{paragraph.text}</mark></p></div>)}
    </div>
  </section>;
}

export function StoryboardScript({ script }: { script: ScriptSnapshot }) {
  const characterNames = script.available ? script.characterNames : {};
  return <details className="script-readonly"><summary>查看本集剧本（只读）</summary>
    {!script.available ? <p>{script.message}</p> : <>
      {script.script.degraded && <p className="script-note">剧本含降级记录，请结合问题说明阅读。</p>}
      {script.script.scenes.map((scene, index) => <section className="script-scene" key={scene.sceneId}>
        <h4>场次 {index + 1} · {timeLabels[scene.timeOfDay]}</h4><p>{scene.summary}</p>
        {scene.weatherLighting && <small>{scene.weatherLighting}</small>}
        <ul>{scene.lines.map(line => <li key={line.lineId}><b>{line.type === "action" ? "动作"
          : [dialogueSpeakerName(characterNames, line.speakerId), dialogueLabels[line.type]].filter(Boolean).join(" · ")}</b>
          <span>{line.text}</span>{line.emotion && <small>{line.emotion}</small>}</li>)}</ul>
      </section>)}
      {script.script.issues.length > 0 && <div className="shot-messages human"><strong>剧本问题</strong>
        <ul>{script.script.issues.map(value => <li key={value}>{value}</li>)}</ul></div>}
    </>}
  </details>;
}
