import Icon from "../components/Icon";

const gates = [
  { index: "01", title: "导入与理解", text: "章节理解、设定库、分集计划" },
  { index: "审核点 1", title: "确认改编方案", text: "停下来，等你检查人物、场景与分集", human: true },
  { index: "02", title: "剧本与分镜", text: "逐集生成剧本与结构化镜头" },
  { index: "审核点 2", title: "逐集确认分镜", text: "停下来，等你处理提示并确认每一集", human: true },
];

export default function HomePage({ importAvailable, exampleName, exampleBusy, exampleError, onImport, onOpenExample }: {
  /** M1 未接通（如旧安装包）时两个入口保持禁用并标明下一版开放。 */
  importAvailable: boolean;
  /** 书架里没有内置示例时为 null，示例入口保持禁用。 */
  exampleName: string | null;
  exampleBusy: boolean;
  exampleError: string;
  onImport(): void;
  onOpenExample(): void;
}) {
  const exampleAvailable = exampleName !== null;
  return <div className="empty-wrap">
    <section className="empty-title" aria-labelledby="shelf-empty-title">
      <h2 id="shelf-empty-title">从一部小说开始。</h2>
      <p>镜书把长篇故事拆成可以检查、修改和追溯的结构化分镜。你不需要先会写提示词，也不用在生成前决定每一个镜头。</p>
    </section>
    <section className="empty-actions" aria-label="开始使用">
      <button className="empty-action" type="button" disabled={!importAvailable} aria-label="导入小说"
        aria-describedby={importAvailable ? undefined : "shelf-next-version"} onClick={onImport}>
        <span className="action-index num">01 / 自己的故事</span>
        <h3>导入小说</h3>
        <p>支持 UTF-8 编码的 .txt 文件。先检查章节切分与改编参数，确认报价后才开始调用模型。</p>
        <span className="action-link">选择小说并检查切章
          {!importAvailable && <span className="next-version" id="shelf-next-version">下一版开放</span>}<Icon name="arrow" />
        </span>
      </button>
      <button className="empty-action" type="button" disabled={!exampleAvailable || exampleBusy}
        aria-describedby={exampleAvailable ? undefined : "sample-next-version"} onClick={onOpenExample}>
        <span className="action-index num">02 / 先看看镜书</span>
        <h3>打开示例作品</h3>
        <p>浏览一部原创网文的改编方案与分镜。示例只读，不需要模型密钥，也不会调用模型或产生费用。</p>
        <span className="action-link">{exampleBusy ? "正在打开…" : "进入示例作品"}
          {!exampleAvailable && <span className="next-version" id="sample-next-version">下一版开放</span>}<Icon name="arrow" />
        </span>
      </button>
      {exampleError && <p className="form-error" role="alert">{exampleError}</p>}
    </section>
    <section className="review-explainer" aria-labelledby="review-explainer-title">
      <strong id="review-explainer-title">自动生成，但不会替你做完所有决定</strong>
      <div className="gate-track">
        {gates.map(gate => <div className={`gate-step${gate.human ? " human" : ""}`} key={gate.index}>
          <b className={gate.human ? undefined : "num"}>{gate.index}</b>
          <strong>{gate.title}</strong><p>{gate.text}</p>
        </div>)}
      </div>
      <p className="empty-foot"><Icon name="clock" />两个审核点都会暂停流水线；确认后才继续，不会在后台悄悄越过。</p>
    </section>
  </div>;
}
