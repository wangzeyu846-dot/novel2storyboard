import { BrowserWindow, session } from "electron";
import { randomUUID } from "node:crypto";
import type { ExportDocument } from "../shared/contracts.js";
import { exportDocument, EXPORT_LIMIT } from "./export-dto.js";
import { exportHtml, printOptions } from "./export-template.js";
import { checkActive, ExportError } from "./export-error.js";

export async function printExportPdf(
  document: ExportDocument, signal: AbortSignal, options: { timeoutMs?: number } = {},
): Promise<Buffer> {
  checkActive(signal);
  const decoded = exportDocument(document);
  const html = exportHtml(decoded);
  if (Buffer.byteLength(html) > EXPORT_LIMIT) throw new ExportError("export_too_large", "导出内容过大，请减少选择的集数后重试。");
  const url = "jingshu-print://document/";
  const isolated = session.fromPartition(`jingshu-print-${randomUUID()}`, { cache: false });
  // 文档只留在本次会话内存里；长中文不能被 data URL 的长度上限截断。
  isolated.protocol.handle("jingshu-print", request => request.url === url && request.method === "GET"
    ? new Response(html, { headers: { "Content-Type": "text/html; charset=utf-8" } })
    : new Response(null, { status: 403 }));
  isolated.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  isolated.setPermissionCheckHandler(() => false);
  isolated.webRequest.onBeforeRequest((details, callback) => callback({ cancel: details.url !== url || details.resourceType !== "mainFrame" }));
  const window = new BrowserWindow({ show: false, width: 794, height: 1123, webPreferences: {
    session: isolated, sandbox: true, contextIsolation: true, nodeIntegration: false, javascript: false,
    webSecurity: true, allowRunningInsecureContent: false, webviewTag: false, navigateOnDragDrop: false,
  } });
  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-navigate", event => event.preventDefault());
  window.webContents.on("will-redirect", event => event.preventDefault());
  let timer: ReturnType<typeof setTimeout> | undefined;
  let abort: () => void = () => {};
  try {
    const stopped = new Promise<never>((_resolve, reject) => {
      const fail = (code: string, message: string) => {
        if (!window.isDestroyed()) window.destroy();
        reject(new ExportError(code, message));
      };
      abort = () => fail("export_cancelled", "PDF 导出已取消，请重新导出后再试。");
      signal.addEventListener("abort", abort, { once: true });
      timer = setTimeout(() => fail("export_pdf_timeout", "PDF 排版超时，请减少选择的集数后重试。"), options.timeoutMs ?? 60000);
      if (signal.aborted) abort();
    });
    const print = async () => {
      await window.loadURL(url);
      checkActive(signal);
      const bytes = await window.webContents.printToPDF(printOptions(decoded));
      checkActive(signal);
      if (bytes.length < 1 || bytes.length > EXPORT_LIMIT) throw new ExportError("export_too_large", "PDF 文件过大，请减少选择的集数后重试。");
      return bytes;
    };
    return await Promise.race([print(), stopped]);
  } catch (error) {
    if (error instanceof ExportError) throw error;
    throw new ExportError("export_pdf_failed", "PDF 排版失败，请减少选择的集数后重试。");
  } finally {
    clearTimeout(timer); signal.removeEventListener("abort", abort);
    // destroy 不走普通窗口 close 的付费任务退出流程；迟到打印结果也不会继续保存。
    if (!window.isDestroyed()) window.destroy();
    isolated.protocol.unhandle("jingshu-print");
    await isolated.closeAllConnections();
  }
}
