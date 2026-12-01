import pytest

from novel2storyboard.pipeline.episode_io import load_episode, save_episode
from novel2storyboard.pipeline.nodes.n5_storyboard import StoryboardReply
from novel2storyboard.pipeline.nodes.n6_assemble import assemble_episode, fallback_episode
from novel2storyboard.pipeline.review import (
    confirm_review1,
    confirm_review2,
    deleted_shots,
    find_placeholders,
    mark_human_edits,
    review1_is_current,
)
from novel2storyboard.pipeline.store import (
    BIBLE,
    BIBLE_DRAFT,
    PLAN,
    PLAN_DRAFT,
    Status,
    board_key,
    chapter_key,
    pristine_key,
    script_key,
)
from novel2storyboard.pipeline.units import Stage2, n4_fingerprint, n5_fingerprint
from novel2storyboard.schema import PLACEHOLDER, StoryBible


def confirm1(store, source, config):
    return confirm_review1(store, source, config)


def test_find_placeholders_reports_paths():
    value = {"a": [{"name": "甲"}, {"name": f"{PLACEHOLDER}补"}], "b": PLACEHOLDER, "c": 1}
    assert find_placeholders(value) == ["a[1].name", "b"]


def test_confirm_review1_writes_official_files(staged_store, source, config):
    assert not review1_is_current(staged_store)
    result = confirm1(staged_store, source, config)
    assert result.ok and result.issues == []
    bible = staged_store.read(BIBLE, StoryBible)
    assert [c.character_id for c in bible.characters] == [
        "C01",
        "C02",
        "C03",
        "C00",
    ]  # C00 是内置路人卡（ADR-023）
    assert staged_store.exists(PLAN)
    assert staged_store.state(PLAN).status == Status.APPROVED
    assert staged_store.state(PLAN_DRAFT).status == Status.APPROVED
    assert staged_store.state(chapter_key(1)).status == Status.APPROVED
    assert review1_is_current(staged_store)


@pytest.mark.parametrize("confirmed", [False, True])
@pytest.mark.parametrize(
    ("collection", "field", "value", "message"),
    [
        ("characters", "character_id", "C01", "角色编号重复"),
        ("characters", "character_id", "C00", "角色编号重复"),
        ("locations", "location_id", "L01", "场景编号重复"),
        ("characters", "character_id", "", "不能为空字符串"),
        ("locations", "location_id", "", "不能为空字符串"),
    ],
)
def test_invalid_official_bible_returns_issues_without_writes(
    staged_store, source, config, edit_json, confirmed, collection, field, value, message
):
    if confirmed:
        assert confirm1(staged_store, source, config).ok
    edit_json(staged_store, BIBLE_DRAFT, lambda d: d[collection][1].update({field: value}))
    before = {
        p.relative_to(staged_store.root): p.read_bytes()
        for p in staged_store.root.rglob("*")
        if p.is_file()
    }
    result = confirm1(staged_store, source, config)
    assert not result.ok
    assert all(i.code == "invalid_value" for i in result.issues)
    assert any(message in i.message for i in result.issues)
    assert all(i.where.startswith("设定库草稿：") for i in result.issues)
    assert {
        p.relative_to(staged_store.root): p.read_bytes()
        for p in staged_store.root.rglob("*")
        if p.is_file()
    } == before


def test_confirm_review1_rejects_placeholders_and_lists_paths(
    staged_store, source, config, edit_json
):
    edit_json(
        staged_store, BIBLE_DRAFT, lambda d: d["characters"][2].update(appearance=PLACEHOLDER)
    )
    result = confirm1(staged_store, source, config)
    assert not result.ok
    assert [(i.code, i.where) for i in result.issues] == [
        ("placeholder", "设定库草稿：characters[2].appearance")
    ]
    assert not staged_store.exists(BIBLE) and not review1_is_current(staged_store)


def test_confirm_review1_rechecks_edited_plan(staged_store, source, config, edit_json):
    edit_json(
        staged_store, PLAN_DRAFT, lambda d: d["episodes"][1]["plot_point_ids"].insert(0, "P02-04")
    )
    result = confirm1(staged_store, source, config)
    assert not result.ok
    assert "duplicate_assignment" in [i.code for i in result.issues]
    assert result.issues[0].where.startswith("分集计划：")


