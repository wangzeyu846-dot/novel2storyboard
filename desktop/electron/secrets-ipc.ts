import type { BrowserWindow, IpcMain, IpcMainInvokeEvent } from "electron";
import type { SecretResult, SecretStatus } from "../shared/contracts.js";
import type { SecretStore } from "./secrets.js";
import { assertTrustedSender } from "./ipc.js";

const safeMessages = new Set([
  "不支持的模型服务商。",
  "请输入有效的密钥文本。",
  "请输入 5～4096 个字符的有效密钥，且不能含空字符。",
  "系统加密能力不可用，请解锁系统钥匙串后重试。",
  "密钥加密失败，原有设置未更改，请重试。",
  "密钥保存失败，原有设置未更改，请重试。",
  "密钥移除失败，请重试。",
  "已保存的密钥无法读取，请在设置中重新设置。",
]);

type PageSecrets = Pick<SecretStore, "saveSecret" | "removeSecret" | "getSecretStatus">;

export function registerSecretsIPC(
  ipcMain: Pick<IpcMain, "handle">,
  window: () => BrowserWindow | undefined,
  store: PageSecrets,
  changed?: () => void,
): void {
  async function handle(
    event: IpcMainInvokeEvent,
    provider: unknown,
    operation: () => Promise<SecretStatus>,
    onSuccess?: () => void,
  ): Promise<SecretResult> {
    try { assertTrustedSender(event, window()); } catch {
      return { ok: false, message: "密钥操作被拒绝：请求来源无效。" };
    }
    if (provider !== "deepseek" && provider !== "qwen") {
      return { ok: false, message: "不支持的模型服务商。" };
    }
    try {
      const status = await operation();
      onSuccess?.();
      // 显式挑选字段，未来存储层扩展内容也不会直接穿过页面边界。
      return { ok: true, status: { configured: status.configured, lastFour: status.lastFour } };
    } catch (error) {
      const message = error instanceof Error && safeMessages.has(error.message)
        ? error.message : "密钥操作失败，请稍后重试。";
      return { ok: false, message };
    }
  }

  ipcMain.handle("jingshu:secret-save", (event, provider: unknown, value: unknown) => handle(event, provider, () => {
    if (typeof value !== "string") return Promise.reject(new Error("请输入有效的密钥文本。"));
    return store.saveSecret(provider, value);
  }, changed));
  ipcMain.handle("jingshu:secret-remove", (event, provider: unknown) => handle(event, provider, () => store.removeSecret(provider), changed));
  ipcMain.handle("jingshu:secret-status", (event, provider: unknown) => handle(event, provider, () => store.getSecretStatus(provider)));
}
