"""将审核点 1 的固定操作映射到草稿；传入的 store 由上层负责暂存与整组发布。"""

from collections.abc import Callable, Iterable
from typing import assert_never

from pydantic import BaseModel

from novel2storyboard.pipeline.edits import save_draft
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding, PlotPoint
from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
from novel2storyboard.pipeline.nodes.n3_plan import Decision, DecisionKind, EpisodePlan
from novel2storyboard.pipeline.store import BIBLE_DRAFT, PLAN_DRAFT, RunStore, chapter_key
from novel2storyboard.schema.bible import CROWD_CHARACTER_ID
from novel2storyboard.schema.ids import next_seq_id
from novel2storyboard.server.draft_edits import prepare_draft
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.review1_models import (
    DeletePlotPoint,
    Review1Change,
    UpdateCharacter,
    UpdateDecision,
    UpdateEpisode,
    UpdateLocation,
    UpsertPlotPoint,
)


def _unique[T](items: Iterable[T], match: Callable[[T], bool], where: str) -> T:
    found = [item for item in items if match(item)]
    if not found:
        raise ServiceError(409, "review1_target_missing", where, "找不到要修改的项，请刷新后重试。")
    if len(found) > 1:
        raise ServiceError(
            409,
            "review1_target_ambiguous",
            where,
            "存在重复编号，无法确定要修改的项，请刷新并检查草稿。",
        )
    return found[0]


def _points(store: RunStore, source: Source) -> list[tuple[int, PlotPoint]]:
    return [
        (chapter.chapter, point)
        for chapter in source.chapters
        for point in store.read(chapter_key(chapter.chapter), ChapterUnderstanding).plot_points
    ]


def _point_key(store: RunStore, source: Source, change: UpsertPlotPoint | DeletePlotPoint) -> str:
    _unique(source.chapters, lambda chapter: chapter.chapter == change.chapter, "chapter")
    if change.plot_point_id is not None:
        chapter, _ = _unique(
            _points(store, source),
            lambda item: item[1].plot_point_id == change.plot_point_id,
            "plotPointId",
        )
        if chapter != change.chapter:
            raise ServiceError(
                409, "review1_target_missing", "plotPointId", "该情节点不属于此章，请刷新后重试。"
            )
    return chapter_key(change.chapter)


def _replace_fields(item: BaseModel, values: BaseModel) -> None:
    # DTO 默认序列化为 camelCase，核心草稿仍须使用原有字段名。
    for name, value in values.model_dump(by_alias=False).items():
        setattr(item, name, value)


def _used_point_ids(store: RunStore, draft: ChapterUnderstanding) -> list[str]:
    used = [p.plot_point_id for p in draft.plot_points]
    if store.exists(PLAN_DRAFT):
        plan = store.read(PLAN_DRAFT, EpisodePlan)
        # 删除后保留的合并引用必须继续报错，不能被新情节点复用编号后静默接走。
        used.extend(d.plot_point_id for d in plan.decisions)
        used.extend(d.merged_into for d in plan.decisions if d.merged_into is not None)
        used.extend(pid for episode in plan.episodes for pid in episode.plot_point_ids)
    return used


def _upsert_point(store: RunStore, source: Source, change: UpsertPlotPoint) -> None:
    key = _point_key(store, source, change)

    def update(draft: ChapterUnderstanding) -> None:
        if change.plot_point_id is None:
            point = PlotPoint(
                **change.values.model_dump(by_alias=False),
                chapter=change.chapter,
                plot_point_id=next_seq_id(f"P{change.chapter:02d}-", _used_point_ids(store, draft)),
            )
            draft.plot_points.append(point)
            draft.plot_points.sort(key=lambda p: p.paragraphs[0])
        else:
            point = _unique(
                draft.plot_points, lambda p: p.plot_point_id == change.plot_point_id, "plotPointId"
            )
            _replace_fields(point, change.values)

    save_draft(store, key, prepare_draft(store, key, ChapterUnderstanding, update))


