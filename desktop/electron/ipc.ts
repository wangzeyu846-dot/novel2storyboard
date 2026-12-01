import type { BrowserWindow, IpcMain, IpcMainInvokeEvent } from "electron";
import type { BackendStatus } from "../shared/contracts.js";

export function assertTrustedSender(event: Pick<IpcMainInvokeEvent, "sender" | "senderFrame">, current: BrowserWindow | undefined): void {
  // 只接受当前窗口的主框架，拒绝子框架和其他窗口借用该能力。
  if (!current || current.isDestroyed() || event.sender !== current.webContents
    || !event.senderFrame || event.senderFrame.detached || event.senderFrame !== current.webContents.mainFrame
    || event.senderFrame.url !== current.webContents.getURL()) {
    throw new Error("请求来源无效。");
  }
}

export function registerBackendIPC(
  ipcMain: Pick<IpcMain, "handle">,
  window: () => BrowserWindow | undefined,
  getStatus: () => BackendStatus,
): void {
  ipcMain.handle("jingshu:backend-status", (event) => {
    try { assertTrustedSender(event, window()); } catch {
      throw new Error("无法读取本地服务状态：请求来源无效");
    }
    return getStatus();
  });
}