def test_author_can_ignore_a_character_by_listing_the_name(staged_store, source, config, edit_json):
    def drop_chen(d):
        del d["characters"][2]
        d["ignored_names"].append({"name": "陈伯", "reason": "不单独建卡"})

    edit_json(staged_store, BIBLE_DRAFT, drop_chen)
    assert confirm1(staged_store, source, config).ok
    assert len(staged_store.read(BIBLE, StoryBible).characters) == 3  # 2 张 + 内置路人卡


def test_author_can_edit_plot_points_and_they_are_rechecked(
    staged_store, source, config, edit_json
):
    key = chapter_key(1)
    edit_json(staged_store, key, lambda d: d["plot_points"][0].update(summary="林晚深夜冒雨回家"))
    assert confirm1(staged_store, source, config).ok
    edit_json(staged_store, key, lambda d: d["plot_points"][3].update(paragraphs=[7, 99]))
    result = confirm1(staged_store, source, config)
    assert not result.ok
    assert [(i.code, i.where) for i in result.issues] == [
        ("paragraph_out_of_range", "第 1 章的理解结果：plot_points[3].paragraphs")
    ]


def test_corrupt_draft_file_is_reported_not_raised(staged_store, source, config, edit_json):
    staged_store.path(PLAN_DRAFT).write_text("{写坏了", encoding="utf-8")
    result = confirm1(staged_store, source, config)
    assert not result.ok and result.issues[0].code == "invalid_json"
    staged_store.path(PLAN_DRAFT).write_text('{"format_version": "0.1"}', encoding="utf-8")
    result = confirm1(staged_store, source, config)
    assert not result.ok and {i.code for i in result.issues} == {"missing_field"}


def test_editing_draft_after_confirm_reopens_review(staged_store, source, config, edit_json):
    assert confirm1(staged_store, source, config).ok
    edit_json(staged_store, PLAN_DRAFT, lambda d: d["episodes"][0].update(title="改过的标题"))
    assert not review1_is_current(staged_store)
    assert confirm1(staged_store, source, config).ok
    assert review1_is_current(staged_store)


def test_hand_editing_official_file_is_detected(staged_store, source, config, edit_json):
    assert confirm1(staged_store, source, config).ok
    edit_json(staged_store, BIBLE, lambda d: d["characters"][0].update(name="改名"))
    assert not review1_is_current(staged_store)


# ---- 审核点 2 ----


@pytest.fixture
def board_store(staged_store, source, config, scripts, n5_context, reply_data):
    """审核点 1 已确认，第 1 集的剧本和分镜已生成，停在审核点 2。"""
    assert confirm1(staged_store, source, config).ok
    bible = staged_store.read(BIBLE, StoryBible)
    doc = assemble_episode(StoryboardReply.model_validate(reply_data("n5_E01")), n5_context())
    # 写入真实的输入指纹，否则确认时会被判为“已过期”
    stage2 = Stage2.load(staged_store)
    n4_stamp = n4_fingerprint(stage2, source, config, "E01")
    n5_stamp = n5_fingerprint(stage2, source, config, scripts["E01"])
    staged_store.write(script_key("E01"), scripts["E01"], input_fingerprint=n4_stamp)
    for key in (board_key("E01"), pristine_key("E01")):
        issues = save_episode(
            staged_store,
            key,
            doc,
            bible,
            source.source_index(),
            input_fingerprint=n5_stamp,
            status=Status.AWAITING_REVIEW,
        )
        assert issues == []
    return staged_store


def shots_of(doc):
    return [shot for scene in doc.episode.scenes for shot in scene.shots]


def test_mark_human_edits(n5_context, reply_data):
    pristine = assemble_episode(StoryboardReply.model_validate(reply_data("n5_E01")), n5_context())
    current = pristine.model_copy(deep=True)
    current.episode.scenes[0].shots[1].keyframe = "作者改过的画面"
    marked = mark_human_edits(current, pristine)
    assert [s.edited_by_human for s in shots_of(marked)] == [False, True] + [False] * 7
    assert not any(s.edited_by_human for s in shots_of(current))  # 不改动传入的对象


def test_mark_human_edits_flags_added_shot(n5_context, reply_data):
    pristine = assemble_episode(StoryboardReply.model_validate(reply_data("n5_E01")), n5_context())
    current = pristine.model_copy(deep=True)
    added = (
        current.episode.scenes[0].shots[0].model_copy(update={"shot_id": "E01-S01-K09", "order": 9})
    )
    current.episode.scenes[0].shots.append(added)
    assert shots_of(mark_human_edits(current, pristine))[3].edited_by_human is True


