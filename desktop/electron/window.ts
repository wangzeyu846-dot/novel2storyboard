import { BrowserWindow, nativeTheme } from "electron";
import { fileURLToPath } from "node:url";

export async function createWindow(devUrl?: string, onCreated?: (window: BrowserWindow) => void): Promise<BrowserWindow> {
  const window = new BrowserWindow({
    title: "镜书 · 小说分镜工作台",
    width: 1360,
    height: 880,
    minWidth: 1280,
    minHeight: 800,
    titleBarStyle: "hiddenInset",
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#1C1D1F" : "#F3F4F1",
    show: false,
    webPreferences: {
      preload: fileURLToPath(new URL("./preload.cjs", import.meta.url)),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });
  onCreated?.(window);
  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-navigate", (event) => event.preventDefault());
  window.webContents.on("will-redirect", (event) => event.preventDefault());
  window.webContents.session.setPermissionRequestHandler((_contents, _permission, done) => done(false));
  window.webContents.session.setPermissionCheckHandler(() => false);
  window.once("ready-to-show", () => window.show());

  if (devUrl) {
    const url = new URL(devUrl);
    if (url.protocol !== "http:" || url.hostname !== "127.0.0.1" || !url.port) {
      throw new Error("界面开发服务只能使用本机地址");
    }
    await window.loadURL(url.href);
  } else {
    await window.loadFile(fileURLToPath(new URL("../dist/index.html", import.meta.url)));
  }
  return window;
}
