import { app, dialog, ipcMain, Menu, safeStorage, shell, type BrowserWindow } from "electron";
import { join, resolve } from "node:path";
import { createWindow } from "./window.js";
import { backendCommand, createBackend } from "./backend.js";
import { createBackendSession } from "./backend-session.js";
import { createErrorLog } from "./error-log.js";
import { registerBackendIPC } from "./ipc.js";
import { registerDashboardIPC } from "./dashboard-ipc.js";
import { registerLifecycle } from "./lifecycle.js";
import { createSecretStore } from "./secrets.js";
import { registerSecretsIPC } from "./secrets-ipc.js";
import { registerAppearanceIPC } from "./appearance.js";
import { registerProjectIPC } from "./project-ipc.js";
import { registerPipelineIPC } from "./pipeline-ipc.js";
import { registerReview1IPC } from "./review1-ipc.js";
import { registerReview2IPC } from "./review2-ipc.js";
import { registerExportIPC } from "./export-ipc.js";
import { printExportPdf } from "./export-pdf.js";

app.setName("镜书");
let session: ReturnType<typeof createBackendSession> | undefined;
let activity: ReturnType<typeof registerPipelineIPC> | undefined;
let window: BrowserWindow | undefined;
let exportsController: ReturnType<typeof registerExportIPC> | undefined;
const primary = app.requestSingleInstanceLock();
if (!primary) app.quit();
registerLifecycle(app, async () => { await exportsController?.stop(); await session?.stop(); }, () => {
  dialog.showErrorBox("镜书退出失败", "本地服务未能正常停止，请重新打开应用。");
  app.exit(1);
}, () => activity);
app.on("second-instance", () => {
  if (window?.isMinimized()) window.restore();
  window?.focus();
});

function configureMenu(): void {
  Menu.setApplicationMenu(Menu.buildFromTemplate([
  {
    label: "镜书",
    submenu: [
      { label: "隐藏镜书", role: "hide" },
      { label: "隐藏其他应用", role: "hideOthers" },
      { label: "显示全部", role: "unhide" },
      { type: "separator" },
      { label: "退出镜书", accelerator: "Cmd+Q", click: () => app.quit() },
    ],
  },
  {
    label: "窗口",
    submenu: [
      { label: "最小化", role: "minimize", accelerator: "Cmd+M" },
      { label: "关闭窗口", role: "close", accelerator: "Cmd+W" },
    ],
  },
  {
    label: "编辑",
    submenu: [
      { label: "撤销", role: "undo" },
      { label: "重做", role: "redo" },
      { type: "separator" },
      { label: "剪切", role: "cut" },
      { label: "复制", role: "copy" },
      { label: "粘贴", role: "paste" },
      { label: "全选", role: "selectAll" },
    ],
  },
]));
}

// 主入口必须先完成模块加载，才能收到 ready；顶层等待它会让窗口永远不开。
void app.whenReady().then(async () => {
  if (!primary) return;
  configureMenu();
  const secrets = createSecretStore(join(app.getPath("userData"), "secrets"), safeStorage);
  const command = backendCommand(app.isPackaged, app.getAppPath(), process.resourcesPath, process.argv);
  const defaultConfigPath = join(app.isPackaged ? process.resourcesPath : command.cwd, "n2s.example.toml");
  const exampleDir = app.isPackaged ? join(process.resourcesPath, "examples/webnovel")
    : join(app.getAppPath(), "packaging/examples/webnovel");
  const errorLog = createErrorLog(app.getPath("userData"));
  const current = createBackendSession({
    load: () => secrets.loadForBackend(),
    onSecrets: latest => errorLog.setLatest(latest),
    create: snapshot => createBackend({
      command, environment: process.env, credentials: async () => snapshot, errorLog,
      appDataDir: app.getPath("userData"), defaultConfigPath, exampleDir,
      // 两种运行方式均显式指向固定资源，不从外部环境或当前目录猜测报告位置。
      evalReportPath: app.isPackaged ? join(process.resourcesPath, "reports/report.md")
        : join(command.cwd, "docs/eval/report.md"),
    }),
  });
  session = current;
  registerBackendIPC(ipcMain, () => window, current.getStatus);
  // 看板只借用已就绪的本地连接，刷新不会启动服务或触发凭据读取。
  registerDashboardIPC(ipcMain, () => window, { connection: current.getConnection });
  registerSecretsIPC(ipcMain, () => window, secrets, current.credentialsChanged);
  registerAppearanceIPC(ipcMain, () => window, join(app.getPath("userData"), "appearance.json"));
  const bridge = {
    connection: current.getConnection, ready: current.start,
  };
  registerProjectIPC(ipcMain, () => window, {
    ...bridge,
    selectFile: async () => {
      const result = await dialog.showOpenDialog(window!, {
        title: "选择小说文本", properties: ["openFile"], filters: [{ name: "UTF-8 文本", extensions: ["txt"] }],
      });
      return result.canceled ? null : result.filePaths[0] ?? null;
    },
  });
  activity = registerPipelineIPC(ipcMain, () => window, { ...bridge, session: current });
  registerReview1IPC(ipcMain, () => window, bridge);
  registerReview2IPC(ipcMain, () => window, bridge);
  exportsController = registerExportIPC(ipcMain, () => window, {
    ...bridge,
    selectSaveFile: async options => {
      const result = await dialog.showSaveDialog(window!, options);
      return result.canceled ? null : result.filePath ?? null;
    },
    protectedRoots: [app.getPath("userData"), app.getAppPath(), exampleDir,
      ...(app.isPackaged ? [resolve(process.resourcesPath, "../..")] : [])],
    locations: { home: app.getPath("home"), desktop: app.getPath("desktop"), downloads: app.getPath("downloads") },
    reveal: path => shell.showItemInFolder(path), printPdf: printExportPdf,
  });
  // 先保留句柄，启动途中关闭窗口也能取消；异常由状态接口呈现，不自动重启。
  void current.start().catch(() => {});
  window = await createWindow(app.isPackaged ? undefined : process.env.JINGSHU_DEV_URL, created => { window = created; });
}).catch(() => {
  dialog.showErrorBox("镜书无法启动", "界面加载失败，请关闭后重新打开应用。");
  app.quit();
});
