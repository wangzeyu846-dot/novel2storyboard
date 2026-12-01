"""评委要看的材料：按产物的键，从运行目录里取出原文和产物，整理成评委读得懂的样子。

材料只放评委判断需要的内容，原因有二：评委按输入 token 计费；无关字段越多，评委越容易
被带偏（比如拿镜头的机位去评“忠于原文”）。编号能换成名字的都换成名字（说话人、场景），
评委不用来回对照编号表，引用证据时也直接可读。
"""

from typing import Any

from novel2storyboard.eval.metrics import quote_in_chapter
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding
from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft, n2_input
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.pipeline.store import (
    BIBLE_DRAFT,
    PLAN_DRAFT,
    RunStore,
    board_key,
    chapter_key,
    script_key,
)
from novel2storyboard.pipeline.units import Stage2, load_understandings
from novel2storyboard.schema import EpisodeDocument, StoryBible


def judge_materials(store: RunStore, source: Source, key: str) -> dict[str, Any]:
    """评委要看的材料。key 是产物的键：n1/chNN、n2/bible_draft、n3/plan_draft、n4/EXX、n5/EXX。"""
    if key.startswith("n1/ch"):
        return _n1(store, source, int(key.removeprefix("n1/ch")))
    if key == BIBLE_DRAFT:
        return _n2(store, source)
    if key == PLAN_DRAFT:
        return _n3(store, source)
    if key.startswith("n4/"):
        return _n4(store, source, key.removeprefix("n4/"))
    if key.startswith("n5/") and not key.endswith(".pristine"):
        return _n5(store, source, key.removeprefix("n5/"))
    raise ValueError(f"评委不评这个产物：{key}（只评 n1～n5 节点的产物）")


def _n1(store: RunStore, source: Source, chapter: int) -> dict[str, Any]:
    paragraphs = source.chapter(chapter).paragraphs
    understanding = store.read(chapter_key(chapter), ChapterUnderstanding)
    # 情节点连同它涉及的人物和地点一起给（评分卡要看“谁做了什么”）；各章的人物、地点线索
    # （外貌摘录等）不放：摘录是否真在原文里由程序指标 quote_found_ratio 核对
    fields = {"plot_point_id", "summary", "paragraphs", "importance", "characters", "location"}
    return {
        "chapter_text": source.text_of(chapter, 1, len(paragraphs)),
        "understanding": {
            "summary": understanding.summary,
            "plot_points": [
                p.model_dump(mode="json", include=fields) for p in understanding.plot_points
            ],
        },
    }


MISSING_QUOTE_MARK = "⚠ 原文中找不到这句"


def _mark_missing_quotes(mentions: dict[str, Any], source: Source) -> dict[str, Any]:
    """摘录是 N1 模型的输出，可能是编的；N2 照抄编出来的摘录并标“原文”，评委只看摘录就
    发现不了。程序先核对原文，把找不到的标出来，评分卡说明标了的不能当依据。"""
    for group, field in (
        ("character_mentions", "appearance_quotes"),
        ("location_mentions", "description_quotes"),
    ):
        for mention in mentions[group]:
            mention[field] = [
                q
                if quote_in_chapter(source, mention["chapter"], q)
                else f"{q} {MISSING_QUOTE_MARK}"
                for q in mention[field]
            ]
    return mentions


def _n2(store: RunStore, source: Source) -> dict[str, Any]:
    draft = store.read(BIBLE_DRAFT, BibleDraft)
    # 原文摘录用 N2 当时读入的内容：评的是“它有没有超出自己看到的依据”；
    # 但摘录本身在原文里找不到的，要标出来（见 _mark_missing_quotes）
    character_fields = {
        "name",
        "aliases",
        "appearance",
        "appearance_basis",
        "default_outfit",
        "outfit_basis",
    }
    location_fields = {"name", "aliases", "description", "description_basis"}
    return {
        "mentions": _mark_missing_quotes(n2_input(load_understandings(store, source)), source),
        "bible_draft": {
            "characters": [
                c.model_dump(mode="json", include=character_fields) for c in draft.characters
            ],
            "locations": [
                loc.model_dump(mode="json", include=location_fields) for loc in draft.locations
            ],
        },
    }


