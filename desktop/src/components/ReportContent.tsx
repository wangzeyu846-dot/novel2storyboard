import type { ReactNode } from "react";
import type { ReportBlock, ReportInline } from "../../shared/contracts";

function never(value: never): never {
  throw new Error(`不支持的报告内容：${JSON.stringify(value)}`);
}

export function ReportInlines({ content }: { content: ReportInline[] }) {
  return <>{content.map((inline, index) => {
    const key = `${inline.kind}-${index}`;
    switch (inline.kind) {
      case "text": return inline.text;
      case "code": return <code key={key}>{inline.text}</code>;
      case "strong": return <strong key={key}><ReportInlines content={inline.children} /></strong>;
      case "emphasis": return <em key={key}><ReportInlines content={inline.children} /></em>;
      case "strike": return <del key={key}><ReportInlines content={inline.children} /></del>;
      case "break": return <br key={key} />;
      default: return never(inline);
    }
  })}</>;
}

function Heading({ block }: { block: Extract<ReportBlock, { kind: "heading" }> }) {
  const content = <ReportInlines content={block.content} />;
  switch (block.level) {
    case 1: return <h1>{content}</h1>;
    case 2: return <h2>{content}</h2>;
    case 3: return <h3>{content}</h3>;
    case 4: return <h4>{content}</h4>;
    case 5: return <h5>{content}</h5>;
    case 6: return <h6>{content}</h6>;
    default: return never(block.level);
  }
}

export function ReportBlocks({ blocks }: { blocks: ReportBlock[] }) {
  return <>{blocks.map((block, index): ReactNode => {
    const key = `${block.kind}-${index}`;
    switch (block.kind) {
      case "heading": return <div className={`report-heading report-heading-${block.level}`} key={key}><Heading block={block} /></div>;
      case "paragraph": return <p key={key}><ReportInlines content={block.content} /></p>;
      case "list": {
        const items = block.items.map((item, itemIndex) => <li key={itemIndex}><ReportBlocks blocks={item} /></li>);
        return block.ordered ? <ol key={key} start={block.start}>{items}</ol> : <ul key={key}>{items}</ul>;
      }
      case "quote": return <blockquote key={key}><ReportBlocks blocks={block.children} /></blockquote>;
      case "table": return <div className="report-table-scroll" role="region" aria-label="报告表格，可横向滚动" tabIndex={0} key={key}>
        <table className="report-table"><thead><tr>{block.header.map((cell, cellIndex) =>
          <th scope="col" key={cellIndex}><ReportInlines content={cell} /></th>)}</tr></thead>
          <tbody>{block.rows.map((row, rowIndex) => <tr key={rowIndex}>{row.map((cell, cellIndex) =>
            <td key={cellIndex}><ReportInlines content={cell} /></td>)}</tr>)}</tbody></table></div>;
      case "code": return <pre className="report-code" key={key}><code>{block.text}</code></pre>;
      case "rule": return <hr key={key} />;
      default: return never(block);
    }
  })}</>;
}
