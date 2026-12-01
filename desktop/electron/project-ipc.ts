import type { BrowserWindow, IpcMain } from "electron";
import { handleOperation, requestData, type BridgeDependencies } from "./bridge-common.js";
import { episodeId, id, object, parameters, text } from "./bridge-input.js";
import { novelText, readNovelFile } from "./novel-file.js";

export function registerProjectIPC(
  ipc: Pick<IpcMain, "handle">, window: () => BrowserWindow | undefined,
  deps: BridgeDependencies & { selectFile: () => Promise<string | null> },
): void {
  const handle = (name: string, count: number, run: (...args: unknown[]) => ReturnType<typeof requestData>) =>
    handleOperation(ipc, window, name, count, run);
  const request = (name: string, method: "GET" | "POST" | "PUT" | "DELETE", path: string, body?: unknown) =>
    requestData(deps, name, method, path, body);
  handle("getProjectDefaults", 0, () => request("getProjectDefaults", "GET", "/projects/defaults"));
  handle("listProjects", 0, () => request("listProjects", "GET", "/projects"));
  handle("selectNovelFile", 0, async () => {
    const path = await deps.selectFile();
    if (path === null) return { ok: true, data: null };
    return request("selectNovelFile", "POST", "/imports/preview", await readNovelFile(path));
  });
  handle("previewNovelFile", 2, async (path, size) =>
    request("previewNovelFile", "POST", "/imports/preview", await readNovelFile(path, size)));
  handle("previewNovelText", 1, value => request("previewNovelText", "POST", "/imports/preview", { text: novelText(value) }));
  handle("createProject", 1, value => {
    const v = object(value, ["name", "previewId", "parameters"]);
    return request("createProject", "POST", "/projects", { name: text(v.name), previewId: id(v.previewId), parameters: parameters(v.parameters) });
  });
  handle("getProjectParameters", 1, value => request("getProjectParameters", "GET", `/projects/${id(value, true)}/parameters`));
  handle("updateProjectParameters", 2, (value, params) => request("updateProjectParameters", "PUT", `/projects/${id(value, true)}/parameters`, parameters(params)));
  handle("removeProjectFromShelf", 1, value => request("removeProjectFromShelf", "DELETE", `/projects/${id(value, true)}`));
  for (const [name, suffix] of [["getProjectOverview", "overview"], ["getProjectSource", "source"], ["getReview1Snapshot", "review1"]]) {
    handle(name, 1, value => request(name, "GET", `/projects/${id(value, true)}/${suffix}`));
  }
  for (const [name, suffix] of [["getEpisodeSnapshot", ""], ["getScriptSnapshot", "/script"]]) {
    handle(name, 2, (value, episode) => request(name, "GET", `/projects/${id(value, true)}/episodes/${episodeId(episode)}${suffix}`));
  }
  handle("openExampleProject", 0, () => request("openExampleProject", "GET", "/examples/webnovel"));
}
