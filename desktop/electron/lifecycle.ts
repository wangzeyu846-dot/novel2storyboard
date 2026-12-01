import { BrowserWindow, dialog, type App, type MessageBoxOptions } from "electron";
import { createQuitCoordinator, type QuitActivity, type QuitChoice, type QuitPhase } from "./quit-coordinator.js";

export type { QuitActivity } from "./quit-coordinator.js";

async function ask(phase: QuitPhase, signal: AbortSignal): Promise<QuitChoice> {
  const waiting = phase === "waiting";
  const choices: QuitChoice[] = waiting ? ["continue", "force"] : ["continue", "stop", "force"];
  const options: MessageBoxOptions = {
    type: "warning",
    title: "退出镜书",
    message: waiting ? "任务仍在运行，是否继续等待？" : "有生成任务正在启动或运行，如何退出？",
    detail: (waiting ? "已等待 60 秒。可以继续等当前产物完成并保存。"
      : "选择“停止后退出”，将在当前产物完成并保存后退出。")
      + "强制退出时，当前请求可能已收费，正在生成的产物可能尚未保存。",
    buttons: waiting ? ["继续等待", "强制退出"] : ["继续运行", "停止后退出", "强制退出"],
    defaultId: 0, cancelId: 0, noLink: true, signal,
  };
  const parent = BrowserWindow.getFocusedWindow() ?? BrowserWindow.getAllWindows()[0];
  const result = parent ? await dialog.showMessageBox(parent, options) : await dialog.showMessageBox(options);
  return choices[result.response] ?? "continue";
}

export function registerLifecycle(
  app: App, cleanup: () => Promise<void>, onFailure: () => void, activity: () => QuitActivity | undefined,
): void {
  const coordinator = createQuitCoordinator({ cleanup, onFailure, activity, ask, quit: () => app.quit() });
  const guard = (event: { preventDefault(): void }) => {
    if (coordinator.intercept()) event.preventDefault();
  };
  // 红色按钮和 Cmd+W 会先触发 close，需要在唯一窗口销毁前保留它。
  app.on("browser-window-created", (_event, window) => window.on("close", guard));
  app.on("before-quit", guard);
  app.on("window-all-closed", () => app.quit());
  process.on("SIGINT", coordinator.interrupt);
  process.on("SIGTERM", coordinator.interrupt);
}