def _n3(store: RunStore, source: Source) -> dict[str, Any]:
    # 和 N3 一样只给情节点不给原文：钩子越界、梗概新增事实都以情节点摘要为准
    plan = store.read(PLAN_DRAFT, EpisodePlan)
    fields = {"plot_point_id", "chapter", "summary", "importance"}
    return {
        "plot_points": [
            p.model_dump(mode="json", include=fields)
            for u in load_understandings(store, source)
            for p in u.plot_points
        ],
        "plan": plan.model_dump(mode="json", include={"decisions", "episodes"}),
    }


def _n4(store: RunStore, source: Source, episode_id: str) -> dict[str, Any]:
    # 第二段的产物以审核点 1 确认时的正式文件为准，和生成剧本时读的是同一份
    stage2 = Stage2.load(store)
    outline = stage2.plan.episode(episode_id)
    kept = set(outline.plot_point_ids)
    points = [stage2.points[pid] for pid in stage2.plan.points_of(episode_id)]
    return {
        "episode": {"title": outline.title, "synopsis": outline.synopsis, "hook": outline.hook},
        "plot_points": [
            {
                "plot_point_id": p.plot_point_id,
                "summary": p.summary,
                "kept": p.plot_point_id in kept,
                "source_text": source.text_of(p.chapter, *p.paragraphs),
            }
            for p in points
        ],
        "script": _script_view(store.read(script_key(episode_id), Script), stage2.bible),
    }


def _n5(store: RunStore, source: Source, episode_id: str) -> dict[str, Any]:
    bible = Stage2.load(store).bible
    document = store.read(board_key(episode_id), EpisodeDocument)
    names = _character_names(bible)
    locations = _location_names(bible)
    scenes = document.episode.scenes
    shots = [shot for scene in scenes for shot in scene.shots]
    return {
        "script": _script_view(store.read(script_key(episode_id), Script), bible),
        "source_paragraphs": _source_paragraphs(
            source, [(s.source_ref.chapter, *s.source_ref.paragraphs) for s in shots]
        ),
        "storyboard": [
            {
                "scene_id": scene.scene_id,
                "location": locations.get(scene.location_id, scene.location_id),
                "shots": [
                    {
                        "shot_id": shot.shot_id,
                        "source_ref": shot.source_ref.model_dump(mode="json"),
                        "summary": shot.summary,
                        "keyframe": shot.keyframe,
                        "action": shot.action,
                        "characters": [
                            names.get(c.character_id, c.character_id) for c in shot.characters
                        ],
                        "dialogues": [
                            {
                                "type": d.type.value,
                                "speaker": _name(names, d.speaker_id),
                                "text": d.text,
                            }
                            for d in shot.dialogues
                        ],
                    }
                    for shot in scene.shots
                ],
            }
            for scene in scenes
        ],
    }


def _script_view(script: Script, bible: StoryBible) -> list[dict[str, Any]]:
    names = _character_names(bible)
    locations = _location_names(bible)
    return [
        {
            "scene_id": scene.scene_id,
            "location": locations.get(scene.location_id, scene.location_id),
            "summary": scene.summary,
            "lines": [
                {
                    "line_id": line.line_id,
                    "type": line.type.value,
                    "speaker": _name(names, line.speaker_id),
                    "text": line.text,
                    "plot_point_id": line.plot_point_id,
                }
                for line in scene.lines
            ],
        }
        for scene in script.scenes
    ]


def _source_paragraphs(source: Source, refs: list[tuple[int, int, int]]) -> dict[str, str]:
    """把所有镜头出处涉及的段落按章合并去重：相邻镜头常引用同一段，逐镜头贴原文会重复很多遍。"""
    wanted: dict[int, set[int]] = {}
    for chapter, start, end in refs:
        wanted.setdefault(chapter, set()).update(range(start, end + 1))
    return {
        f"第 {chapter} 章": "\n".join(
            f"[{p.index}] {p.text}"
            for p in source.chapter(chapter).paragraphs
            if p.index in indices
        )
        for chapter, indices in sorted(wanted.items())
    }


def _character_names(bible: StoryBible) -> dict[str, str]:
    return {c.character_id: c.name for c in bible.characters}


def _location_names(bible: StoryBible) -> dict[str, str]:
    return {loc.location_id: loc.name for loc in bible.locations}


def _name(names: dict[str, str], character_id: str | None) -> str | None:
    # 旁白、动作行没有说话人；编号在设定库里找不到时保留编号，不让评委看到空白
    return None if character_id is None else names.get(character_id, character_id)
