export class ExportError extends Error {
  constructor(readonly code: string, message: string) { super(message); }
}
export function checkActive(signal: AbortSignal): void {
  if (signal.aborted) throw new ExportError("export_cancelled", "导出已取消，请重新打开导出窗口后再试。");
}
