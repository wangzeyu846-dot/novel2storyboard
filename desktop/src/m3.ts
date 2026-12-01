import type { ApiResult, EpisodeSnapshot, M3API, ShotEditValues } from "../shared/contracts";

const useFixtures = import.meta.env.DEV && Boolean(import.meta.env.VITE_JINGSHU_FIXTURES);
type FixtureFlags = { __m3Missing?: (keyof M3API)[] };

export function hasM3Method(method: keyof M3API): boolean {
  if (useFixtures) return !(globalThis as FixtureFlags).__m3Missing?.includes(method);
  return typeof window.jingshu?.[method] === "function";
}

function unavailable<T>(method: keyof M3API): ApiResult<T> {
  return { ok: false, issues: [{ code: "m3_unavailable", where: method,
    message: "这项分镜写操作尚未接入当前应用，页面保持只读。" }] };
}

async function invoke(method: keyof M3API, projectId: string, episodeId: string,
  shotId?: string, values?: ShotEditValues): Promise<ApiResult<EpisodeSnapshot>> {
  if (useFixtures) {
    if (!hasM3Method(method)) return unavailable(method);
    const { fixtureM3 } = await import("./dev-fixtures/storyboard-store");
    if (method === "editEpisodeShot") return fixtureM3.editEpisodeShot(projectId, episodeId, shotId ?? "", values as ShotEditValues);
    if (method === "markShotHandled") return fixtureM3.markShotHandled(projectId, episodeId, shotId ?? "");
    if (method === "deleteEpisodeShot") return fixtureM3.deleteEpisodeShot(projectId, episodeId, shotId ?? "");
    return fixtureM3.approveEpisode(projectId, episodeId);
  }
  const api = window.jingshu;
  const real = api?.[method];
  if (!api || typeof real !== "function") return unavailable(method);
  if (method === "editEpisodeShot") return api.editEpisodeShot(projectId, episodeId, shotId ?? "", values as ShotEditValues);
  if (method === "markShotHandled") return api.markShotHandled(projectId, episodeId, shotId ?? "");
  if (method === "deleteEpisodeShot") return api.deleteEpisodeShot(projectId, episodeId, shotId ?? "");
  return api.approveEpisode(projectId, episodeId);
}

export const m3: M3API = {
  editEpisodeShot: (projectId, episodeId, shotId, values) => invoke("editEpisodeShot", projectId, episodeId, shotId, values),
  markShotHandled: (projectId, episodeId, shotId) => invoke("markShotHandled", projectId, episodeId, shotId),
  deleteEpisodeShot: (projectId, episodeId, shotId) => invoke("deleteEpisodeShot", projectId, episodeId, shotId),
  approveEpisode: (projectId, episodeId) => invoke("approveEpisode", projectId, episodeId),
};
