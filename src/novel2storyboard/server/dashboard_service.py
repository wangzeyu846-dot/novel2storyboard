"""只读看板服务；当前审核状态只在内存计算，正文不进入统计结果。"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from novel2storyboard.observations.legacy import parse_legacy
from novel2storyboard.observations.reader import unique_fields
from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.edits import shot_placeholders
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.gates import reopen_edited_boards, review1_is_current
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.pipeline.staleness import refresh_staleness
from novel2storyboard.pipeline.store import PLAN, PLAN_DRAFT, ArtifactError, Status, UnitState
from novel2storyboard.pipeline.units import Stage2
from novel2storyboard.schema import ShotStatus
from novel2storyboard.server import dashboard_capture as capture
from novel2storyboard.server.dashboard_capture import metric as _metric
from novel2storyboard.server.dashboard_capture import ratio as _ratio
from novel2storyboard.server.dashboard_models import (
    AllReports,
    CapturedProject,
    Metric,
    ProjectReport,
)
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.project_access import EXAMPLE_ID
from novel2storyboard.server.snapshot_overview import plan_episode_ids
from novel2storyboard.server.snapshot_store import ARTIFACT_KEY, SnapshotStore

if TYPE_CHECKING:
    from novel2storyboard.server.projects import ProjectService

ERRORS = (
    ArtifactError,
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    RecursionError,
    ServiceError,
    capture.CaptureError,
)
EPISODE = re.compile(r"n[45]/(E[0-9]{2,})(?:\.pristine)?")


def _snapshot(payload: Mapping[str, bytes]) -> tuple[SnapshotStore, set[str]]:
    """坏单集留在未知集合；内存副本删去坏内容，不回写任何原材料。"""
    clean, bad, states = {}, set(), {}
    raw = json.loads(payload["state.json"], object_pairs_hook=unique_fields)
    if not isinstance(raw, dict):
        raise TypeError
    for key, value in raw.items():
        if not ARTIFACT_KEY.fullmatch(key):
            raise ValueError
        try:
            states[key] = UnitState.model_validate(value).model_dump(mode="json")
        except ValueError:
            if not EPISODE.fullmatch(key):
                raise
            bad.add(key)
    clean["state.json"] = json.dumps(states).encode()
    for name, content in payload.items():
        if name.endswith(".json") and ARTIFACT_KEY.fullmatch(name[:-5]):
            try:
                content.decode("utf-8")
                clean[name] = content
            except UnicodeError:
                bad.add(name[:-5])
    return SnapshotStore.from_bytes(clean), bad


def _approved(
    store: SnapshotStore, eid: str, source: Source, config: PipelineConfig, bad: set[str]
) -> bool | None:
    keys = {f"n4/{eid}", f"n5/{eid}", f"n5/{eid}.pristine"}
    if (keys | {PLAN, PLAN_DRAFT, "review1/bible", "review1/points"}) & bad:
        return None
    # 只让核心刷新接触本集状态，其他坏集不会污染本集的审核判断。
    snapshot = SnapshotStore.from_bytes(
        {
            "state.json": json.dumps(
                {
                    k: s.model_dump(mode="json")
                    for k, s in store.states.items()
                    if not k.startswith(("n4/", "n5/")) or k in keys
                }
            ).encode(),
            **{f"{k}.json": v for k, v in store.original_bytes.items()},
        }
    )
    try:
        if eid not in Stage2.load(snapshot).episode_ids():
            return False
        script = snapshot.read(f"n4/{eid}", Script)
        if script.episode_id != eid:
            return None
        pristine = f"n5/{eid}.pristine"
        if snapshot.exists(pristine):
            if load_episode(snapshot, pristine).episode.episode_id != eid:
                return None
        elif snapshot.state(pristine).written_fingerprint is not None:
            return None
        reopen_edited_boards(snapshot)
        refresh_staleness(snapshot, source, config)
        doc = load_episode(snapshot, f"n5/{eid}")
        return bool(
            review1_is_current(snapshot)
            and snapshot.state(f"n5/{eid}").status == Status.APPROVED
            and not any(snapshot.state(k).stale_reason for k in keys if not k.endswith(".pristine"))
            and not any(
                s.status == ShotStatus.NEEDS_HUMAN or shot_placeholders(s)
                for scene in doc.episode.scenes
                for s in scene.shots
            )
        )
    except ERRORS:
        return None


def current_metrics(
    payload: Mapping[str, bytes],
    *,
    config: PipelineConfig | None = None,
    included: set[str] | None = None,
) -> dict[str, Metric]:
    store, bad = _snapshot(payload)
    source = store.read("source", Source)
    config = config or PipelineConfig.model_validate(
        tomllib.loads(payload["n2s.toml"].decode("utf-8"))
    )
    plans = {}
    for key in (PLAN, PLAN_DRAFT):
        if store.exists(key):
            try:
                plans[key] = plan_episode_ids(store.read(key, EpisodePlan))
            except ERRORS:
                bad.add(key)
    key = PLAN if review1_is_current(store) else PLAN_DRAFT
    plan_unknown = key in bad
    planned = set(plans.get(key, plans.get(PLAN, plans.get(PLAN_DRAFT, []))))
    present = {key for key in store.files if re.fullmatch(r"n5/E[0-9]{2,}", key)}
    recorded = {key for key in store.states if re.fullmatch(r"n5/E[0-9]{2,}", key)}
    candidates = (
        present
        | recorded
        | {f"n5/{eid}" for eid in planned}
        | {key for key in bad if re.fullmatch(r"n5/E[0-9]{2,}", key)}
    )
    if included is not None:
        candidates = {key for key in candidates if key[3:] in included}
    unknown, ungenerated, generated, approvals = set(), 0, 0, []
    shots, needs = 0, 0
    for key in sorted(candidates):
        eid = key[3:]
        if key in bad:
            unknown.add(eid)
            continue
        if not store.exists(key):
            state = store.state(key)
            if state.status not in {Status.PENDING, Status.FAILED} or state.written_fingerprint:
                unknown.add(eid)
            elif eid in planned:
                ungenerated += 1
            continue
        try:
            doc = load_episode(store, key)
            if doc.episode.episode_id != eid:
                raise ValueError
        except ERRORS:
            unknown.add(eid)
            continue
        generated += 1
        current = [shot for scene in doc.episode.scenes for shot in scene.shots]
        shots += len(current)
        needs += sum(s.status == ShotStatus.NEEDS_HUMAN for s in current)
        approvals.append(_approved(store, eid, source, config, bad))
    review_unknown = len(unknown) + approvals.count(None)
    review_known = len(approvals) - approvals.count(None)
    approved = approvals.count(True) if review_known or not review_unknown else None
    approval = _ratio(approved or 0, generated, review_unknown)
    approval = replace(approval, known_count=review_known)
    if approved is None:
        approval = replace(approval, value=None, numerator=None, state="unknown")
    result = {
        "planned_episodes": _metric(
            None if plan_unknown else len(planned), unknown=None if plan_unknown else 0
        ),
        "generated_episodes": _metric(generated, unknown=len(unknown)),
        "ungenerated_episodes": _metric(
            None if plan_unknown else ungenerated,
            unknown=None if plan_unknown else len(unknown),
            known=generated + ungenerated,
        ),
        "unknown_episodes": _metric(len(unknown)),
        "approved_episodes": _metric(approved, unknown=review_unknown, known=review_known),
        "approval_rate": approval,
        "needs_human": _metric(
            needs if shots else None,
            denominator=shots,
            unknown=None if unknown else 0,
            known=shots,
            unit="镜头",
        ),
        "needs_human_rate": _ratio(needs, shots, None if unknown else 0),
    }
    if not shots and not unknown:
        result["needs_human"] = replace(result["needs_human"], state="empty")
    if included is not None:
        result["omitted_episodes"] = replace(
            _metric(len(planned - included)), note="内置示例未收录，不能推断为从未生成。"
        )
    return result


class DashboardService:
    def __init__(self, projects: ProjectService) -> None:
        self.projects = projects

    def project(
        self, project_id: str, *, period: str = "all", now: datetime | None = None
    ) -> ProjectReport:
        from novel2storyboard.server.dashboard_stats import summarize

        at = datetime.now(UTC).isoformat()
        try:
            if project_id == EXAMPLE_ID:
                example = self.projects.example
                if example is None:
                    raise capture.CaptureError("not_found")
                current = current_metrics(
                    example.original_files,
                    config=example.config,
                    included=example.included_episodes,
                )
                captured = CapturedProject(
                    project_id, current=current, captured_at=at, is_example=True
                )
            else:
                data = capture.capture(self.projects, project_id)
                legacy = tuple(
                    parse_legacy(name[6:], content)
                    for name, content in data.payload.items()
                    if name.startswith("calls/")
                )
                current = current_metrics(data.payload)
                captured = CapturedProject(
                    project_id,
                    events=data.observations.events,
                    legacy=legacy,
                    current=current,
                    observation_state=data.observations.state,
                    invalid_records=data.observations.invalid_count,
                    captured_at=at,
                )
        except ERRORS as error:
            captured = CapturedProject(
                project_id,
                state="unavailable",
                reason=capture.reason(error),
                captured_at=at,
                is_example=project_id == EXAMPLE_ID,
            )
        return summarize(captured, period=period, now=now)

    def all(self, *, period: str = "all", now: datetime | None = None) -> AllReports:
        from novel2storyboard.server.dashboard_stats import aggregate, summarize

        now = now or datetime.now(UTC)
        try:
            records = capture.shelf(self.projects)
        except ERRORS as error:
            failed = summarize(
                CapturedProject(
                    "all",
                    state="unavailable",
                    reason=capture.reason(error),
                    captured_at=datetime.now(UTC).isoformat(),
                ),
                period=period,
                now=now,
            )
            return AllReports(
                (),
                replace(
                    failed,
                    trend={},
                    trend_days=(),
                    trend_unknown_projects={},
                    coverage=replace(failed.coverage, project_count=0, unavailable_projects=0),
                ),
            )
        reports = tuple(
            self.project(record.project_id, period=period, now=now) for record in records
        )
        example = (
            self.project(EXAMPLE_ID, period=period, now=now)
            if self.projects.example is not None
            else None
        )
        return AllReports(
            reports,
            replace(aggregate(reports, now=now), captured_at=datetime.now(UTC).isoformat()),
            example,
        )
