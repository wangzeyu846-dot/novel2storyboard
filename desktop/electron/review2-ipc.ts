import type { BrowserWindow, IpcMain } from "electron";
import { handleOperation, requestData, type BridgeDependencies } from "./bridge-common.js";
import { id } from "./bridge-input.js";
import { review2EpisodeId, review2ShotId, review2Values } from "./review2-input.js";

export function registerReview2IPC(
  ipc: Pick<IpcMain, "handle">, window: () => BrowserWindow | undefined, deps: BridgeDependencies,
): void {
  const episodePath = (project: unknown, episode: unknown): string =>
    `/projects/${id(project, true)}/episodes/${review2EpisodeId(episode)}`;
  const shotPath = (project: unknown, episode: unknown, shot: unknown): string => {
    const eid = review2EpisodeId(episode);
    return `${episodePath(project, eid)}/shots/${review2ShotId(shot, eid)}`;
  };
  handleOperation(ipc, window, "editEpisodeShot", 4, (project, episode, shot, values) =>
    requestData(deps, "editEpisodeShot", "POST", `${shotPath(project, episode, shot)}/edit`, review2Values(values)));
  for (const [operation, suffix] of [["markShotHandled", "handled"], ["deleteEpisodeShot", "delete"]] as const) {
    handleOperation(ipc, window, operation, 3, (project, episode, shot) =>
      requestData(deps, operation, "POST", `${shotPath(project, episode, shot)}/${suffix}`));
  }
  handleOperation(ipc, window, "approveEpisode", 2, (project, episode) =>
    requestData(deps, "approveEpisode", "POST", `${episodePath(project, episode)}/approve`));
}
