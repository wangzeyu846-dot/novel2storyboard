import type { ApiResult, AppearanceResult, DashboardAPI, DashboardResult, ImportPreview, JingshuAPI, JobStreamMessage, SecretProvider, SecretResult, SecretStatus, Theme } from "../shared/contracts.js";
// 沙箱 preload 使用 CommonJS，只暴露白名单能力，不暴露 ipcRenderer。
const { contextBridge, ipcRenderer, webUtils } = require("electron") as typeof import("electron");

async function secretOperation(channel: string, provider: SecretProvider, value?: string): Promise<SecretStatus> {
  const response: SecretResult = await ipcRenderer.invoke(channel, provider, value);
  if (!response.ok) throw new Error(response.message);
  return response.status;
}

async function appearanceOperation(channel: string, theme?: Theme): Promise<Theme> {
  const response: AppearanceResult = await ipcRenderer.invoke(channel, theme);
  if (!response.ok) throw new Error(response.message);
  return response.theme;
}

let subscriptionCounter = 0;
function watchJob(jobId: string, afterSeq: number, listener: (message: JobStreamMessage) => void): () => void {
  if (typeof listener !== "function") throw new Error("请提供进度接收函数。");
  const subscription = `${Date.now()}-${++subscriptionCounter}`;
  const channel = `jingshu:job-stream:${subscription}`;
  let active = true;
  const receive = (_event: Electron.IpcRendererEvent, message: JobStreamMessage) => {
    if (active) listener(message);
  };
  ipcRenderer.on(channel, receive);
  ipcRenderer.send("jingshu:watchJob", subscription, jobId, afterSeq);
  return () => {
    if (!active) return;
    active = false;
    ipcRenderer.removeListener(channel, receive);
    ipcRenderer.send("jingshu:unwatchJob", subscription);
  };
}

async function previewNovelFile(file: File): Promise<ApiResult<ImportPreview>> {
  try {
    // Electron 只从系统提供的 File 取路径；自造 File 没有路径，字符串也不能借用此能力。
    if (!(file instanceof File)) throw new Error();
    const path = webUtils.getPathForFile(file);
    if (!path) throw new Error();
    return await ipcRenderer.invoke("jingshu:previewNovelFile", path, file.size);
  } catch {
    return { ok: false, issues: [{ code: "invalid_file", where: "file", message: "请拖入真实的 UTF-8 文本文件。" }] };
  }
}

function dashboardUnavailable(): DashboardResult<never> {
  return { ok: false, issues: [{
    code: "dashboard_unavailable", where: "dashboard", message: "看板连接暂不可用，请重新打开应用后再试。",
  }] };
}

const api: JingshuAPI & DashboardAPI = {
  getBackendStatus: () => ipcRenderer.invoke("jingshu:backend-status"),
  saveSecret: (provider, value) => secretOperation("jingshu:secret-save", provider, value),
  removeSecret: provider => secretOperation("jingshu:secret-remove", provider),
  getSecretStatus: provider => secretOperation("jingshu:secret-status", provider),
  getAppearance: () => appearanceOperation("jingshu:appearance-get"),
  setAppearance: theme => appearanceOperation("jingshu:appearance-set", theme),
  getProjectDefaults: () => ipcRenderer.invoke("jingshu:getProjectDefaults"),
  listProjects: () => ipcRenderer.invoke("jingshu:listProjects"),
  selectNovelFile: () => ipcRenderer.invoke("jingshu:selectNovelFile"),
  previewNovelFile,
  previewNovelText: text => ipcRenderer.invoke("jingshu:previewNovelText", text),
  createProject: input => ipcRenderer.invoke("jingshu:createProject", input),
  getProjectParameters: id => ipcRenderer.invoke("jingshu:getProjectParameters", id),
  updateProjectParameters: (id, parameters) => ipcRenderer.invoke("jingshu:updateProjectParameters", id, parameters),
  removeProjectFromShelf: id => ipcRenderer.invoke("jingshu:removeProjectFromShelf", id),
  getProjectOverview: id => ipcRenderer.invoke("jingshu:getProjectOverview", id),
  getProjectSource: id => ipcRenderer.invoke("jingshu:getProjectSource", id),
  getReview1Snapshot: id => ipcRenderer.invoke("jingshu:getReview1Snapshot", id),
  editReview1: (...args) => ipcRenderer.invoke("jingshu:editReview1", ...args),
  approveReview1: (...args) => ipcRenderer.invoke("jingshu:approveReview1", ...args),
  getEpisodeSnapshot: (id, episode) => ipcRenderer.invoke("jingshu:getEpisodeSnapshot", id, episode),
  editEpisodeShot: (...args) => ipcRenderer.invoke("jingshu:editEpisodeShot", ...args),
  markShotHandled: (...args) => ipcRenderer.invoke("jingshu:markShotHandled", ...args),
  deleteEpisodeShot: (...args) => ipcRenderer.invoke("jingshu:deleteEpisodeShot", ...args),
  approveEpisode: (...args) => ipcRenderer.invoke("jingshu:approveEpisode", ...args),
  getScriptSnapshot: (id, episode) => ipcRenderer.invoke("jingshu:getScriptSnapshot", id, episode),
  openExampleProject: () => ipcRenderer.invoke("jingshu:openExampleProject"),
  estimateProject: (id, request) => ipcRenderer.invoke("jingshu:estimateProject", id, request),
  startProjectJob: input => ipcRenderer.invoke("jingshu:startProjectJob", input),
  getJob: id => ipcRenderer.invoke("jingshu:getJob", id),
  watchJob,
  stopJob: id => ipcRenderer.invoke("jingshu:stopJob", id),
  keepArtifact: (id, key) => ipcRenderer.invoke("jingshu:keepArtifact", id, key),
  getExportPreview: (...args) => ipcRenderer.invoke("jingshu:getExportPreview", ...args),
  exportProject: (...args) => ipcRenderer.invoke("jingshu:exportProject", ...args),
  revealExport: (...args) => ipcRenderer.invoke("jingshu:revealExport", ...args),
  getEvaluationReport: (...args) => ipcRenderer.invoke("jingshu:getEvaluationReport", ...args),
  getDashboard: (...args) => ipcRenderer.invoke("jingshu:getDashboard", ...args).catch(dashboardUnavailable),
  getEvaluationDashboard: (...args) => ipcRenderer.invoke("jingshu:getEvaluationDashboard", ...args).catch(dashboardUnavailable),
};
contextBridge.exposeInMainWorld("jingshu", api);
