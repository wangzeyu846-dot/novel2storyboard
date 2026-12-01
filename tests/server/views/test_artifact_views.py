"""界面数据层：读磁盘上的最新内容，整理成卡片，前提不满足时给说明而不是报错。"""

import json

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding
from novel2storyboard.pipeline.nodes.n2_bible import Basis, BibleDraft
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.store import (
    BIBLE,
    BIBLE_DRAFT,
    PLAN_DRAFT,
    Status,
    board_key,
    chapter_key,
)
from novel2storyboard.schema import StoryBible
from novel2storyboard.server.views.episode import EpisodeView, episode_view
from novel2storyboard.server.views.overview import overview
from novel2storyboard.server.views.review1 import review1_view


def test_overview_lists_every_unit(staged_store):
    rows = overview(staged_store)
    by_key = {row.key: row for row in rows}
    assert set(by_key) == {chapter_key(1), chapter_key(2), chapter_key(3), BIBLE_DRAFT, PLAN_DRAFT}
    assert {row.status for row in rows} == {"等待审核"}
    assert by_key[chapter_key(1)].label == "第 1 章理解"
    assert by_key[BIBLE_DRAFT].label == "设定库草稿"
    assert by_key[PLAN_DRAFT].label == "分集计划"


def test_overview_shows_stage2_units(finished):
    store, _ = finished
    by_key = {row.key: row for row in overview(store)}
    assert by_key["n5/E01"].label == "第 1 集分镜"
    assert by_key["n4/E02"].label == "第 2 集剧本"
    assert "n5/E01.pristine" not in by_key


def test_review1_view_cards(staged_store, source, config):
    view = review1_view(staged_store, source, config)
    assert [c.chapter for c in view.chapters] == [1, 2, 3]
    point = view.chapters[0].points[0]
    assert point.plot_point_id.startswith("P01-") and point.summary
    assert point.paragraph_text.startswith("[")  # 原文段落，行首带段落号
    assert view.characters and view.locations
    assert [e.episode_id for e in view.episodes] == ["E01", "E02"]
    assert all(e.estimated_sec > 0 for e in view.episodes)


def test_review1_view_rechecks_live(staged_store, source, config, edit_json):
    assert not review1_view(staged_store, source, config).issues
    # 作者改文件：分集计划里少了一个情节点
    edit_json(staged_store, PLAN_DRAFT, lambda d: d["episodes"][0]["plot_point_ids"].pop())
    view = review1_view(staged_store, source, config)
    assert any("没有分到任何一集" in issue.message for issue in view.issues)
    # state.json 里存的还是生成时的旧提示，界面不读它
    assert not staged_store.state(PLAN_DRAFT).warnings


def test_review1_view_lists_unsupported_clauses(staged_store, source, config):
    draft = staged_store.read(BIBLE_DRAFT, BibleDraft)
    lin = next(c for c in draft.characters if c.name == "林晚")
    lin.appearance = f"{lin.appearance}，笑起来有酒窝"
    lin.appearance_basis = Basis.FROM_TEXT
    staged_store.write_as_author(BIBLE_DRAFT, draft)
    view = review1_view(staged_store, source, config)
    card = next(c for c in view.characters if c.card.name == "林晚")
    assert card.card.appearance_basis == Basis.FROM_TEXT
    assert "笑起来有酒窝" in card.unsupported["appearance"]
    assert "default_outfit" not in card.unsupported
    # 依据标“推断”的字段也照样核对（程序改标之后要能看到被点名的句子），见 test_review1_basis_view.py


def test_review1_view_lists_dropped_points(staged_store, source, config, edit_json):
    plan = staged_store.read(PLAN_DRAFT, EpisodePlan)
    dropped_ids = {d.plot_point_id for d in plan.decisions if d.decision != "keep"}
    view = review1_view(staged_store, source, config)
    assert {d.plot_point_id for d in view.dropped} == dropped_ids
    assert all(d.summary and d.reason for d in view.dropped)


def test_review1_view_survives_broken_file(staged_store, source, config):
    staged_store.path(chapter_key(2)).write_text("{坏了", encoding="utf-8")
    view = review1_view(staged_store, source, config)
    assert any("第 2 章" in issue.where for issue in view.issues)
    assert [c.chapter for c in view.chapters] == [1, 3]


def shots_of(view):
    return [card.shot for card in view.shots]


def test_episode_view_trace_exact_and_approximate(finished, source, config, edit_json):
    store, _ = finished
    view = episode_view(store, "E01", source, config)
    assert isinstance(view, EpisodeView)
    assert view.shot_count == len(view.shots) > 0
    assert view.total_sec == sum(s.duration_sec for s in shots_of(view))
    card = view.shots[0]
    assert not card.trace.approximate
    assert [line.line_id for line in card.trace.lines] == card.shot.line_ids
    assert all(line.text for line in card.trace.lines)
    assert card.trace.plot_points and all(p.summary for p in card.trace.plot_points)
    assert card.trace.paragraphs and all(p.text for p in card.trace.paragraphs)

    def strip(data):
        for scene in data["episode"]["scenes"]:
            for shot in scene["shots"]:
                shot.pop("line_ids", None)

    edit_json(store, board_key("E01"), strip)
    old = episode_view(store, "E01", source, config)
    assert isinstance(old, EpisodeView)
    first = old.shots[0].trace
    assert first.approximate and not first.lines
    assert first.paragraphs and first.plot_points  # 近似：按段落范围重叠找情节点


