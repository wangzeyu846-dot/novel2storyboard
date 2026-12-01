import type { BrowserWindow, IpcMain } from "electron";
import type { JobSnapshot } from "../shared/contracts.js";
import type { BackendSession } from "./backend-session.js";
import { handleOperation, requestData } from "./bridge-common.js";
import { artifactKey, id, quoteRequest, startInput } from "./bridge-input.js";
import { registerJobSubscriptions, type StreamDependencies } from "./job-subscriptions.js";
import { createJobActivity } from "./job-activity.js";

export function registerPipelineIPC(
  ipc: Pick<IpcMain, "handle" | "on">, window: () => BrowserWindow | undefined,
  deps: StreamDependencies & { session?: BackendSession },
) {
  const activity = createJobActivity(deps);
  const handle = (name: string, count: number, run: (...args: unknown[]) => ReturnType<typeof requestData>) =>
    handleOperation(ipc, window, name, count, run);
  handle("estimateProject", 2, (project, request) => {
    const path = `/projects/${id(project, true)}/estimate`;
    const body = quoteRequest(request);
    const estimate = () => requestData(deps, "estimateProject", "POST", path, body);
    return deps.session ? deps.session.withCredentials("quote", activity.activeBeforeReplacement, estimate) : estimate();
  });
  handle("startProjectJob", 1, value => activity.start(startInput(value)));
  for (const operation of ["getJob", "stopJob"] as const) {
    handle(operation, 1, async job => {
      const jobId = id(job);
      const stop = operation === "stopJob";
      const result = await requestData(deps, operation, stop ? "POST" : "GET", `/jobs/${jobId}${stop ? "/cancel" : ""}`);
      if (result.ok) activity.observe(result.data as JobSnapshot);
      return result;
    });
  }
  handle("keepArtifact", 2, (project, key) =>
    requestData(deps, "keepArtifact", "POST", `/projects/${id(project, true)}/artifacts/keep`, { key: artifactKey(key) }));
  registerJobSubscriptions(ipc, window, deps, activity.observe);
  return activity;
}
