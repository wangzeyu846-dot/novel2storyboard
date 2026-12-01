import type { BrowserWindow, IpcMain } from "electron";
import { readFile, writeFile, rename, rm } from "node:fs/promises";
import type { AppearanceResult, Theme } from "../shared/contracts.js";
import { assertTrustedSender } from "./ipc.js";

export function registerAppearanceIPC(
  ipcMain: Pick<IpcMain, "handle">, window: () => BrowserWindow | undefined, file: string,
): void {
  let pending: Promise<unknown> = Promise.resolve();
  for (const action of ["get", "set"] as const) {
    ipcMain.handle(`jingshu:appearance-${action}`, (event, value: unknown): Promise<AppearanceResult> => {
      try { assertTrustedSender(event, window()); } catch {
        return Promise.resolve({ ok: false, message: "外观设置请求来源无效。" });
      }
      if (action === "set" && value !== "system" && value !== "dark" && value !== "light") {
        return Promise.resolve({ ok: false, message: "请选择跟随系统、浅色或深色外观。" });
      }
      const operation = pending.then(async (): Promise<AppearanceResult> => {
        try {
          if (action === "get") {
            let saved: { theme?: unknown };
            try { saved = JSON.parse(await readFile(file, "utf8")); }
            catch (error) {
              if ((error as NodeJS.ErrnoException).code === "ENOENT") return { ok: true, theme: "system" };
              throw error;
            }
            return { ok: true, theme: saved?.theme === "light" || saved?.theme === "dark" ? saved.theme : "system" };
          }
          // 外观与开发端口无关；原子替换避免退出时留下半份偏好文件。
          const temporary = `${file}.tmp`;
          try {
            await writeFile(temporary, JSON.stringify({ theme: value }), { mode: 0o600 });
            await rename(temporary, file);
          } finally { await rm(temporary, { force: true }); }
          return { ok: true, theme: value as Theme };
        } catch { return { ok: false, message: "无法读写外观偏好，请稍后重试。" }; }
      });
      pending = operation;
      return operation;
    });
  }
}
