import { useEffect, useState } from "react";
import type { CostQuote } from "../../shared/contracts";
import { issueText, money } from "../format";

export default function QuoteCard({ quote, busy, startLabel, onStart }: {
  quote: CostQuote;
  busy: boolean;
  startLabel: string;
  onStart(force: boolean): void;
}) {
  const [confirmed, setConfirmed] = useState(false);
  useEffect(() => setConfirmed(false), [quote.quoteId]);
  const needsConfirmation = quote.humanChanges.length > 0;
  // 真实报价的说明与阻塞提示可能很长；内容区内部滚动，确认按钮始终可见。
  return <div className="quote-content">
    <div className="quote-scroll">
      <div className="quote-values">
        <div><small>预计花费</small><strong className="num">{money(quote.expectedCostYuan)}</strong></div>
        <div><small>最多花费（含内容修复）</small><strong className="num">{money(quote.maxCostYuan)}</strong></div>
      </div>
      <p className="quote-scope">{quote.detail}</p>
      <p className="quote-calls">预计调用 {quote.calls} 次；含内容修复最多 {quote.maxCalls} 次。单次运行上限 {money(quote.runLimitYuan)}。</p>
      <ul className="quote-lines">
        {quote.lines.map(line => <li key={line.node}>
          <div><strong>{line.label}</strong><small>{line.model} · {line.calls} 次</small></div>
          <span className="num">{money(line.expectedCostYuan)} / {money(line.maxCostYuan)}</span>
        </li>)}
      </ul>
      {quote.humanChanges.length > 0 && <div className="human-changes">
        <strong>本次运行会覆盖这些作者修改</strong>
        <ul>{quote.humanChanges.map(change => <li key={change}>{change}</li>)}</ul>
        <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
          我已检查并确认覆盖清单</label>
      </div>}
      <p className="cost-note">达到上限后不再发起新的调用；最后一次调用可能使实际费用略超上限。</p>
    </div>
    {quote.blockedIssues.length > 0 && <p className="form-error" role="alert">{issueText(quote.blockedIssues)}</p>}
    <button className="btn btn-primary" type="button" disabled={busy || !quote.canStart || (needsConfirmation && !confirmed)}
      onClick={() => onStart(needsConfirmation && confirmed)}>{busy ? "正在处理…" : startLabel}</button>
  </div>;
}
