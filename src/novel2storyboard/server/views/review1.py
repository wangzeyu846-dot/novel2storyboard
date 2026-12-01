"""审核点 1 数据：把三类草稿整理成卡片，并现场重查问题和提示。

重查用的是确认时同一份检查（review.recheck_review1），所以页面上的问题就是点“确认”时
会被拒绝的问题；不读 state.json 里生成时存下的旧提示。
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding, PlotPoint
from novel2storyboard.pipeline.nodes.n2_basis import CHECKED_FIELDS, BasisIndex, unsupported_clauses
from novel2storyboard.pipeline.nodes.n2_bible import (
    BibleDraft,
    CharacterCard,
    LocationCard,
    N2Context,
)
from novel2storyboard.pipeline.nodes.n3_estimate import estimate_seconds
from novel2storyboard.pipeline.nodes.n3_plan import DecisionKind, EpisodePlan
from novel2storyboard.pipeline.review import recheck_review1
from novel2storyboard.pipeline.store import BIBLE_DRAFT, PLAN_DRAFT, RunStore, chapter_key
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.server.review1_models import Review1DecisionStatus

type Review1Check = tuple[dict[str, Any], list[ValidationIssue], list[str]]


@dataclass(frozen=True)
class PointCard:
    plot_point_id: str
    summary: str
    paragraphs: tuple[int, int]
    paragraph_text: str  # 对应的原文段落，行首带段落号，卡片展开时看
    importance: str
    characters: list[str]
    location: str | None
    decision_status: Review1DecisionStatus


@dataclass(frozen=True)
class ChapterCard:
    chapter: int
    title: str
    summary: str
    points: list[PointCard]


@dataclass(frozen=True)
class BibleCardView:
    """一张角色卡或场景卡。card 带全部字段和各依据字段的值。"""

    card: CharacterCard | LocationCard
    # 字段名 → 在原文里找不到出处的句子（不论字段现在标“原文”还是被程序改标成“推断”）；没有的字段不出现
    unsupported: dict[str, list[str]]
    excerpts: list[str]  # 章节理解给这个名字摘录的原文，卡片展开时看


@dataclass(frozen=True)
class EpisodeCardView:
    episode_id: str
    title: str
    synopsis: str
    hook: str
    plot_point_ids: list[str]
    estimated_sec: int  # 保留的和并进来的情节点按原文估算的总秒数（ADR-025）


@dataclass(frozen=True)
class DroppedPoint:
    plot_point_id: str
    summary: str
    decision: str  # "merge" 或 "drop"
    merged_into: str | None
    reason: str | None


@dataclass(frozen=True)
class Review1View:
    chapters: list[ChapterCard] = field(default_factory=list)
    characters: list[BibleCardView] = field(default_factory=list)
    locations: list[BibleCardView] = field(default_factory=list)
    episodes: list[EpisodeCardView] = field(default_factory=list)
    dropped: list[DroppedPoint] = field(default_factory=list)
    issues: list[ValidationIssue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _chapter_card(
    source: Source, understanding: ChapterUnderstanding, decisions: dict[str, Review1DecisionStatus]
) -> ChapterCard:
    # 作者手改章节号可能改到不存在的章：卡片照样出，问题由重查报告，不能让页面崩
    known = _has_chapter(source, understanding.chapter)
    points = [
        PointCard(
            plot_point_id=p.plot_point_id,
            summary=p.summary,
            paragraphs=p.paragraphs,
            paragraph_text=source.text_of(understanding.chapter, *p.paragraphs) if known else "",
            importance=p.importance.value,
            characters=list(p.characters),
            location=p.location,
            decision_status=decisions[p.plot_point_id],
        )
        for p in understanding.plot_points
    ]
    title = source.chapter(understanding.chapter).title if known else ""
    return ChapterCard(understanding.chapter, title, understanding.summary, points)


def _has_chapter(source: Source, chapter: int) -> bool:
    return any(c.chapter == chapter for c in source.chapters)


def _bible_cards(
    draft: BibleDraft, understandings: list[ChapterUnderstanding], source: Source
) -> tuple[list[BibleCardView], list[BibleCardView]]:
    ctx = N2Context(understandings, source)
    index = BasisIndex(ctx, draft.merged_names)  # 只建一次：每张卡都要在全文里找出处
    out: dict[str, list[BibleCardView]] = {}
    for kind in ("characters", "locations"):
        out[kind] = []
        for card in getattr(draft, kind):
            unsupported: dict[str, list[str]] = {}
            # 所有检查字段都算，不看当前标的依据：生成时程序已把找不到出处的“原文”改标成“推断”
            # （ADR-027），只算仍标“原文”的，新草稿上永远是空，作者就看不到被点名的句子
            for field_name in CHECKED_FIELDS:
                if not hasattr(card, field_name):
                    continue
                missing = unsupported_clauses(card, field_name, ctx, draft.merged_names, index)
                if missing:
                    unsupported[field_name] = missing
            out[kind].append(BibleCardView(card, unsupported, index.excerpts_of(card, kind)))
    return out["characters"], out["locations"]


def _episode_cards(
    plan: EpisodePlan, points: dict[str, PlotPoint], source: Source, config: PipelineConfig
) -> list[EpisodeCardView]:
    cards = []
    for episode in plan.episodes:
        members = [points[i] for i in plan.points_of(episode.episode_id) if i in points]
        seconds = sum(
            estimate_seconds(source, p.chapter, p.paragraphs, config.targets)
            for p in members
            if _has_chapter(source, p.chapter)
        )
        cards.append(
            EpisodeCardView(
                episode.episode_id,
                episode.title,
                episode.synopsis,
                episode.hook,
                list(episode.plot_point_ids),
                round(seconds),
            )
        )
    return cards


def _decision_statuses(
    understandings: list[ChapterUnderstanding], plan: EpisodePlan | None
) -> dict[str, Review1DecisionStatus]:
    counts = Counter(p.plot_point_id for u in understandings for p in u.plot_points)
    decisions = defaultdict(list)
    for decision in plan.decisions if plan else []:
        decisions[decision.plot_point_id].append(decision.decision.value)
    return {
        point_id: (
            "ambiguous"
            if count != 1 or len(decisions[point_id]) > 1
            else decisions[point_id][0]
            if decisions[point_id]
            else "missing"
        )
        for point_id, count in counts.items()
    }


def review1_view(
    store: RunStore, source: Source, config: PipelineConfig, *, checked: Review1Check | None = None
) -> Review1View:
    # 桌面定位和卡片必须共用一次重查；旧调用仍在此现场重查。
    loaded, issues, warnings = (
        checked if checked is not None else recheck_review1(store, source, config)
    )
    understandings = [
        loaded[chapter_key(c.chapter)] for c in source.chapters if chapter_key(c.chapter) in loaded
    ]
    points = {p.plot_point_id: p for u in understandings for p in u.plot_points}
    draft: BibleDraft | None = loaded.get(BIBLE_DRAFT)
    plan: EpisodePlan | None = loaded.get(PLAN_DRAFT)
    decisions = _decision_statuses(understandings, plan)
    characters, locations = _bible_cards(draft, understandings, source) if draft else ([], [])
    dropped = [
        DroppedPoint(
            d.plot_point_id,
            points[d.plot_point_id].summary if d.plot_point_id in points else "",
            d.decision.value,
            d.merged_into,
            d.reason,
        )
        for d in (plan.decisions if plan else [])
        if d.decision != DecisionKind.KEEP
    ]
    return Review1View(
        chapters=[_chapter_card(source, u, decisions) for u in understandings],
        characters=characters,
        locations=locations,
        episodes=_episode_cards(plan, points, source, config) if plan else [],
        dropped=dropped,
        issues=issues,
        warnings=warnings,
    )
