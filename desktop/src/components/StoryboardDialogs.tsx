import { useEffect, useRef, useState } from "react";
import type { CostQuote } from "../../shared/contracts";
import type { ShotCard } from "../../shared/read-models";
import { money } from "../format";
import { shotLabel, shotSizeLabels, movementLabels } from "./storyboard-utils";

function useDialogFocus(onClose: () => void, busy: boolean) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    ref.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape" && !busy) onClose(); };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [onClose, busy]);
  return ref;
}

export function DeleteShotDialog({ card, busy, onCancel, onConfirm }: {
  card: ShotCard; busy: boolean; onCancel(): void; onConfirm(): void;
}) {
  const ref = useDialogFocus(onCancel, busy);
  return <div className="story-modal-layer"><section className="story-dialog" role="alertdialog" aria-modal="true"
    aria-labelledby="delete-shot-title" aria-describedby="delete-shot-description" ref={ref}>
    <span className="dialog-kicker human-text">删除后由后端整理编号与场次</span>
    <h2 id="delete-shot-title">删除{shotLabel(card)}？</h2>
    <p id="delete-shot-description">将删除镜头“{card.shot.summary}”。该操作会写入当前作品；重新生成可能重新出现被删的内容，但不保证和原镜头相同。</p>
    <div className="dialog-shot"><strong>当前镜头</strong><span>{shotSizeLabels[card.shot.shotSize]} · {movementLabels[card.shot.cameraMovement]} · {card.shot.durationSec} 秒</span>
      <p>{card.shot.keyframe}</p></div>
    <div className="dialog-actions"><button className="btn" type="button" disabled={busy} onClick={onCancel}>取消</button>
      <button className="btn btn-human" type="button" disabled={busy} onClick={onConfirm}>{busy ? "正在删除…" : "确认删除镜头"}</button></div>
  </section></div>;
}

export function RegenerateDialog({ quote, busy, onClose, onStart }: {
  quote: CostQuote; busy: boolean; onClose(): void; onStart(force: boolean): void;
}) {
  const [overwrite, setOverwrite] = useState(false);
  const ref = useDialogFocus(onClose, busy);
  useEffect(() => setOverwrite(false), [quote.quoteId]);
  return <div className="story-modal-layer"><section className="story-dialog storyboard-quote" ref={ref}
    role={overwrite ? "alertdialog" : "dialog"} aria-modal="true" aria-labelledby="regenerate-title">
    <span className={`dialog-kicker${overwrite ? " human-text" : ""}`}>重新生成 · 第 {overwrite ? 2 : 1} 步，共 {quote.humanChanges.length ? 2 : 1} 步</span>
    <h2 id="regenerate-title">{overwrite ? "确认覆盖这些人工修改？" : "重新生成分镜"}</h2>
    {!overwrite ? <>
      <p>报价由后端返回。只有确认后才会启动任务；本页不会计算或修改费用。</p>
      <div className="quote-values"><div><small>预计调用</small><strong>{quote.calls} 次</strong></div><div><small>最多调用</small><strong>{quote.maxCalls} 次</strong></div>
        <div><small>预计费用</small><strong>{money(quote.expectedCostYuan)}</strong></div><div><small>最多费用</small><strong>{money(quote.maxCostYuan)}</strong></div></div>
      <ul className="quote-lines">{quote.lines.map(line => <li key={line.node}><strong>{line.label}</strong><span>{line.model} · {line.calls} 次</span></li>)}</ul>
      <p className="quote-scope">{quote.detail}</p>
      {quote.blockedIssues.length > 0 && <ul className="dialog-problems">{quote.blockedIssues.map(issue => <li key={issue.message}>{issue.message}</li>)}</ul>}
      <div className="dialog-actions"><button className="btn" type="button" disabled={busy} onClick={onClose}>取消</button>
        <button className="btn btn-primary" type="button"
          disabled={busy || (!quote.canStart && quote.humanChanges.length === 0)}
          onClick={() => quote.humanChanges.length ? setOverwrite(true) : onStart(false)}>
          {quote.humanChanges.length ? "下一步：核对覆盖内容" : "确认报价并重新生成"}</button></div>
    </> : <>
      <p>以下清单逐项来自后端返回，只精确到镜头。重新生成可能重新出现被删的内容，但不保证和原镜头相同。</p>
      <ul className="overwrite-list">{quote.humanChanges.map((change, index) => <li key={`${index}-${change}`}>{change}</li>)}</ul>
      <p className="overwrite-warning">未保存草稿不属于后端覆盖清单；进入重新生成前必须先保存或放弃。</p>
      {!quote.canStart && quote.blockedIssues.length > 0 && <ul className="dialog-problems" aria-label="暂时不能重新生成的原因">
        {quote.blockedIssues.map(issue => <li key={issue.message}>{issue.message}</li>)}</ul>}
      <div className="dialog-actions"><button className="btn" type="button" disabled={busy} onClick={() => setOverwrite(false)}>返回报价</button>
        <button className="btn btn-human" type="button" disabled={busy || !quote.canStart} onClick={() => onStart(true)}>
          {busy ? "正在启动…" : "确认覆盖并重新生成"}</button></div>
    </>}
  </section></div>;
}
