import type { BrowserWindow, IpcMain, SaveDialogOptions } from "electron";
import { basename } from "node:path";
import type { ApiResult, ExportDocument, ExportPreview, ExportRequest, PreparedExport } from "../shared/contracts.js";
import { handleOperation, problem, requestData, type BridgeDependencies } from "./bridge-common.js";
import { id } from "./bridge-input.js";
import { exportRequest, exportSelection } from "./export-input.js";
import { extension, inspectExportTarget, writeExportFile } from "./export-file.js";
import { ExportRegistry, saveLocationLabel } from "./export-registry.js";
import { checkActive, ExportError } from "./export-error.js";

type Dependencies = BridgeDependencies & {
  selectSaveFile: (options: SaveDialogOptions) => Promise<string | null>;
  protectedRoots: string[];
  locations: { home: string; desktop: string; downloads: string };
  reveal: (path: string) => void;
  printPdf: (document: ExportDocument, signal: AbortSignal) => Promise<Buffer>;
};
async function cancellable<T>(promise: Promise<T>, signal: AbortSignal): Promise<T> {
  checkActive(signal);
  let abort: () => void = () => {};
  try {
    return await Promise.race([promise, new Promise<never>((_resolve, reject) => {
      abort = () => reject(new ExportError("export_cancelled", "导出已取消，请重新打开导出窗口后再试。"));
      signal.addEventListener("abort", abort, { once: true });
      if (signal.aborted) abort();
    })]);
  } finally { signal.removeEventListener("abort", abort); }
}
export function registerExportIPC(
  ipc: Pick<IpcMain, "handle">, window: () => BrowserWindow | undefined, deps: Dependencies,
): { stop(): Promise<void> } {
  const registry = new ExportRegistry();
  const watched = new WeakSet<object>();
  const active = new Map<object, { controller: AbortController; promise: Promise<ApiResult<unknown>> }>();
  let stopping = false;
  function owner() {
    const sender = window()!.webContents;
    if (!watched.has(sender)) {
      watched.add(sender);
      sender.once("destroyed", () => { active.get(sender)?.controller.abort(); registry.clear(sender); });
    }
    return sender;
  }
  async function safe(operation: string, run: () => Promise<ApiResult<unknown>>): Promise<ApiResult<unknown>> {
    try { return await run(); }
    catch (error) {
      return error instanceof ExportError ? problem(error.code, operation, error.message)
        : problem("export_failed", operation, "导出操作未完成，请重新选择保存位置后重试。");
    }
  }
  handleOperation(ipc, window, "getExportPreview", 2, (project, selection) =>
    requestData(deps, "getExportPreview", "POST", `/projects/${id(project, true)}/exports/preview`, exportSelection(selection)));
  handleOperation(ipc, window, "getEvaluationReport", 0, () => requestData(deps, "getEvaluationReport", "GET", "/eval/report"));
  handleOperation(ipc, window, "revealExport", 1, value => {
    const exportId = id(value);
    return safe("revealExport", async () => {
      const path = registry.resolve(owner(), exportId);
      try { deps.reveal(path); }
      catch { throw new ExportError("export_reveal_failed", "无法打开访达，请按保存位置自行查找，或重新导出后再试。"); }
      return { ok: true, data: { status: "requested" } };
    });
  });
  async function save(project: string, input: ExportRequest, sender: object, signal: AbortSignal): Promise<ApiResult<unknown>> {
    const { revision, ...selection } = input;
    const response = await cancellable(requestData(deps, "getExportPreview", "POST", `/projects/${project}/exports/preview`, selection), signal);
    checkActive(signal);
    if (!response.ok) return response;
    const preview = response.data as ExportPreview;
    if (preview.revision !== revision) return problem("export_changed", "exportProject", "内容已变化，请刷新导出预览后重试。");
    if (!preview.canExport) return preview.blockedIssues.length ? { ok: false, issues: preview.blockedIssues }
      : problem("export_unavailable", "exportProject", "当前没有可导出的分镜，请重新选择集数。");
    const suffix = extension(input.format);
    if (!preview.suggestedFileName.toLowerCase().endsWith(suffix)) throw new Error();
    const path = await cancellable(deps.selectSaveFile({ title: "导出分镜", buttonLabel: "存储",
      defaultPath: preview.suggestedFileName, filters: [{ name: { xlsx: "Excel 分镜表", pdf: "PDF 分镜脚本", json: "JSON 原样文件包" }[input.format],
        extensions: [suffix.slice(1)] }], properties: ["showOverwriteConfirmation"] }), signal);
    checkActive(signal);
    if (path === null) return { ok: true, data: { status: "cancelled" } };
    const target = inspectExportTarget(path, input.format, deps.protectedRoots);
    const preparedResponse = await cancellable(requestData(deps, "prepareExport", "POST", `/projects/${project}/exports/prepare`, input), signal);
    checkActive(signal);
    if (!preparedResponse.ok) return preparedResponse;
    const prepared = preparedResponse.data as PreparedExport;
    if (prepared.kind !== input.format) throw new Error();
    const bytes = prepared.kind === "pdf" ? await cancellable(deps.printPdf(prepared.document, signal), signal)
      : Buffer.from(prepared.contentBase64, "base64");
    checkActive(signal);
    // 保存前再验证保护根，防止资源路径在等待准备期间变动。
    inspectExportTarget(path, input.format, deps.protectedRoots);
    await cancellable(writeExportFile(target, bytes, signal), signal);
    checkActive(signal);
    const exportId = registry.register(sender, path);
    return { ok: true, data: { status: "saved", fileName: basename(path), format: input.format, exportId,
      saveLocationLabel: saveLocationLabel(path, deps.locations), episodeCount: prepared.episodeCount, warnings: prepared.warnings } };
  }
  handleOperation(ipc, window, "exportProject", 2, (project, value) => {
    const projectId = id(project, true), input = exportRequest(value), sender = owner();
    if (stopping) return Promise.resolve(problem("export_cancelled", "exportProject", "应用正在退出，导出已取消。"));
    if (active.has(sender)) return Promise.resolve(problem("export_busy", "exportProject", "正在导出，请等待本次操作完成。"));
    const controller = new AbortController();
    const promise = safe("exportProject", () => save(projectId, input, sender, controller.signal))
      .finally(() => { active.delete(sender); });
    active.set(sender, { controller, promise });
    return promise;
  });
  return { stop: async () => {
    stopping = true;
    for (const item of active.values()) item.controller.abort();
    await Promise.all([...active.values()].map(item => item.promise));
    registry.clear();
  } };
}
