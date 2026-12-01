import { useEffect, useRef, useState, type DragEvent } from "react";
import type { AdaptationParameters, ApiResult, CostQuote, ImportPreview, ProjectSummary } from "../../shared/contracts";
import QuoteCard from "../components/QuoteCard";
import { issueText } from "../format";
import { hasM1Method, m1 } from "../m1";
import "../new-project.css";

type Stage = "import" | "configure" | "quote";

export default function NewProjectPage({ onStarted }: { onStarted(project: ProjectSummary): void }) {
  const [stage, setStage] = useState<Stage>("import");
  const [parameters, setParameters] = useState<AdaptationParameters | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [project, setProject] = useState<ProjectSummary | null>(null);
  const [quote, setQuote] = useState<CostQuote | null>(null);
  const [text, setText] = useState("");
  const [name, setName] = useState("");
  const [chapter, setChapter] = useState(1);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");
  const requestId = useRef<string | null>(null);

  useEffect(() => {
    void m1.getProjectDefaults().then(result => {
      if (result.ok) setParameters(result.data);
      else setError(issueText(result.issues));
    });
  }, []);

  function acceptPreview(result: ApiResult<ImportPreview | null>) {
    if (!result.ok) { setError(issueText(result.issues)); return; }
    if (!result.data) return;
    setPreview(result.data);
    setName(result.data.displayName ?? "");
    setChapter(1);
    setProject(null); setQuote(null); setStage("configure"); setError("");
  }
  async function runPreview(work: () => Promise<ApiResult<ImportPreview | null>>) {
    setBusy(true); setError("");
    acceptPreview(await work());
    setBusy(false);
  }
  async function drop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault(); setDragging(false);
    const file = event.dataTransfer.files[0];
    if (file) await runPreview(() => m1.previewNovelFile(file));
  }
  function update<K extends keyof AdaptationParameters>(key: K, value: AdaptationParameters[K]) {
    setParameters(current => current ? { ...current, [key]: value } : current);
  }

  async function prepareQuote() {
    if (!preview || !parameters) return;
    setBusy(true); setError("");
    let current = project;
    if (!current) {
      const created = await m1.createProject({ name, previewId: preview.previewId, parameters });
      if (!created.ok) { setError(issueText(created.issues)); setBusy(false); return; }
      current = created.data; setProject(current);
    } else {
      const updated = await m1.updateProjectParameters(current.projectId, parameters);
      if (!updated.ok) { setError(issueText(updated.issues)); setBusy(false); return; }
    }
    const result = await m1.estimateProject(current.projectId, { action: "run" });
    if (result.ok) {
      setQuote(result.data); setStage("quote");
      requestId.current = crypto.randomUUID();
    } else setError(issueText(result.issues));
    setBusy(false);
  }

  async function start(force: boolean) {
    if (!quote || !requestId.current) return;
    setBusy(true); setError("");
    const result = await m1.startProjectJob({ projectId: quote.projectId, quoteId: quote.quoteId,
      requestId: requestId.current, force });
    if (result.ok && project) onStarted(project);
    else if (!result.ok) setError(issueText(result.issues));
    setBusy(false);
  }

  if (stage === "import") return <div className="page-pad import-page">
    <section className="import-heading"><h2>先放入故事，再确认机器如何理解它。</h2>
      <p>选择或拖入 UTF-8 编码的 .txt 文件，也可以直接粘贴文字。预览不会创建作品或调用模型。</p></section>
    <div className={`drop-zone${dragging ? " dragging" : ""}`}
      onDragOver={event => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={event => void drop(event)}>
      <strong>把小说文件拖到这里</strong><p>文件只用于本次切章预览，不会在页面上暴露本地路径。</p>
      <button className="btn btn-primary" type="button" disabled={busy || !hasM1Method("selectNovelFile")}
        onClick={() => void runPreview(() => m1.selectNovelFile())}>选择 .txt 文件</button>
    </div>
    <section className="paste-panel"><label htmlFor="novel-text">或者粘贴小说文字</label>
      <textarea id="novel-text" className="textarea" value={text} onChange={event => setText(event.target.value)}
        placeholder="第一章 雨夜&#10;沈砚推开门。&#10;&#10;第二章 来信&#10;桌上放着一封信。" />
      <button className="btn" type="button" disabled={busy || !hasM1Method("previewNovelText")}
        onClick={() => void runPreview(() => m1.previewNovelText(text))}>粘贴文字并预览</button>
    </section>
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>;

  const selected = preview?.chapters.find(item => item.chapter === chapter) ?? preview?.chapters[0];
  return <div className="page-pad wizard-page">
    <div className="wizard">
      {["导入小说", "确认切章与改编参数", "确认报价后开始"].map((label, index) => <div
        className={`wizard-step${index < (stage === "quote" ? 2 : 1) ? " done" : index === (stage === "quote" ? 2 : 1) ? " active" : ""}`} key={label}>
        <b>0{index + 1}</b><span>{label}<small>{index === 0 ? preview?.displayName ?? "粘贴文字" : index === 1 ? `${preview?.chapterCount} 章已识别` : "运行至审核点 1"}</small></span>
      </div>)}
    </div>
    <div className="new-grid">
      <section className="panel chapter-panel">
        <div className="file-line"><div><strong>{preview?.displayName ?? "粘贴的小说"}</strong>
          <small>识别为 {preview?.chapterCount} 章 · {preview?.paragraphCount} 段 · {preview?.charCount} 字</small></div>
          <div className="spacer" /><span className="status done">切章预览</span></div>
        <div className="chapter-layout"><div className="chapter-list">
          {preview?.chapters.map(item => <button className="chapter" type="button" aria-pressed={selected?.chapter === item.chapter}
            key={item.chapter} onClick={() => setChapter(item.chapter)}><strong>{item.title}</strong>
            <small>{item.paragraphCount} 段 · {item.charCount} 字</small></button>)}
        </div><article className="chapter-preview"><h2>{selected?.title}</h2>
          <p className="meta">{selected?.paragraphCount} 段 · {selected?.charCount} 字</p>
          <p>本章边界与统计已由预览接口返回。若切分不符合预期，请返回更换文件或调整原文标题。</p>
          <div className="preview-note">此处不在原文里手动改章节；创建作品后可继续查看只读原文。</div>
        </article></div>
      </section>
      <aside className="new-side"><section className="panel params"><div className="panel-head"><h2>改编参数</h2></div>
        {parameters && stage === "quote" ? <p className="params-summary">{name} · {parameters.durationSec[0]}～{parameters.durationSec[1]} 秒 · {parameters.shots[0]}～{parameters.shots[1]} 个镜头 · {parameters.aspectRatio} · 上限 ¥ {parameters.maxCostPerRun.toFixed(2)}</p> : parameters && <div className="form-grid">
          <div className="field full"><label htmlFor="project-name">作品名称</label>
            <input id="project-name" className="input" value={name} onChange={event => setName(event.target.value)} /></div>
          <div className="field"><label htmlFor="duration">单集目标时长</label><select id="duration" className="select" value={parameters.durationSec.join("-")}
            onChange={event => update("durationSec", event.target.value === "90-120" ? [90, 120] : [60, 90])}>
            <option value="60-90">60～90 秒</option><option value="90-120">90～120 秒</option></select></div>
          <div className="field"><label htmlFor="shots">单集镜头数</label><select id="shots" className="select" value={parameters.shots.join("-")}
            onChange={event => update("shots", event.target.value === "25-35" ? [25, 35] : [15, 25])}>
            <option value="15-25">15～25 个</option><option value="25-35">25～35 个</option></select></div>
          <div className="field full"><span className="field-label">画面比例</span><div className="ratio-options">
            {(["9:16", "16:9"] as const).map(ratio => <button type="button" key={ratio} className="ratio-option"
              aria-pressed={parameters.aspectRatio === ratio} onClick={() => update("aspectRatio", ratio)}>{ratio === "9:16" ? "竖屏 9:16" : "横屏 16:9"}</button>)}
          </div></div>
          <div className="field full"><label htmlFor="style-note">风格说明（供后续出图）</label>
            <textarea id="style-note" className="textarea" value={parameters.styleNote} onChange={event => update("styleNote", event.target.value)} /></div>
          <div className="field full"><label htmlFor="run-limit">单次运行费用上限（元）</label>
            <input id="run-limit" className="input num" type="number" step="0.01" value={parameters.maxCostPerRun}
              onChange={event => update("maxCostPerRun", Number(event.target.value))} />
            <small>达到上限后不再发起新的调用；最后一次调用可能使实际费用略超上限。</small></div>
        </div>}
      </section>
      <section className="panel quote">
        {stage === "quote" && quote ? <QuoteCard quote={quote} busy={busy} startLabel="确认报价并开始运行" onStart={force => void start(force)} /> : <>
          <p className="quote-placeholder">报价由后端根据当前原文和参数生成，页面不会自行计算费用。</p>
          <button className="btn btn-primary" type="button" disabled={busy || !parameters || !hasM1Method("estimateProject")}
            onClick={() => void prepareQuote()}>{busy ? "正在获取报价…" : project ? "保存参数并重新报价" : "创建作品并获取报价"}</button>
        </>}
        {stage === "quote" && <button className="btn btn-quiet" type="button" disabled={busy}
          onClick={() => { setStage("configure"); setQuote(null); }}>返回修改参数</button>}
        {error && <p className="form-error" role="alert">{error}</p>}
      </section></aside>
    </div>
  </div>;
}
