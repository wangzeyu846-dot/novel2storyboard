import type { ApiResult, JobStreamMessage, M1API } from "../shared/contracts";

type ResultMethod = {
  [K in keyof M1API]: Awaited<ReturnType<M1API[K]>> extends ApiResult<infer _Data> ? K : never
}[keyof M1API];

// 任务 7 起开发模式也走真实 window.jingshu；假数据只保留给冒烟测试和设计截图。
// 开关由测试在自建的 Vite 开发服务器上用 define 显式打开；普通开发运行没有这个定义，
// 正式构建中 DEV 为 false，假数据分支会被整体摇掉，不会进入安装包。
const useFixtures = import.meta.env.DEV && Boolean(import.meta.env.VITE_JINGSHU_FIXTURES);

export function hasM1Method(method: keyof M1API): boolean {
  return useFixtures || typeof window.jingshu?.[method] === "function";
}

async function invoke<K extends ResultMethod>(method: K, ...args: Parameters<M1API[K]>):
  Promise<Awaited<ReturnType<M1API[K]>>> {
  if (useFixtures) {
    const { fixtureM1 } = await import("./dev-fixtures/index");
    const call = fixtureM1[method] as (...input: Parameters<M1API[K]>) => ReturnType<M1API[K]>;
    return await call.apply(fixtureM1, args);
  }
  const real = window.jingshu?.[method];
  if (typeof real === "function") {
    const call = real as (...input: Parameters<M1API[K]>) => ReturnType<M1API[K]>;
    return await call.apply(window.jingshu, args);
  }
  return { ok: false, issues: [{ code: "m1_unavailable", where: method,
    message: "作品功能尚未接入当前应用，请等待后续版本。" }] } as Awaited<ReturnType<M1API[K]>>;
}

function watchJob(jobId: string, afterSeq: number, listener: (message: JobStreamMessage) => void): () => void {
  if (!useFixtures) {
    const real = window.jingshu?.watchJob;
    return typeof real === "function" ? real.call(window.jingshu, jobId, afterSeq, listener) : () => undefined;
  }
  let active = true;
  let unsubscribe: () => void = () => undefined;
  void import("./dev-fixtures/index").then(({ fixtureM1 }) => {
    if (!active) return;
    unsubscribe = fixtureM1.watchJob(jobId, afterSeq, listener);
  });
  return () => { active = false; unsubscribe(); };
}

export const m1: M1API = {
  getProjectDefaults: () => invoke("getProjectDefaults"),
  listProjects: () => invoke("listProjects"),
  selectNovelFile: () => invoke("selectNovelFile"),
  previewNovelFile: file => invoke("previewNovelFile", file),
  previewNovelText: text => invoke("previewNovelText", text),
  createProject: input => invoke("createProject", input),
  getProjectParameters: projectId => invoke("getProjectParameters", projectId),
  updateProjectParameters: (projectId, parameters) => invoke("updateProjectParameters", projectId, parameters),
  removeProjectFromShelf: projectId => invoke("removeProjectFromShelf", projectId),
  getProjectOverview: projectId => invoke("getProjectOverview", projectId),
  getProjectSource: projectId => invoke("getProjectSource", projectId),
  getReview1Snapshot: projectId => invoke("getReview1Snapshot", projectId),
  getEpisodeSnapshot: (projectId, episodeId) => invoke("getEpisodeSnapshot", projectId, episodeId),
  getScriptSnapshot: (projectId, episodeId) => invoke("getScriptSnapshot", projectId, episodeId),
  openExampleProject: () => invoke("openExampleProject"),
  estimateProject: (projectId, request) => invoke("estimateProject", projectId, request),
  startProjectJob: input => invoke("startProjectJob", input),
  getJob: jobId => invoke("getJob", jobId),
  watchJob,
  stopJob: jobId => invoke("stopJob", jobId),
  keepArtifact: (projectId, key) => invoke("keepArtifact", projectId, key),
};
