import type { BrowserWindow, IpcMain } from "electron";
import { handleOperation, requestData, type BridgeDependencies } from "./bridge-common.js";
import { id } from "./bridge-input.js";
import { review1Change } from "./review1-input.js";

export function registerReview1IPC(
  ipc: Pick<IpcMain, "handle">, window: () => BrowserWindow | undefined, deps: BridgeDependencies,
): void {
  handleOperation(ipc, window, "editReview1", 2, (project, change) =>
    requestData(deps, "editReview1", "POST", `/projects/${id(project, true)}/review1/edit`, review1Change(change)));
  handleOperation(ipc, window, "approveReview1", 1, project =>
    requestData(deps, "approveReview1", "POST", `/projects/${id(project, true)}/review1/approve`));
}