def test_deleted_shots_lists_missing_ids(n5_context, reply_data):
    pristine = assemble_episode(StoryboardReply.model_validate(reply_data("n5_E01")), n5_context())
    current = pristine.model_copy(deep=True)
    all_ids = [s.shot_id for s in shots_of(current)]
    gone = [all_ids[1], all_ids[3]]
    for scene in current.episode.scenes:
        scene.shots = [s for s in scene.shots if s.shot_id not in gone]
    assert deleted_shots(current, pristine) == gone  # 按原始顺序
    assert deleted_shots(pristine, pristine) == []


def test_confirm_review2_approves_all_shots(board_store, source, config):
    stamp = board_store.state(board_key("E01")).input_fingerprint
    result = confirm_review2(board_store, "E01", source, config)
    assert result.ok and result.issues == [] and result.warnings == []
    shots = shots_of(load_episode(board_store, board_key("E01")))
    assert {s.status for s in shots} == {"approved"}
    assert not any(s.edited_by_human for s in shots)
    assert board_store.state(board_key("E01")).status == Status.APPROVED
    assert board_store.state(board_key("E01")).input_fingerprint == stamp  # 确认不改变输入指纹


def test_confirm_review2_marks_hand_edited_shots(board_store, source, edit_json, config):
    key = board_key("E01")
    edit_json(
        board_store, key, lambda d: d["episode"]["scenes"][0]["shots"][0].update(keyframe="改过")
    )
    assert confirm_review2(board_store, "E01", source, config).ok
    shots = shots_of(load_episode(board_store, key))
    assert [s.edited_by_human for s in shots] == [True] + [False] * 8
    assert confirm_review2(board_store, "E01", source, config).ok  # 重复确认不出错，标记保留
    assert shots_of(load_episode(board_store, key))[0].edited_by_human is True


def test_confirm_review2_rejects_needs_human_and_placeholders(
    board_store, source, n5_context, config
):
    bible = board_store.read(BIBLE, StoryBible)
    degraded = fallback_episode(n5_context(), ["原因"])
    assert not save_episode(
        board_store,
        board_key("E01"),
        degraded,
        bible,
        source.source_index(),
        input_fingerprint=board_store.state(board_key("E01")).input_fingerprint,
        status=Status.AWAITING_REVIEW,
    )
    result = confirm_review2(board_store, "E01", source, config)
    assert not result.ok
    assert {i.code for i in result.issues} == {"needs_human", "placeholder"}
    assert board_store.state(board_key("E01")).status == Status.AWAITING_REVIEW


def test_confirm_review2_rejects_cross_object_problems(board_store, source, edit_json, config):
    key = board_key("E01")
    edit_json(
        board_store, key, lambda d: d["episode"]["scenes"][0]["shots"][0].update(duration_sec=9)
    )
    result = confirm_review2(board_store, "E01", source, config)
    assert not result.ok and [i.code for i in result.issues] == ["duration_exceeds_max"]


def test_confirm_review2_warns_when_dialogue_differs_from_script(
    board_store, source, edit_json, config
):
    def change_line(d):
        d["episode"]["scenes"][0]["shots"][2]["dialogues"][0]["text"] = "原来是这样。"

    edit_json(board_store, board_key("E01"), change_line)
    result = confirm_review2(board_store, "E01", source, config)
    assert result.ok  # 作者有权改台词，只提示
    assert len(result.warnings) == 1
    assert "原来是这样。" in result.warnings[0] and "原来如此。" in result.warnings[0]


def test_confirm_review2_reports_corrupt_file(board_store, source, config):
    board_store.path(board_key("E01")).write_text("{坏了", encoding="utf-8")
    result = confirm_review2(board_store, "E01", source, config)
    assert not result.ok and result.issues[0].code == "invalid_json"


def test_confirm_review2_rejects_unknown_line_ids(board_store, source, config):
    doc = load_episode(board_store, board_key("E01"))
    shot = doc.episode.scenes[0].shots[0]
    shot.line_ids = ["E01-L999"]
    board_store.write_as_author(board_key("E01"), doc)
    assert board_store.state(board_key("E01")).stale_reason is None
    before = {
        p.relative_to(board_store.root): p.read_bytes()
        for p in board_store.root.rglob("*")
        if p.is_file()
    }
    result = confirm_review2(board_store, "E01", source, config)
    assert not result.ok
    assert [(i.code, i.where) for i in result.issues] == [("unknown_line_id", shot.shot_id)]
    assert {
        p.relative_to(board_store.root): p.read_bytes()
        for p in board_store.root.rglob("*")
        if p.is_file()
    } == before
