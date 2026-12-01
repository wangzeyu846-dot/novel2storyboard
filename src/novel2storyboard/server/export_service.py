"""免费导出预览；选集、有效确认和实际统计只在 Python 计算。"""

import re

from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.store import PLAN, PLAN_DRAFT, board_key, fingerprint, script_key
from novel2storyboard.server.dto import Issue
from novel2storyboard.server.export_capture import ExportCapture, capture_export
from novel2storyboard.server.export_labels import display_warnings, episode_label, summary_label
from novel2storyboard.server.export_models import (
    ExportEpisodeOption,
    ExportPreview,
    ExportRequest,
    ExportSelection,
    PreparedExport,
)
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.snapshot_overview import build_overview
from novel2storyboard.server.views.episode import EpisodeView, episode_view


def _options(
    capture: ExportCapture, include_unconfirmed: bool
) -> tuple[list[ExportEpisodeOption], dict[str, EpisodeView]]:
    data = capture.data
    store = data.store
    overview = build_overview(
        store,
        data.source,
        data.project,
        data.parameters,
        None,
        busy=False,
        included_episodes=data.included,
    )
    units = {unit.key: unit for unit in overview.units}
    ids = [unit.key[3:] for unit in overview.units if unit.key.startswith("n5/")]
    titles = {}
    formal = set()
    for key in (PLAN_DRAFT, PLAN):
        if store.exists(key):
            plan = store.read(key, EpisodePlan)
            titles.update({e.episode_id: e.title for e in plan.episodes})
            if key == PLAN:
                formal = {e.episode_id for e in plan.episodes}
    current = review1_is_current(store)
    views = {}
    options = []
    for eid in ids:
        reason = None
        if data.included is not None and eid not in data.included:
            reason = "示例未收录这一集的剧本和分镜。"
        elif eid not in formal:
            reason = "这一集不在已确认的分集计划中，请先完成审核点 1。"
        elif not all(store.exists(k) for k in (board_key(eid), script_key(eid))):
            reason = "这一集的剧本或分镜尚未生成。"
        view = episode_view(store, eid, data.source, data.config) if reason is None else None
        if isinstance(view, str):
            reason = "这一集的分镜无法完整读取，请检查作品后再导出。"
            view = None
        warnings = []
        confirmed = False
        needs_human = False
        if view is not None:
            views[eid] = view
            needs_human = any(card.needs_human or card.placeholders for card in view.shots)
            stale = any(units[k].stale_reason for k in (script_key(eid), board_key(eid)))
            review = units.get(f"review2/{eid}")
            confirmed = bool(
                review and review.status == "approved" and current and not stale and not needs_human
            )
            warnings.extend(
                label
                for condition, label in (
                    (not current, "审核点 1 已失效，请重新审核。"),
                    (stale, "本集内容已过期。"),
                    (any(c.needs_human for c in view.shots), "本集含需人工处理的保底镜头。"),
                    (any(c.placeholders for c in view.shots), "本集仍有待补全内容。"),
                )
                if condition
            )
            # 现场提示含作者台词的原文引述，不应被历史诊断的编号替换规则改写。
            warnings.extend(view.warnings)
            warnings.extend(display_warnings(view, view.legacy_warnings))
            if not confirmed and not include_unconfirmed:
                reason = "本集未确认，请先确认本集，或勾选“包含未确认”。"
        options.append(
            ExportEpisodeOption(
                episode_id=eid,
                label=episode_label(eid),
                title=view.title if view else titles.get(eid, ""),
                shot_count=view.shot_count if view else None,
                total_duration_seconds=view.total_sec if view else None,
                summary_label=summary_label(view.shot_count, view.total_sec) if view else None,
                selected=False,
                selectable=reason is None,
                unavailable_reason=reason,
                review_state="confirmed" if confirmed else "unconfirmed" if view else "unavailable",
                status_label="已确认" if confirmed else "未确认" if view else "不可导出",
                needs_human=needs_human,
                warnings=warnings,
            )
        )
    return options, views


def preview_capture(
    capture: ExportCapture, selection: ExportSelection
) -> tuple[ExportPreview, dict[str, EpisodeView]]:
    selection = ExportSelection.model_validate(selection.model_dump())
    options, views = _options(capture, selection.include_unconfirmed)
    selected = selection.episode_ids
    if selected is None:
        selected = [option.episode_id for option in options if option.selectable]
    resolved = selection.model_copy(update={"episode_ids": list(selected)})
    known = {option.episode_id: option for option in options}
    blocked = []
    if not selected:
        message = (
            "尚未选择可导出的分镜，请选择已生成的集。"
            if selection.include_unconfirmed
            else "暂无已确认的分镜，请先确认本集，或勾选‘包含未确认’。"
        )
        blocked.append(Issue(code="export_empty", where="episodeIds", message=message))
    for eid in selected:
        option = known.get(eid)
        if option is None or not option.selectable:
            blocked.append(
                Issue(
                    code="export_episode_unavailable",
                    where="episodeIds",
                    message=f"{episode_label(eid)}：{option.unavailable_reason if option else '这部作品没有这一集。'}",
                )
            )
        else:
            option.selected = True
    chosen = [known[eid] for eid in selected if eid in known and known[eid].selectable]
    warnings = [f"{o.label}：{w}" for o in chosen for w in o.warnings]
    if any(o.review_state == "unconfirmed" for o in chosen):
        warnings.insert(0, "导出内容包含未确认的集，请留意各集审核状态。")
    safe_name = (
        re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|]', "_", capture.data.project.name).strip(" .")[:80]
        or "作品"
    )
    extension = "zip" if selection.format == "json" else selection.format
    suffix = "-含未确认" if any(o.review_state == "unconfirmed" for o in chosen) else ""
    result = ExportPreview(
        revision=fingerprint(
            {"input": capture.input_fingerprint, "selection": resolved.model_dump(mode="json")}
        ),
        project_name=capture.data.project.name,
        is_example=capture.data.project.is_example,
        selection=resolved,
        episodes=options,
        selected_episode_count=len(chosen),
        selected_shot_count=sum(o.shot_count for o in chosen),
        suggested_file_name=f"{safe_name}-分镜{suffix}.{extension}",
        can_export=not blocked,
        warnings=warnings,
        blocked_issues=blocked,
    )
    return result, views


class ExportService:
    def __init__(self, projects: ProjectService):
        self.projects = projects

    def preview(self, project_id: str, selection: ExportSelection) -> ExportPreview:
        from novel2storyboard.server.export_prepare import checked_document

        capture = capture_export(self.projects, project_id)
        preview = preview_capture(capture, selection)[0]
        if preview.can_export:
            # 展示文本会重复带入原文段落，不能仅凭原始 JSON 的体积放行。
            checked_document(capture, preview.selection)
        return preview

    def prepare(self, project_id: str, request: ExportRequest) -> PreparedExport:
        from novel2storyboard.server.export_prepare import prepare_export

        return prepare_export(self.projects, project_id, request)