def test_episode_view_flags_edits_and_warnings(finished, source, config, edit_json):
    store, _ = finished
    view = episode_view(store, "E01", source, config)
    assert not any(c.edited or c.needs_human for c in view.shots)
    narrow = config.model_copy(
        update={"targets": config.targets.model_copy(update={"shots": (100, 200)})}
    )
    assert any("个镜头" in w for w in episode_view(store, "E01", source, narrow).warnings)

    def change(data):
        data["episode"]["scenes"][0]["shots"][0]["keyframe"] = "作者改的画面"

    edit_json(store, board_key("E01"), change)
    edited = episode_view(store, "E01", source, config)
    assert edited.shots[0].edited is True
    assert not any(c.edited for c in edited.shots[1:])


def test_episode_view_reads_disk_every_time(finished, source, config, edit_json):
    store, _ = finished
    first = episode_view(store, "E01", source, config)
    assert first.shots[0].shot.keyframe != "磁盘上的新内容"

    def change(data):
        data["episode"]["scenes"][0]["shots"][0]["keyframe"] = "磁盘上的新内容"

    edit_json(store, board_key("E01"), change)
    assert episode_view(store, "E01", source, config).shots[0].shot.keyframe == "磁盘上的新内容"


def test_episode_view_needs_review1_first(staged_store, source, config):
    text = episode_view(staged_store, "E01", source, config)
    assert isinstance(text, str) and "先确认审核点 1" in text


def test_episode_view_explains_missing_prerequisites(finished, source, config):
    store, _ = finished
    store.path(board_key("E02")).unlink()
    text = episode_view(store, "E02", source, config)
    assert isinstance(text, str) and "还没生成" in text
    assert isinstance(episode_view(store, "E09", source, config), str)


def test_episode_view_explains_unreadable_board(finished, source, config):
    store, _ = finished
    store.path(board_key("E01")).write_text(json.dumps({"x": 1}), encoding="utf-8")
    text = episode_view(store, "E01", source, config)
    assert isinstance(text, str) and "读不出来" in text
    assert store.state(board_key("E01")).status != Status.FAILED  # 只读，不改状态


def test_chapter_understanding_type_roundtrip(staged_store):
    # 保证卡片里的情节点和磁盘模型字段一致，页面改字段名时这里先报错
    u = staged_store.read(chapter_key(1), ChapterUnderstanding)
    assert u.plot_points[0].paragraphs


def test_shot_level_warning_lands_on_its_card(finished, source, config, add_absent_character):
    """镜头级提示（出镜不在场）要挂在对应镜头卡上，而不是只混在本集提示里。"""
    store, _ = finished
    name = add_absent_character(store, source, config)
    view = episode_view(store, "E01", source, config)
    assert isinstance(view, EpisodeView)
    first, rest = view.shots[0], view.shots[1:]
    assert len(first.warnings) == 1 and name in first.warnings[0]
    assert all(not c.warnings for c in rest)
    assert not any(name in w for w in view.warnings)  # 本集提示只留整集级的


def test_old_work_keeps_stored_warnings_visible(finished, source, config, edit_json):
    """旧作品没有 line_ids，出镜检查重算不了：生成时存下的提示不能消失。"""
    store, _ = finished

    def strip(data):
        for scene in data["episode"]["scenes"]:
            for shot in scene["shots"]:
                shot.pop("line_ids", None)

    edit_json(store, board_key("E01"), strip)
    store.write(
        board_key("E01"),
        load_episode(store, board_key("E01")),
        input_fingerprint=store.state(board_key("E01")).input_fingerprint or "",
        status=Status.AWAITING_REVIEW,
        warnings=["第 2 场第 4 个镜头：出镜的“某某”不在对应情节点的人物里"],
    )
    view = episode_view(store, "E01", source, config)
    assert isinstance(view, EpisodeView)
    assert view.legacy_warnings == ["第 2 场第 4 个镜头：出镜的“某某”不在对应情节点的人物里"]


def test_overview_preserves_stale_reason(finished):
    store, _ = finished
    key = board_key("E01")
    store.mark_stale(key, "本集剧本已修改")
    row = next(row for row in overview(store) if row.key == key)
    assert row.status == "等待审核"
    assert row.stale_reason == "本集剧本已修改"


def test_episode_view_supplies_confirmed_names_including_crowd(finished, source, config):
    store, _ = finished
    view = episode_view(store, "E01", source, config)
    assert isinstance(view, EpisodeView)
    bible = store.read(BIBLE, StoryBible)
    assert view.character_names["C00"] == "路人"
    assert view.character_names == {c.character_id: c.name for c in bible.characters}
