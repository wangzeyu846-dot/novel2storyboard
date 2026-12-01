import type { ApiResult, M2API, ProjectOverview, Review1Change, Review1Snapshot } from "../shared/contracts";

const useFixtures = import.meta.env.DEV && Boolean(import.meta.env.VITE_JINGSHU_FIXTURES);

export function hasM2Method(method: keyof M2API): boolean {
  return useFixtures || typeof window.jingshu?.[method] === "function";
}

function unavailable<T>(method: keyof M2API): ApiResult<T> {
  return { ok: false, issues: [{ code: "m2_unavailable", where: method,
    message: "审核点 1 的修改与确认尚未接入当前应用，页面保持只读。" }] };
}

async function editReview1(projectId: string, change: Review1Change): Promise<ApiResult<Review1Snapshot>> {
  if (useFixtures) {
    const { fixtureM2 } = await import("./dev-fixtures/review1-store");
    return fixtureM2.editReview1(projectId, change);
  }
  const real = window.jingshu?.editReview1;
  return typeof real === "function" ? real.call(window.jingshu, projectId, change) : unavailable("editReview1");
}

async function approveReview1(projectId: string): Promise<ApiResult<ProjectOverview>> {
  if (useFixtures) {
    const { fixtureM2 } = await import("./dev-fixtures/review1-store");
    return fixtureM2.approveReview1(projectId);
  }
  const real = window.jingshu?.approveReview1;
  return typeof real === "function" ? real.call(window.jingshu, projectId) : unavailable("approveReview1");
}

export const m2: M2API = { editReview1, approveReview1 };