def _delete_point(store: RunStore, source: Source, change: DeletePlotPoint) -> None:
    key = _point_key(store, source, change)
    point_id = change.plot_point_id

    def remove(draft: ChapterUnderstanding) -> None:
        point = _unique(draft.plot_points, lambda p: p.plot_point_id == point_id, "plotPointId")
        draft.plot_points.remove(point)

    def unlink(plan: EpisodePlan) -> None:
        plan.decisions = [d for d in plan.decisions if d.plot_point_id != point_id]
        for episode in plan.episodes:
            episode.plot_point_ids = [pid for pid in episode.plot_point_ids if pid != point_id]

    chapter = prepare_draft(store, key, ChapterUnderstanding, remove)
    plan = prepare_draft(store, PLAN_DRAFT, EpisodePlan, unlink)
    # 两份结构都合格后才交给暂存 store；磁盘整组提交由上层负责。
    save_draft(store, key, chapter)
    save_draft(store, PLAN_DRAFT, plan)


def _update_bible(store: RunStore, change: UpdateCharacter | UpdateLocation) -> None:
    if isinstance(change, UpdateCharacter) and change.character_id == CROWD_CHARACTER_ID:
        raise ServiceError(403, "read_only_builtin", "characterId", "内置路人卡不能修改")

    def update(draft: BibleDraft) -> None:
        if isinstance(change, UpdateCharacter):
            card = _unique(
                draft.characters, lambda c: c.character_id == change.character_id, "characterId"
            )
        else:
            card = _unique(
                draft.locations, lambda c: c.location_id == change.location_id, "locationId"
            )
        _replace_fields(card, change.values)

    save_draft(store, BIBLE_DRAFT, prepare_draft(store, BIBLE_DRAFT, BibleDraft, update))


def _update_episode(store: RunStore, change: UpdateEpisode) -> None:
    def update(plan: EpisodePlan) -> None:
        episode = _unique(plan.episodes, lambda e: e.episode_id == change.episode_id, "episodeId")
        _replace_fields(episode, change.values)

    save_draft(store, PLAN_DRAFT, prepare_draft(store, PLAN_DRAFT, EpisodePlan, update))


def _update_decision(store: RunStore, source: Source, change: UpdateDecision) -> None:
    points = [point for _, point in _points(store, source)]
    _unique(points, lambda p: p.plot_point_id == change.plot_point_id, "plotPointId")
    order = {point.plot_point_id: i for i, point in enumerate(points)}

    def update(plan: EpisodePlan) -> None:
        existing = [d for d in plan.decisions if d.plot_point_id == change.plot_point_id]
        if existing:
            decision = _unique(existing, lambda d: True, "plotPointId")
        else:
            decision = Decision(plot_point_id=change.plot_point_id, decision=change.decision)
            # 新编号可能处在章内中间；只插入新决定，不重排旧决定或未知编号。
            position = next(
                (
                    i
                    for i, d in enumerate(plan.decisions)
                    if order.get(d.plot_point_id, -1) > order[change.plot_point_id]
                ),
                len(plan.decisions),
            )
            plan.decisions.insert(position, decision)
        decision.decision = change.decision
        decision.merged_into = change.merged_into if change.decision == DecisionKind.MERGE else None
        if "reason" in change.model_fields_set:
            decision.reason = change.reason

    save_draft(store, PLAN_DRAFT, prepare_draft(store, PLAN_DRAFT, EpisodePlan, update))


def apply_review1_change(store: RunStore, source: Source, change: Review1Change) -> None:
    """只读最新草稿并修改目标项，不调用模型；事务与业务重查由调用者组织。"""
    if isinstance(change, UpsertPlotPoint):
        _upsert_point(store, source, change)
    elif isinstance(change, DeletePlotPoint):
        _delete_point(store, source, change)
    elif isinstance(change, (UpdateCharacter, UpdateLocation)):
        _update_bible(store, change)
    elif isinstance(change, UpdateEpisode):
        _update_episode(store, change)
    elif isinstance(change, UpdateDecision):
        _update_decision(store, source, change)
    else:
        assert_never(change)
